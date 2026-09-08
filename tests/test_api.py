"""API 集成测试 — 用 fake LLM/Image/TTS + dependency override，禁止真实网络/keyring

覆盖 NEXT_PHASE_PLAN.md 第 3 步中尚未被现有测试覆盖的场景：
- POST /api/chat/stream 完整 SSE 事件顺序
- 相同 request_id 重试不重复写用户消息
- 聊天错误不泄露供应商异常正文（_classify_chat_error 掩码）
- 图片下载拒绝重定向和超大响应
- Bearer token / HttpOnly Cookie 可访问 API（端到端，非 loopback）
"""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.config import config
from backend.database import Database
from backend.image import storage
from backend.main import AppContext, app, get_context
from backend.memory.extractor import MemoryExtractor
from backend.memory.retriever import KeywordRetriever
from backend.memory.service import MemoryService
from backend.memory.store import MemoryStore

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


class _FakeLLM:
    """捕获 chat_stream_with_tools 收到的消息，按 chunks 产流；可注入异常"""

    def __init__(self, chunks: list[str], *, error: Exception | None = None) -> None:
        self._chunks = chunks
        self._error = error
        self.last_messages: list | None = None
        self.last_tools: list | None = None

    async def chat_stream_with_tools(self, messages, tools, personality=""):
        self.last_messages = messages
        self.last_tools = tools
        if self._error:
            raise self._error
        for c in self._chunks:
            yield {"type": "text", "content": c}

    async def chat_stream(self, messages, personality="", tools=None):
        if self._error:
            raise self._error
        for c in self._chunks:
            yield c

    async def chat_complete(self, messages, personality="", temperature=None):
        if self._error:
            raise self._error
        return "".join(self._chunks)


def _sse_events(text: str) -> list[dict]:
    """把 SSE body 解析成事件 dict 列表"""
    events = []
    for block in text.strip().split("\n\n"):
        if block.startswith("data: "):
            payload = block[len("data: ") :].strip()
            if payload == "[DONE]":
                events.append({"type": "[DONE]"})
            else:
                events.append(json.loads(payload))
    return events


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    """构造指向 tmp_path 的 AppContext，override get_context"""
    monkeypatch.setattr("backend.config.get_data_dir", lambda: str(tmp_path))
    c = AppContext()
    c.db = Database()
    asyncio.run(c.db.init())
    app.dependency_overrides[get_context] = lambda: c
    yield c
    app.dependency_overrides.pop(get_context, None)
    asyncio.run(c.db.close())


def _new_client(ctx) -> TestClient:
    """带 override 的 TestClient（每次请求重建以共享 ctx 状态）"""
    return TestClient(app)


class TestChatStreamSSE:
    """POST /api/chat/stream 完整 SSE 事件顺序"""

    def test_sse_order(self, ctx):
        ctx.llm = _FakeLLM(["你好", "呀"])
        client = _new_client(ctx)
        resp = client.post("/api/chat/stream", json={"message": "hi"})

        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")

        events = _sse_events(resp.text)
        types = [e["type"] for e in events]
        assert types[:-1] == ["text", "text", "done"]
        assert types[-1] == "[DONE]"
        # 文本事件内容累加
        assert events[0]["content"] == "你好"
        assert events[1]["content"] == "呀"
        # done 事件带完整回复
        assert events[2]["content"] == "你好呀"
        # LLM 收到的消息以 user 消息结尾
        assert ctx.llm.last_messages is not None
        assert ctx.llm.last_messages[-1] == {"role": "user", "content": "hi"}

    def test_llm_uninitialized_returns_sse_error(self, ctx):
        ctx.llm = None
        client = _new_client(ctx)
        resp = client.post("/api/chat/stream", json={"message": "hi"})

        assert resp.status_code == 200
        events = _sse_events(resp.text)
        assert events[0]["type"] == "error"
        assert "LLM" in events[0]["content"]
        assert events[-1]["type"] == "[DONE]"


