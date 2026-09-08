"""记忆系统单元测试

覆盖 MemoryStore（CRUD + 去重 + 摘要）、KeywordRetriever（中日文检索）、
MemoryExtractor（LLM 输出解析）、MemoryService（编排：注入去重 / 游标推进 /
滚动摘要折叠 / 节流）。
"""

from collections.abc import AsyncGenerator, AsyncIterator

import aiosqlite
import pytest

from backend.config import MemoryConfig
from backend.database import Database
from backend.llm.base import BaseLLM, LLMStreamEvent
from backend.memory.extractor import MemoryExtractor
from backend.memory.retriever import KeywordRetriever
from backend.memory.service import (
    SETTING_KEY_LAST_EXTRACT_ID,
    SETTING_KEY_TURN_COUNT,
    MemoryService,
)
from backend.memory.store import MemoryStore


class _ConnDB:
    """暴露 .conn 的最小 db 包装（MemoryStore 只依赖 .conn）"""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

    @property
    def conn(self) -> aiosqlite.Connection:
        return self._conn


@pytest.fixture
async def store() -> AsyncGenerator[MemoryStore, None]:
    conn = await aiosqlite.connect(":memory:")
    conn.row_factory = aiosqlite.Row
    s = MemoryStore(_ConnDB(conn))
    await s.init()
    yield s
    await conn.close()


class TestMemoryStore:
    async def test_upsert_dedup_takes_max_importance(self, store: MemoryStore) -> None:
        m1 = await store.upsert("用户喜欢喝咖啡", "fact", 0.5)
        m2 = await store.upsert("用户喜欢喝咖啡", "fact", 0.9)
        assert m1.id == m2.id  # 同内容去重
        assert m2.importance == 0.9  # 取较大重要度

    async def test_list_and_search(self, store: MemoryStore) -> None:
        await store.upsert("用户的名字是小明", "fact", 0.9)
        await store.upsert("用户下周有面试", "episode", 0.7)
        assert len(await store.list_all()) == 2

        assert await store.search_like(["咖啡"], 10) == []
        hits = await store.search_like(["面试"], 10)
        assert len(hits) == 1
        assert hits[0].content == "用户下周有面试"

    async def test_top_by_importance(self, store: MemoryStore) -> None:
        await store.upsert("低重要度", "fact", 0.2)
        await store.upsert("高重要度", "fact", 0.9)
        await store.upsert("中重要度", "fact", 0.5)
        top = await store.top(2)
        assert [m.content for m in top] == ["高重要度", "中重要度"]

    async def test_prune_keeps_top_by_importance(self, store: MemoryStore) -> None:
        await store.upsert("低", "fact", 0.1)
        await store.upsert("高", "fact", 0.9)
        await store.upsert("中", "fact", 0.5)
        deleted = await store.prune(2)
        assert deleted == 1  # 只删除最低重要度的一条
        remaining = {m.content for m in await store.list_all()}
        assert remaining == {"高", "中"}

    async def test_prune_noop_when_under_cap(self, store: MemoryStore) -> None:
        await store.upsert("一条", "fact", 0.5)
        assert await store.prune(5) == 0
        assert len(await store.list_all()) == 1
        # max_count <= 0 视为不限制
        assert await store.prune(0) == 0

    async def test_update_and_delete(self, store: MemoryStore) -> None:
        m = await store.upsert("旧内容", "fact", 0.5)
        assert await store.update(m.id, content="新内容", importance=0.8)
        got = await store.get(m.id)
        assert got is not None and got.content == "新内容" and got.importance == 0.8
        assert await store.delete(m.id)
        assert await store.get(m.id) is None

    async def test_summary_roundtrip(self, store: MemoryStore) -> None:
        assert await store.get_summary() == ("", 0)
        await store.set_summary("这是摘要", 42)
        assert await store.get_summary() == ("这是摘要", 42)
        await store.clear_summary()
        assert await store.get_summary() == ("", 0)


