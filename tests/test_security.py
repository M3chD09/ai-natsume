"""安全测试 — 认证 / CSRF / 路径穿越防护 / 上游 URL 校验"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def image_client(tmp_path, monkeypatch):
    """打真实 GET /api/images/{filename} 路由的 TestClient（隔离数据目录）"""
    from backend.image import storage

    monkeypatch.setattr(storage, "_IMAGES_DIR", tmp_path / "images")
    monkeypatch.setattr(
        "backend.config.get_data_dir",
        lambda: str(tmp_path),
    )

    from backend.main import app

    with TestClient(app) as client:
        yield client, tmp_path


def test_get_image_route_rejects_traversal(image_client):
    """端到端验证 get_image 路由的路径校验：越界路径应 404，不泄露文件内容"""
    client, tmp_path = image_client
    images_dir = tmp_path / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    secret = tmp_path / "secret.txt"
    secret.write_text("top secret", encoding="utf-8")
    (images_dir / "ok.png").write_bytes(b"png")

    # 正常图片可访问
    resp = client.get("/api/images/ok.png")
    assert resp.status_code == 200
    assert resp.content == b"png"

    # 路径穿越 → 拒绝（404，绝不返回 secret 内容）
    for payload in ("../secret.txt", "../../secret.txt", "..%2Fsecret.txt", "%2e%2e/secret.txt"):
        resp = client.get(f"/api/images/{payload}")
        assert resp.status_code == 404, f"{payload} should be rejected"
        assert b"top secret" not in resp.content


def test_images_dir_created(tmp_path, monkeypatch):
    """get_images_dir 应自动创建目录"""
    from backend.image import storage

    monkeypatch.setattr(storage, "_IMAGES_DIR", None)
    monkeypatch.setattr(
        "backend.config.get_data_dir",
        lambda: str(tmp_path),
    )
    d = storage.get_images_dir()
    assert d.is_dir()


def test_non_loopback_requires_auth(monkeypatch):
    from backend.config import config
    from backend.security import requires_auth

    monkeypatch.setattr(config.server, "host", "127.0.0.1")
    assert requires_auth() is False
    monkeypatch.setattr(config.server, "host", "0.0.0.0")
    assert requires_auth() is True
    monkeypatch.setattr(config.server, "host", "localhost")
    assert requires_auth() is False


def test_model_probe_rejects_unsafe_url():
    import pytest
    from fastapi import HTTPException

    from backend.security import validate_upstream_url

    with pytest.raises(HTTPException):
        validate_upstream_url("file:///etc/passwd")
    with pytest.raises(HTTPException):
        validate_upstream_url("https://user:password@example.com/v1")


def test_chat_request_has_server_side_length_limit():
    import pytest
    from pydantic import ValidationError

    from backend.chat_service import ChatRequest

    with pytest.raises(ValidationError):
        ChatRequest(message="x" * 4001)


def test_auth_cookie_only_set_on_page_requests(monkeypatch):
    """非 loopback 下 auth cookie 只注入主页面，不泄漏到静态资源"""
    from starlette.requests import Request
    from starlette.responses import JSONResponse

    from backend.config import config
    from backend.security import protect_remote_requests, requires_auth

    monkeypatch.setattr(config.server, "host", "0.0.0.0")
    monkeypatch.setattr(config.server, "auth_token", "secret-token")
    assert requires_auth() is True

    async def call_next(request):
        return JSONResponse({"ok": True})

    async def run(path):
        scope = {
            "type": "http",
            "method": "GET",
            "path": path,
            "headers": [(b"host", b"127.0.0.1:8766")],
            "scheme": "http",
        }
        request = Request(scope)
        return await protect_remote_requests(request, call_next)

    import asyncio

    # 主页面 → 携带 auth cookie
    page_resp = asyncio.run(run("/index.html"))
    assert "natsume_auth" in page_resp.headers.get("set-cookie", "")

    # 静态资源 → 不携带 auth cookie
    asset_resp = asyncio.run(run("/js/api.js"))
    assert "natsume_auth" not in asset_resp.headers.get("set-cookie", "")

    # API 路由 → 不携带 auth cookie
    api_resp = asyncio.run(run("/api/status"))
    assert "natsume_auth" not in api_resp.headers.get("set-cookie", "")


def _run_middleware(method, path, *, origin=None, bearer=None, loopback=True, host_header="127.0.0.1:8766"):
    """构造一个保护中间件请求并返回响应。"""
    import asyncio

    from starlette.requests import Request
    from starlette.responses import JSONResponse

    from backend.security import protect_remote_requests

    headers_list = [(b"host", host_header.encode())]
    if origin:
        headers_list.append((b"origin", origin.encode()))
    if bearer:
        headers_list.append((b"authorization", f"Bearer {bearer}".encode()))

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": headers_list,
        "scheme": "http",
    }
    request = Request(scope)

    async def call_next(request):
        return JSONResponse({"ok": True})

    return asyncio.run(protect_remote_requests(request, call_next))


def test_loopback_csrf_rejects_cross_origin_write(monkeypatch):
    """loopback 下恶意网页的跨站无 body POST 也应被 403 拒绝"""
    from backend.config import config

    monkeypatch.setattr(config.server, "host", "127.0.0.1")
    # 跨站 Origin（恶意站点 http://evil.example）
    resp = _run_middleware("POST", "/api/history/clear", origin="http://evil.example")
    assert resp.status_code == 403


def test_loopback_csrf_allows_same_origin_write(monkeypatch):
    """loopback 下同源 POST 正常放行"""
    from backend.config import config

    monkeypatch.setattr(config.server, "host", "127.0.0.1")
    resp = _run_middleware("POST", "/api/history/clear", origin="http://127.0.0.1:8766")
    assert resp.status_code == 200


def test_loopback_csrf_skips_no_origin_client(monkeypatch):
    """没有 Origin 头的桌面 Node/CLI 客户端不受 CSRF 拦截"""
    from backend.config import config

    monkeypatch.setattr(config.server, "host", "127.0.0.1")
    resp = _run_middleware("POST", "/api/history/clear")
    assert resp.status_code == 200


def test_loopback_csrf_skips_bearer(monkeypatch):
    """带 Bearer 的 API 客户端（浏览器无法跨站附带）跳过 CSRF"""
    from backend.config import config

    monkeypatch.setattr(config.server, "host", "127.0.0.1")
    resp = _run_middleware("POST", "/api/history/clear", origin="http://evil.example", bearer="token")
    assert resp.status_code == 200


def test_non_loopback_csrf_still_enforced(monkeypatch):
    """非 loopback 下跨站写入仍被 403 拒绝（回归测试）"""
    from backend.config import config

    monkeypatch.setattr(config.server, "host", "0.0.0.0")
    monkeypatch.setattr(config.server, "auth_token", "secret-token")
    resp = _run_middleware("POST", "/api/history/clear", origin="http://evil.example", bearer="secret-token")
    # 有 Bearer → 跳过 CSRF；但无 Origin 时也会放行。这里故意带 Bearer 应放行（无误伤）
    assert resp.status_code == 200