class TestChatRequestIdDedup:
    """相同 request_id 重试不重复写用户消息"""

    def test_retry_same_request_id(self, ctx):
        ctx.llm = _FakeLLM(["回复"])
        client = _new_client(ctx)

        r1 = client.post("/api/chat/stream", json={"message": "hi", "request_id": "abc"})
        assert r1.status_code == 200
        r2 = client.post("/api/chat/stream", json={"message": "hi", "request_id": "abc"})
        assert r2.status_code == 200

        # 查 DB：user 消息只有 1 条（重试不重复落库）；assistant 回复有 2 条
        history = asyncio.run(ctx.db.get_history(limit=100))
        user_msgs = [h for h in history if h["role"] == "user"]
        assert len(user_msgs) == 1
        assert user_msgs[0]["content"] == "hi"

    def test_different_request_ids_both_saved(self, ctx):
        ctx.llm = _FakeLLM(["回复"])
        client = _new_client(ctx)

        client.post("/api/chat/stream", json={"message": "hi", "request_id": "abc"})
        client.post("/api/chat/stream", json={"message": "hi", "request_id": "def"})

        history = asyncio.run(ctx.db.get_history(limit=100))
        user_msgs = [h for h in history if h["role"] == "user"]
        assert len(user_msgs) == 2


class TestChatErrorMasking:
    """聊天错误不泄露供应商异常正文"""

    def test_connect_error_masked(self, ctx):
        ctx.llm = _FakeLLM([], error=httpx.ConnectError("dial tcp 192.168.1.1:443: connect: connection refused"))
        client = _new_client(ctx)
        resp = client.post("/api/chat/stream", json={"message": "hi"})

        assert resp.status_code == 200
        events = _sse_events(resp.text)
        error_events = [e for e in events if e["type"] == "error"]
        assert len(error_events) == 1
        content = error_events[0]["content"]
        assert "无法连接到模型服务" in content
        # 供应商异常原文不得泄露
        assert "192.168.1.1" not in resp.text
        assert "dial tcp" not in resp.text

    def test_api_key_error_masked(self, ctx):
        ctx.llm = _FakeLLM([], error=ValueError("Authentication failed: invalid api key sk-REAL-SECRET"))
        client = _new_client(ctx)
        resp = client.post("/api/chat/stream", json={"message": "hi"})

        assert resp.status_code == 200
        events = _sse_events(resp.text)
        error_events = [e for e in events if e["type"] == "error"]
        assert len(error_events) == 1
        content = error_events[0]["content"]
        assert "认证失败" in content
        assert "sk-REAL-SECRET" not in resp.text


class TestImageDownloadLimits:
    """图片下载拒绝重定向和超大响应（不联网）"""

    def _patch_client(self, monkeypatch, response: httpx.Response) -> None:
        def handler(request):
            return response

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
        monkeypatch.setattr(storage, "_get_client", lambda: client)

    def test_rejects_redirect(self, ctx, monkeypatch):
        self._patch_client(
            monkeypatch,
            httpx.Response(302, headers={"location": "http://evil.example/img.png"}),
        )
        with pytest.raises(ValueError, match="重定向"):
            asyncio.run(storage.save_image_from_url("https://example.com/img.png"))

    def test_rejects_large_content_length(self, ctx, monkeypatch):
        too_big = storage._MAX_IMAGE_BYTES + 1
        self._patch_client(
            monkeypatch,
            httpx.Response(200, content=b"", headers={"content-length": str(too_big)}),
        )
        with pytest.raises(ValueError, match="超过限制"):
            asyncio.run(storage.save_image_from_url("https://example.com/img.png"))

    def test_rejects_large_body(self, ctx, monkeypatch):
        too_big = storage._MAX_IMAGE_BYTES + 1
        self._patch_client(
            monkeypatch,
            httpx.Response(200, content=b"x" * too_big, headers={"content-length": str(too_big)}),
        )
        with pytest.raises(ValueError, match="超过限制"):
            asyncio.run(storage.save_image_from_url("https://example.com/img.png"))