class TestKeywordRetriever:
    async def test_cjk_two_char_match(self, store: MemoryStore) -> None:
        await store.upsert("用户喜欢喝咖啡", "fact", 0.6)
        await store.upsert("用户下周有面试", "episode", 0.7)
        r = KeywordRetriever(store)
        assert any("咖啡" in h.content for h in await r.search("咖啡", 5))
        assert any("面试" in h.content for h in await r.search("面试", 5))

    async def test_top_returns_core(self, store: MemoryStore) -> None:
        await store.upsert("低", "fact", 0.1)
        await store.upsert("高", "fact", 0.9)
        r = KeywordRetriever(store)
        top = await r.top(1)
        assert top[0].content == "高"

    async def test_tokenize_english_multiword(self, store: MemoryStore) -> None:
        """英文多词查询必须按空格切成独立检索词，而不是拼成一个长词"""
        r = KeywordRetriever(store)
        terms = r._tokenize("my favorite color")
        assert "favorite" in terms
        assert "color" in terms
        assert "myfavoritecolor" not in terms  # 整串不应被当作单一 token

    async def test_english_search(self, store: MemoryStore) -> None:
        """英文记忆能通过空格分词被 LIKE 检索命中"""
        await store.upsert("User's favorite color is blue", "fact", 0.7)
        await store.upsert("User likes cats", "fact", 0.6)
        r = KeywordRetriever(store)
        hits = await r.search("favorite color", 5)
        assert any("blue" in h.content for h in hits)

    async def test_japanese_search(self, store: MemoryStore) -> None:
        """日语多字查询：假名词 / 长串都能通过 n-gram 命中"""
        await store.upsert("ユーザーの好きな食べ物は寿司です", "fact", 0.9)
        await store.upsert("猫が好き", "fact", 0.8)
        r = KeywordRetriever(store)
        hits = await r.search("好き", 5)
        assert any("寿司" in h.content for h in hits)
        hits2 = await r.search("好きな食べ物", 5)
        assert any("寿司" in h.content for h in hits2)

    async def test_cjk_single_char_query(self, store: MemoryStore) -> None:
        """CJK 单字查询（如「猫」/「コ」）必须命中，而不是被单字过滤丢弃"""
        await store.upsert("猫が好き", "fact", 0.8)
        await store.upsert("コーヒーが好き", "fact", 0.7)
        r = KeywordRetriever(store)
        # 单字汉字
        hits = await r.search("猫", 5)
        assert any("猫が好き" in h.content for h in hits)
        # 单字假名（「コ」出现在「コーヒー」中）
        hits2 = await r.search("コ", 5)
        assert any("コーヒー" in h.content for h in hits2)


class _MockLLM(BaseLLM):
    def __init__(self, response: str) -> None:
        self._response = response
        self.last_messages = None

    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        personality: str = "",
        tools: list[dict] | None = None,
    ) -> AsyncIterator[str]:
        yield ""

    async def chat_stream_with_tools(
        self,
        messages: list[dict[str, str]],
        tools: list[dict],
        personality: str = "",
    ) -> AsyncIterator[LLMStreamEvent]:
        yield {"type": "text", "content": self._response}

    async def chat_complete(self, messages, personality: str = "", temperature: float | None = None) -> str:
        self.last_messages = messages
        return self._response


class TestMemoryExtractor:
    async def test_extract_parses_json(self) -> None:
        llm = _MockLLM('{"memories": [{"content": "用户叫小明", "kind": "fact", "importance": 0.9}]}')
        ex = MemoryExtractor(llm, lambda f: "提取记忆")
        result = await ex.extract([{"role": "user", "content": "我叫小明"}])
        assert result == [{"content": "用户叫小明", "kind": "fact", "importance": 0.9}]

    async def test_extract_handles_code_fence(self) -> None:
        llm = _MockLLM('```json\n{"memories": [{"content": "喜欢猫", "kind": "fact", "importance": 0.4}]}\n```')
        ex = MemoryExtractor(llm, lambda f: "提取记忆")
        result = await ex.extract([{"role": "user", "content": "我喜欢猫"}])
        assert len(result) == 1
        assert result[0]["content"] == "喜欢猫"

    async def test_extract_clamps_importance(self) -> None:
        llm = _MockLLM('{"memories": [{"content": "x", "importance": 5}]}')
        ex = MemoryExtractor(llm, lambda f: "提取记忆")
        result = await ex.extract([{"role": "user", "content": "x"}])
        assert result[0]["importance"] == 1.0

    async def test_extract_empty_when_no_llm(self) -> None:
        ex = MemoryExtractor(None, lambda f: "x")
        assert ex.available is False
        assert await ex.extract([{"role": "user", "content": "hi"}]) == []

    async def test_summarize_returns_text(self) -> None:
        llm = _MockLLM("新摘要内容")
        ex = MemoryExtractor(llm, lambda f: "摘要提示词")
        assert await ex.summarize("旧摘要", [{"role": "user", "content": "你好"}]) == "新摘要内容"

    async def test_extract_includes_existing_memories(self) -> None:
        llm = _MockLLM('{"memories": []}')
        ex = MemoryExtractor(llm, lambda f: "提示词 {{EXISTING_MEMORIES}}")
        await ex.extract(
            [{"role": "user", "content": "我叫小明"}],
            existing_memories=["用户喜欢猫", "用户叫小明"],
        )
        joined = str(llm.last_messages)
        assert "用户喜欢猫" in joined
        assert "用户叫小明" in joined
        assert "（无）" not in joined  # 有内容时不显示占位空值

    async def test_extract_no_existing_renders_empty(self) -> None:
        llm = _MockLLM('{"memories": []}')
        ex = MemoryExtractor(llm, lambda f: "提示词 {{EXISTING_MEMORIES}}")
        await ex.extract([{"role": "user", "content": "hi"}])
        assert "（无）" in str(llm.last_messages)

    async def test_summarize_includes_existing_memories(self) -> None:
        llm = _MockLLM("新摘要")
        ex = MemoryExtractor(llm, lambda f: "提示词 {{EXISTING_MEMORIES}}")
        await ex.summarize(
            "旧摘要",
            [{"role": "user", "content": "你好"}],
            existing_memories=["用户下周三有面试"],
        )
        assert "用户下周三有面试" in str(llm.last_messages)


