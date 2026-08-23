"""图片持久化存储工具 — 将聊天图片保存到磁盘"""

import asyncio
import base64
import binascii
import os
import uuid
from pathlib import Path
from urllib.parse import urlparse

import httpx

# 图片存储根目录（基于 data_dir）
_IMAGES_DIR = None

# 模块级复用客户端（避免每次下载都新建连接）
_CLIENT: httpx.AsyncClient | None = None

# 图片下载超时（秒）
_DOWNLOAD_TIMEOUT = 30.0
# 单张图片最大字节数，避免供应商响应导致内存/磁盘无限增长
_MAX_IMAGE_BYTES = 20 * 1024 * 1024


def _sniff_image_format(data: bytes) -> str | None:
    """根据魔数识别图像格式，未识别的返回 None（视为非图像数据）。"""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith(b"GIF8"):
        return ".gif"
    return None


def get_images_dir() -> Path:
    """获取图片存储目录的绝对路径"""
    global _IMAGES_DIR
    if _IMAGES_DIR is None:
        from backend.config import get_data_dir

        _IMAGES_DIR = Path(os.path.join(get_data_dir(), "images"))
        _IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    return _IMAGES_DIR


def ensure_image_dir() -> None:
    """确保图片存储目录存在"""
    get_images_dir().mkdir(parents=True, exist_ok=True)


def _get_client() -> httpx.AsyncClient:
    """获取复用的异步客户端（惰性创建）"""
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = httpx.AsyncClient(timeout=_DOWNLOAD_TIMEOUT, follow_redirects=False)
    return _CLIENT


async def close_client() -> None:
    """关闭复用的下载客户端（应用 shutdown 时调用）"""
    global _CLIENT
    if _CLIENT is not None:
        await _CLIENT.aclose()
        _CLIENT = None


def _write_image(filepath: Path, data: bytes) -> None:
    """将图片数据写入磁盘（供 to_thread 调用）"""
    with open(filepath, "wb") as f:
        f.write(data)


def _generate_filename(ext: str = ".png") -> str:
    """生成唯一文件名（默认 PNG）"""
    return f"{uuid.uuid4().hex}{ext}"


def _validate_image_url(image_url: str) -> None:
    """校验供应商返回的图片 URL，拒绝非 HTTP(S) 和内嵌凭据 URL。"""
    parsed = urlparse(image_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("图片 URL 必须使用 http 或 https")
    if parsed.username or parsed.password:
        raise ValueError("图片 URL 不允许包含用户名或密码")


def _decode_base64_image(base64_str: str) -> bytes:
    """解码并限制 base64 图片大小；校验收到的数据确实是图像。"""
    if "," in base64_str:
        base64_str = base64_str.split(",", 1)[1]
    # 拒绝非图片 data URL（如 data:text/html,...），长度限制也提前把内存占用卡住
    if len(base64_str) > (_MAX_IMAGE_BYTES * 4 // 3 + 4):
        raise ValueError("图片大小超过限制")
    try:
        data = base64.b64decode(base64_str, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ValueError("图片 base64 数据无效") from e
    if len(data) > _MAX_IMAGE_BYTES:
        raise ValueError("图片大小超过限制")
    # 魔数校验：base64 内容必须是可识别的图像格式，拒绝 HTML/JS 等伪装图片
    if _sniff_image_format(data) is None:
        raise ValueError("图片数据格式无效")
    return data


def save_image_from_base64(base64_str: str) -> str:
    """将 base64 图片数据保存到磁盘

    Args:
        base64_str: 纯 base64 字符串（不含 data:image/... 前缀）

    Returns:
        相对路径: data/images/{filename}.png
    """
    ensure_image_dir()
    # 解码前校验并限制大小，避免异常响应占满内存或磁盘
    image_data = _decode_base64_image(base64_str)
    ext = _sniff_image_format(image_data) or ".png"
    filename = _generate_filename(ext)
    filepath = get_images_dir() / filename

    _write_image(filepath, image_data)

    return f"data/images/{filename}"


async def save_image_from_url(image_url: str) -> str:
    """从 URL 下载图片并保存到磁盘

    扩展名按魔数识别（不信任 Content-Type 头）；不跟随重定向，并限制响应体大小。

    Args:
        image_url: 图片 URL

    Returns:
        相对路径: data/images/{filename}
    """
    _validate_image_url(image_url)
    ensure_image_dir()
    client = _get_client()
    async with client.stream("GET", image_url) as resp:
        if 300 <= resp.status_code < 400:
            raise ValueError("图片 URL 不允许重定向")
        resp.raise_for_status()
        content_length = resp.headers.get("content-length", "")
        try:
            content_length_value = int(content_length)
        except ValueError:
            content_length_value = 0
        if content_length_value > _MAX_IMAGE_BYTES:
            raise ValueError("图片大小超过限制")
        chunks: list[bytes] = []
        total = 0
        async for chunk in resp.aiter_bytes():
            total += len(chunk)
            if total > _MAX_IMAGE_BYTES:
                raise ValueError("图片大小超过限制")
            chunks.append(chunk)

    image_data = b"".join(chunks)
    # 以魔数识别真实格式（不信任 Content-Type 头，可能被供应商回显/伪造）
    sniffed = _sniff_image_format(image_data)
    if sniffed is None:
        raise ValueError("图片数据格式无效")
    ext = sniffed
    filename = _generate_filename(ext)
    filepath = get_images_dir() / filename
    await asyncio.to_thread(_write_image, filepath, image_data)
    return f"data/images/{filename}"