class TestAuthEndToEnd:
    """Bearer token / HttpOnly Cookie 可访问 API（非 loopback）"""

    def _setup_remote(self, monkeypatch):
        monkeypatch.setattr(config.server, "host", "0.0.0.0")
        monkeypatch.setattr(config.server, "auth_token", "secret-token")

    def test_no_credentials_rejected(self, ctx, monkeypatch):
        self._setup_remote(monkeypatch)
        client = _new_client(ctx)
        resp = client.get("/api/history")
        assert resp.status_code == 401

    def test_bearer_token_accesses_api(self, ctx, monkeypatch):
        self._setup_remote(monkeypatch)
        client = _new_client(ctx)
        resp = client.get("/api/history", headers={"Authorization": "Bearer secret-token"})
        assert resp.status_code == 200

    def test_cookie_accesses_api(self, ctx, monkeypatch):
        self._setup_remote(monkeypatch)
        client = _new_client(ctx)
        resp = client.get("/api/history", cookies={"natsume_auth": "secret-token"})
        assert resp.status_code == 200

    def test_loopback_no_auth_required(self, ctx, monkeypatch):
        monkeypatch.setattr(config.server, "host", "127.0.0.1")
        monkeypatch.setattr(config.server, "auth_token", "")
        client = _new_client(ctx)
        resp = client.get("/api/history")
        assert resp.status_code == 200


class TestMemoryImportExport:
    """记忆导入导出端点（ctx.memory 由测试自行装配）"""

    @pytest.fixture
    def memory_ctx(self, ctx):
        """在基础 ctx 上装配 MemoryService（enabled，指向同一 db）"""
        from backend.config import MemoryConfig

        cfg = MemoryConfig(enabled=True)
        store = MemoryStore(ctx.db)
        ctx.memory = MemoryService(cfg, store, KeywordRetriever(store), MemoryExtractor(None, lambda f: ""), ctx.db)
        asyncio.run(ctx.memory.init())
        return ctx

    def test_export_empty(self, memory_ctx):
        client = _new_client(memory_ctx)
        resp = client.get("/api/memories/export")
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == 1
        assert data["memories"] == []

    def test_export_roundtrip(self, memory_ctx):
        asyncio.run(memory_ctx.memory.remember("用户喜欢喝咖啡", "fact", 0.9))
        asyncio.run(memory_ctx.memory.remember("一起看了烟花", "episode", 0.7))
        client = _new_client(memory_ctx)
        data = client.get("/api/memories/export").json()
        assert len(data["memories"]) == 2
        assert {m["content"] for m in data["memories"]} == {"用户喜欢喝咖啡", "一起看了烟花"}
        assert all(m["kind"] in ("fact", "episode") for m in data["memories"])

    def test_import_merges_and_dedups(self, memory_ctx):
        asyncio.run(memory_ctx.memory.remember("用户喜欢喝咖啡", "fact", 0.5))
        client = _new_client(memory_ctx)
        payload = {
            "version": 1,
            "memories": [
                {"content": "用户喜欢喝咖啡", "kind": "fact", "importance": 0.9},  # 已存在 → 去重
                {"content": "用户养了一只猫", "kind": "fact", "importance": 0.6},  # 新增
            ],
        }
        resp = client.post("/api/memories/import", json=payload)
        assert resp.status_code == 200
        result = resp.json()
        assert result["imported"] == 2  # remember 对重复 content 取较大重要度并计数
        memories = client.get("/api/memories").json()["memories"]
        assert len(memories) == 2
        by_content = {m["content"]: m for m in memories}
        assert by_content["用户喜欢喝咖啡"]["importance"] == 0.9  # 取较大重要度

    def test_import_skips_invalid(self, memory_ctx):
        client = _new_client(memory_ctx)
        payload = {
            "version": 1,
            "memories": [
                {"content": "有效记忆", "kind": "fact", "importance": 0.5},
                {"content": "   ", "kind": "fact", "importance": 0.5},  # 空白串通过 pydantic 校验
            ],
        }
        resp = client.post("/api/memories/import", json=payload)
        # remember 内部 strip 后拒绝空白内容 → ValueError 跳过，不中断整体导入
        assert resp.status_code == 200
        result = resp.json()
        assert result["imported"] == 1
        assert result["skipped"] == 1

    def test_import_rejects_bad_version(self, memory_ctx):
        client = _new_client(memory_ctx)
        resp = client.post("/api/memories/import", json={"version": 99, "memories": []})
        assert resp.status_code == 422

    def test_import_rejects_bad_kind(self, memory_ctx):
        client = _new_client(memory_ctx)
        resp = client.post(
            "/api/memories/import",
            json={"version": 1, "memories": [{"content": "x", "kind": "bogus", "importance": 0.5}]},
        )
        assert resp.status_code == 422