@pytest.fixture
async def service_factory(tmp_path):
    """提供一个 (db, store, make) 元组：make(cfg, llm) 构造 MemoryService。

    用真实 Database（临时文件）以获得 conversations + settings 表与游标查询的真实行为。
    """
    db = Database(str(tmp_path / "mem.db"))
    await db.init()
    store = MemoryStore(db)
    await store.init()

    def make(cfg: MemoryConfig | None = None, llm=None) -> MemoryService:
        cfg = cfg or MemoryConfig()
        retriever = KeywordRetriever(store)
        extractor = MemoryExtractor(llm, lambda f: "prompt")
        return MemoryService(cfg, store, retriever, extractor, db)

    yield db, store, make
    await db.conn.close()


class TestMemoryService:
    async def test_build_context_merges_core_and_query_dedup(self, service_factory) -> None:
        db, store, make = service_factory
        await store.upsert("用户喜欢喝咖啡", "fact", 0.9)  # 核心记忆 + query 命中
        await store.upsert("用户的名字是小明", "fact", 0.95)  # 核心记忆，非 query 命中
        await store.upsert("今天天气不错", "fact", 0.2)  # 非核心、非 query 命中

        svc = make(MemoryConfig(enabled=True, core_memories=2, max_context_memories=5))
        ctx = await svc.build_context("人格设定", "咖啡")
        assert "人格设定" in ctx
        assert "咖啡" in ctx  # query 命中
        assert "小明" in ctx  # 核心记忆不依赖 query 也会注入
        assert ctx.count("咖啡") == 1  # 去重，咖啡既在核心又在 query 命中只出现一次
        assert "天气" not in ctx  # 既非核心也非 query 命中，不注入

        # 关闭后原样返回人格
        svc_off = make(MemoryConfig(enabled=False))
        assert await svc_off.build_context("人格设定", "咖啡") == "人格设定"

    async def test_maybe_extract_advances_cursor(self, service_factory) -> None:
        db, store, make = service_factory
        await db.save_message("user", "我叫小明")
        await db.save_message("assistant", "你好小明")
        llm = _MockLLM('{"memories": [{"content": "用户叫小明", "kind": "fact", "importance": 0.9}]}')
        svc = make(MemoryConfig(enabled=True, extract_every_n_turns=1), llm=llm)

        await svc.maybe_extract()
        assert int(await db.get_setting(SETTING_KEY_LAST_EXTRACT_ID, "0")) == 2
        assert any("小明" in m.content for m in await svc.list_memories())

        # 无新消息再次调用 → no-op，游标不变
        await svc.maybe_extract()
        assert int(await db.get_setting(SETTING_KEY_LAST_EXTRACT_ID, "0")) == 2

    async def test_extract_throttle_respects_n(self, service_factory) -> None:
        db, store, make = service_factory
        llm = _MockLLM('{"memories": [{"content": "x", "kind": "fact", "importance": 0.5}]}')
        svc = make(MemoryConfig(enabled=True, extract_every_n_turns=3), llm=llm)

        # 第 1 轮：新消息但不提取
        await db.save_message("user", "a")
        await svc.maybe_extract()
        assert await svc.list_memories() == []
        assert int(await db.get_setting(SETTING_KEY_TURN_COUNT, "0")) == 1

        # 第 2 轮：仍不提取
        await db.save_message("user", "b")
        await svc.maybe_extract()
        assert await svc.list_memories() == []
        assert int(await db.get_setting(SETTING_KEY_TURN_COUNT, "0")) == 2

        # 第 3 轮：触发提取，计数归零
        await db.save_message("user", "c")
        await svc.maybe_extract()
        assert len(await svc.list_memories()) == 1
        assert int(await db.get_setting(SETTING_KEY_TURN_COUNT, "0")) == 0

    async def test_maybe_summarize_folds_when_over_threshold(self, service_factory) -> None:
        db, store, make = service_factory
        for i in range(3):
            await db.save_message("user", f"msg{i}")  # ids 1,2,3
        llm = _MockLLM("这是新摘要")
        svc = make(
            MemoryConfig(
                enabled=True,
                extract_every_n_turns=1,
                summary_trigger_messages=2,
                summary_keep_recent=1,
            ),
            llm=llm,
        )

        await svc.maybe_extract()
        summary, covered = await store.get_summary()
        assert summary == "这是新摘要"
        assert covered == 2  # max_id(3) - keep_recent(1) = 2
        text = await svc.get_summary_text()
        assert "这是新摘要" in text
        assert "简要回顾" in text

    async def test_remember_and_clear(self, service_factory) -> None:
        db, store, make = service_factory
        svc = make(MemoryConfig(enabled=True))

        m1 = await svc.remember("用户喜欢猫", "fact", 0.5)
        m2 = await svc.remember("用户喜欢猫", "fact", 0.8)  # 去重，取较大重要度
        assert m1.id == m2.id
        assert m2.importance == 0.8
        assert len(await svc.list_memories()) == 1

        # 模拟提取后产生的游标 / 计数
        await db.set_setting(SETTING_KEY_LAST_EXTRACT_ID, "5")
        await db.set_setting(SETTING_KEY_TURN_COUNT, "3")
        await store.set_summary("旧摘要", 4)

        await svc.clear_memories()
        assert await svc.list_memories() == []
        assert int(await db.get_setting(SETTING_KEY_LAST_EXTRACT_ID, "0")) == 0
        assert int(await db.get_setting(SETTING_KEY_TURN_COUNT, "0")) == 0
        assert await store.get_summary() == ("", 0)

    async def test_remember_prunes_over_cap(self, service_factory) -> None:
        db, store, make = service_factory
        svc = make(MemoryConfig(enabled=True, max_memories=2))

        await svc.remember("低重要度", "fact", 0.1)
        await svc.remember("高重要度", "fact", 0.9)
        await svc.remember("中重要度", "fact", 0.5)  # 触发淘汰，仅保留最高 2 条

        contents = {m.content for m in await svc.list_memories()}
        assert contents == {"高重要度", "中重要度"}

    async def test_remember_prune_false_defers_pruning(self, service_factory) -> None:
        """批量导入路径：prune=False 时暂不清理，统一 prune() 后才淘汰"""
        db, store, make = service_factory
        svc = make(MemoryConfig(enabled=True, max_memories=2))

        for i in range(4):
            await svc.remember(f"记忆{i}", "fact", 0.1 + i * 0.1, prune=False)
        assert len(await svc.list_memories()) == 4  # 未清理

        pruned = await svc.prune()
        assert pruned == 2
        contents = {m.content for m in await svc.list_memories()}
        assert contents == {"记忆2", "记忆3"}  # 保留重要度最高的 2 条

    async def test_extract_prunes_over_cap(self, service_factory) -> None:
        db, store, make = service_factory
        await db.save_message("user", "我叫小明，喜欢喝咖啡和吃寿司")
        llm = _MockLLM(
            '{"memories": ['
            '{"content": "名字", "kind": "fact", "importance": 0.9},'
            '{"content": "咖啡", "kind": "fact", "importance": 0.5},'
            '{"content": "寿司", "kind": "fact", "importance": 0.3}]}'
        )
        svc = make(MemoryConfig(enabled=True, extract_every_n_turns=1, max_memories=2), llm=llm)

        await svc.maybe_extract()
        contents = {m.content for m in await svc.list_memories()}
        assert contents == {"名字", "咖啡"}  # 批量提取后也只保留最高重要度的 2 条

    async def test_extract_passes_existing_memories(self, service_factory) -> None:
        db, store, _ = service_factory
        await store.upsert("用户喜欢猫", "fact", 0.5)
        llm = _MockLLM('{"memories": [{"content": "新记忆", "kind": "fact", "importance": 0.5}]}')
        retriever = KeywordRetriever(store)
        extractor = MemoryExtractor(llm, lambda f: "提示词 {{EXISTING_MEMORIES}}")
        svc = MemoryService(
            MemoryConfig(enabled=True, extract_every_n_turns=1),
            store,
            retriever,
            extractor,
            db,
        )
        await db.save_message("user", "hello")
        await svc.maybe_extract()
        # 已有记忆「用户喜欢猫」应随提取请求附带，供 LLM 跳过已记住的事实
        assert "用户喜欢猫" in str(llm.last_messages)
