"""访问控制 — 统一认证 + CSRF 防护 + 上游 URL 校验"""

import ipaddress
import secrets
from urllib.parse import urlparse

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from backend.config import config


def requires_auth() -> bool:
    """非 loopback 监听必须启用 token，避免配置误改后暴露全部本地 API。"""
    host = config.server.host.strip().lower()
    if host in {"localhost", "127.0.0.1", "::1"}:
        return False
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        # 主机名无法可靠判断时按远程主机处理
        return True


async def protect_remote_requests(request, call_next):
    """统一认证 + CSRF 防护。

    - 认证：仅非 loopback 部署校验 Bearer/HttpOnly Cookie（loopback 无需 token）。
    - CSRF：状态改动方法（POST/PUT/PATCH/DELETE）无论 loopback 一律执行同源
      Origin 校验，防止任何网页通过 no-cors 简单请求清空本地历史/记忆。
      携带 Bearer 的 API 客户端（浏览器无法跨站附带自定义 Auth 头）与无
      Origin 的桌面 Node/CLI 客户端跳过。
    """
    require_auth = requires_auth()

    token = config.server.auth_token.strip()
    auth_header = request.headers.get("authorization", "")
    is_bearer = auth_header.lower().startswith("bearer ")
    supplied = auth_header[7:].strip() if is_bearer else request.cookies.get("natsume_auth", "")

    is_api = request.url.path.startswith("/api/")

    # 1) 认证：仅非 loopback 部署需要
    if require_auth and is_api and not secrets.compare_digest(supplied, token):
        return JSONResponse({"detail": "未授权"}, status_code=401)

    # 2) CSRF：状态改动作无论 loopback 一律同源校验；带 Bearer 或非浏览器跳过
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not is_bearer:
        origin = request.headers.get("origin")
        if origin:
            expected = f"{request.url.scheme}://{request.headers.get('host', '')}"
            if not secrets.compare_digest(origin, expected):
                return JSONResponse({"detail": "跨站请求被拒绝"}, status_code=403)

    response = await call_next(request)
    # 3) 仅在非 loopback 部署下发 HttpOnly cookie，避免向每个静态资源重复注入 token；
    #    浏览器首次加载页面后 cookie 即已就位，脚本无需读取 token。
    if require_auth and not is_api and request.url.path in {"", "/", "/index.html"}:
        response.set_cookie(
            "natsume_auth",
            token,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            path="/",
        )
    return response


def validate_upstream_url(value: str) -> None:
    """限制模型探测目标为明确的 HTTP(S) URL，拒绝凭据嵌入和特殊协议。"""
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(status_code=400, detail="base_url 必须是 http 或 https 地址")
    if parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="base_url 不允许包含用户名或密码")