class _FakeTTS:
    def __init__(self, *, error: Exception | None = None) -> None:
        self._error = error

    async def synthesize(self, text, voice=None):
        if self._error:
            raise self._error
        return {"audio": "ZmFrZQ==", "format": "mp3"}


class TestDiagnostics:
    """POST /api/diagnostics/check — 三项服务连通性检测"""

    @pytest.fixture(autouse=True)
    def _clean_config(self, monkeypatch):
        """探测用的 Key 一律用 monkeypatch 注入，避免泄漏到后续测试"""
        from backend.config import config

        monkeypatch.setattr(config.llm, "api_key", "", raising=False)
        monkeypatch.setattr(config.image, "api_key", "", raising=False)
        monkeypatch.setattr(config.tts, "api_key", "", raising=False)

    def test_all_ok(self, ctx, monkeypatch):
        ctx.llm = _FakeLLM(["ok"])
        ctx.tts = _FakeTTS()
        monkeypatch.setattr(config.llm, "api_key", "sk-test-llm")
        monkeypatch.setattr(config.image, "api_key", "sk-test-img")
        monkeypatch.setattr(config.tts, "api_key", "sk-test-tts")

        async def fake_get(self, url, **kw):
            return httpx.Response(200, json={"data": []})

        monkeypatch.setattr("backend.routers.misc.httpx.AsyncClient.get", fake_get)
        client = _new_client(ctx)
        resp = client.post("/api/diagnostics/check")
        assert resp.status_code == 200
        data = resp.json()
        assert data["llm"]["ok"] is True
        assert data["image"]["ok"] is True
        assert data["tts"]["ok"] is True

    def test_llm_error_hint(self, ctx):
        ctx.llm = _FakeLLM(["ok"], error=RuntimeError("boom"))
        ctx.tts = _FakeTTS()
        client = _new_client(ctx)
        resp = client.post("/api/diagnostics/check")
        data = resp.json()
        assert data["llm"]["ok"] is False
        assert data["llm"]["hint"]
        # Image not configured → clear hint
        assert data["image"]["ok"] is False
        assert "Key" in data["image"]["hint"]

    def test_image_without_model_list_is_not_a_fault(self, ctx, monkeypatch):
        """未实现 /models 的画图中转不能报成服务故障（画图走 /images/generations）。"""

        async def fake_get(self, url, **kw):
            return httpx.Response(404)

        monkeypatch.setattr(config.image, "api_key", "sk-test-img")
        monkeypatch.setattr(config.image, "base_url", "https://relay.invalid")
        monkeypatch.setattr("backend.routers.misc.httpx.AsyncClient.get", fake_get)
        data = _new_client(ctx).post("/api/diagnostics/check").json()
        assert data["image"]["ok"] is True
        assert data["image"]["code"] == "unverified"

    def test_image_checks_both_model_list_addresses(self, ctx, monkeypatch):
        """与 /api/models/list 同一套地址约定：裸地址与 /v1 都试。"""
        seen: list[str] = []

        async def fake_get(self, url, **kw):
            seen.append(url)
            return httpx.Response(200 if url.endswith("/v1/models") else 404)

        monkeypatch.setattr(config.image, "api_key", "sk-test-img")
        monkeypatch.setattr(config.image, "base_url", "https://relay.invalid")
        monkeypatch.setattr("backend.routers.misc.httpx.AsyncClient.get", fake_get)
        data = _new_client(ctx).post("/api/diagnostics/check").json()
        assert data["image"]["ok"] is True
        assert seen == ["https://relay.invalid/models", "https://relay.invalid/v1/models"]

    def test_keyless_services_are_not_probed(self, ctx):
        """没填 Key 的服务不发真实请求，也不标成连接异常。"""
        ctx.llm = _FakeLLM(["ok"])
        ctx.tts = _FakeTTS()
        data = _new_client(ctx).post("/api/diagnostics/check").json()
        assert data["llm"]["code"] == "not_configured"
        assert data["tts"]["code"] == "not_configured"
        assert data["image"]["code"] == "not_configured"

    def test_llm_not_loaded(self, ctx):
        ctx.llm = None
        client = _new_client(ctx)
        resp = client.post("/api/diagnostics/check")
        data = resp.json()
        assert data["llm"]["ok"] is False
        assert data["llm"]["code"] == "not_loaded"
