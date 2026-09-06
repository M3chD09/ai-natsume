"""云端 API 图片生成适配器

支持: OpenAI DALL-E / Agnes Image / Stable Diffusion API / NovelAI 等
所有兼容 OpenAI /v1/images/generations 格式的服务商。

架构:
  - OpenAICompatImageGenerator: 使用 OpenAI SDK，response_format 在请求体顶层
  - AgnesImageGenerator: 使用 httpx，response_format 在 extra_body 内
  - create_image_generator(): 工厂函数，根据模型名或配置自动选择适配器
"""

import asyncio
import logging
from copy import deepcopy
from typing import Any

import httpx
from openai import AsyncOpenAI

from backend.config import DEFAULT_OPENAI_BASE_URL
from backend.image.base import BaseImageGenerator

logger = logging.getLogger(__name__)


def _normalize_size(size: str) -> str:
    """把配置中容易误输入的 Unicode 乘号换成 API 要求的半角 x"""
    return size.strip().replace("×", "x")


def _is_retryable(exc: Exception) -> bool:
    """判断异常是否为可重试的临时错误（连接失败 / 5xx）

    超时（httpx.TimeoutException，含 ReadTimeout）不重试：图片生成单次可能耗时
    接近 120s 超时上限，重试等于再等一个完整生成周期，通常只会再次超时。
    """
    if isinstance(exc, httpx.TimeoutException):
        return False
    if isinstance(exc, httpx.ConnectError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    # OpenAI SDK：连接 / 服务端错误（不含 APITimeoutError，理由同超时）
    return exc.__class__.__name__ in ("APIConnectionError", "InternalServerError")


async def _with_single_retry(coro_factory) -> Any:
    """执行一次网络调用；可重试错误间隔 1s 后重试一次，降低瞬时抖动导致的失败"""
    try:
        return await coro_factory()
    except Exception as exc:
        if not _is_retryable(exc):
            raise
        await asyncio.sleep(1.0)
        return await coro_factory()


class OpenAICompatImageGenerator(BaseImageGenerator):
    """OpenAI 兼容模式：使用 OpenAI SDK，response_format 在请求体顶层

    适用于: OpenAI DALL-E 3 / Stable Diffusion API / NovelAI 等
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_OPENAI_BASE_URL,
        model_name: str = "dall-e-3",
        size: str = "1024x1024",
        ratio: str = "1:1",
        response_format: str = "b64_json",
        n: int = 1,
    ):
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url.rstrip("/"))
        self._model_name = model_name
        self._size = _normalize_size(size)
        self._ratio = ratio
        self._response_format = response_format
        self._n = n

    async def close(self) -> None:
        """释放底层 HTTP 客户端连接（运行时重建时调用）"""
        await self._client.close()

    async def generate(self, prompt: str, negative_prompt: str = "") -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self._model_name,
            "prompt": prompt,
            "n": self._n,
        }

        size_upper = self._size.upper()
        if size_upper in ("1K", "2K", "3K", "4K"):
            kwargs["size"] = size_upper
            kwargs["extra_body"] = {"ratio": self._ratio}
        elif self._size:
            kwargs["size"] = self._size

        if negative_prompt:
            # 与 ratio 等已有 extra_body 字段共存，避免覆盖
            kwargs["extra_body"] = {**(kwargs.get("extra_body") or {}), "negative_prompt": negative_prompt}

        if self._response_format:
            kwargs["response_format"] = self._response_format

        response = await _with_single_retry(lambda: self._client.images.generate(**kwargs))

        image_data = response.data[0]
        result: dict[str, str] = {}
        if image_data.b64_json:
            result["base64"] = image_data.b64_json
        if image_data.url:
            result["image_url"] = image_data.url

        return result


class AgnesImageGenerator(BaseImageGenerator):
    """Agnes 模式：使用 httpx，response_format 在 extra_body 内

    Agnes API 要求 response_format 嵌套在 extra_body 对象中，而非放在请求体顶层。
    OpenAI SDK 的 extra_body 参数会被合并到顶层，无法满足需求，因此使用 httpx。
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_OPENAI_BASE_URL,
        model_name: str = "agnes-v2.1-flash",
        size: str = "1024x1024",
        ratio: str = "1:1",
        response_format: str = "b64_json",
        extra_body: dict[str, Any] | None = None,
        n: int = 1,
    ):
        self._httpx_client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=120.0,
        )
        self._model_name = model_name
        self._size = _normalize_size(size)
        self._ratio = ratio
        self._response_format = response_format
        self._extra_body = extra_body or {}
        self._n = n

    async def close(self) -> None:
        """释放底层 HTTP 客户端连接（运行时重建时调用）"""
        await self._httpx_client.aclose()

    async def generate(self, prompt: str, negative_prompt: str = "") -> dict[str, Any]:
        extra_body: dict[str, Any] = {}

        size_upper = self._size.upper()
        if size_upper in ("1K", "2K", "3K", "4K"):
            effective_size = size_upper
            extra_body["ratio"] = self._ratio
        elif self._size:
            effective_size = self._size
        else:
            effective_size = "2K"  # 档位制默认值，与 Agnes API 默认分辨率一致

        if self._response_format:
            extra_body["response_format"] = self._response_format

        if self._extra_body:
            extra_body.update(self._extra_body)

        if negative_prompt:
            extra_body["negative_prompt"] = negative_prompt

        body: dict[str, Any] = {
            "model": self._model_name,
            "prompt": prompt,
            "n": self._n,
            "size": effective_size,
            "extra_body": extra_body,
        }

        async def _do_post() -> httpx.Response:
            resp = await self._httpx_client.post("/images/generations", json=body)

            # 部分文生图队列不支持 negative_prompt。
            # 保留正向提示词并去掉负向词重试一次，比让整张图必然失败更可用。
            if resp.status_code == 400 and "negative_prompt is not supported" in resp.text:
                adjusted_body = deepcopy(body)
                adjusted_body["extra_body"].pop("negative_prompt", None)
                logger.info("[IMAGE] negative_prompt unsupported; retrying without it")
                resp = await self._httpx_client.post("/images/generations", json=adjusted_body)

            resp.raise_for_status()
            return resp

        response = await _with_single_retry(_do_post)
        data = response.json()

        result: dict[str, str] = {}
        image_data = data.get("data", [{}])[0]
        if isinstance(image_data, dict):
            if image_data.get("b64_json"):
                result["base64"] = image_data["b64_json"]
            if image_data.get("url"):
                result["image_url"] = image_data["url"]

        return result


# ========== 模式解析 ==========


def resolve_image_mode(cfg) -> str:
    """解析图片生成模式

    优先级：config 中显式设置 mode > 根据 extra_body / 模型名推断。
    - "agnes": 使用 httpx 请求，response_format 在 extra_body 内
    - "dalle": 使用 OpenAI SDK，response_format 在请求体顶层

    Args:
        cfg: ImageConfig 实例

    Returns:
        "agnes" 或 "dalle"
    """
    if cfg.mode and cfg.mode in ("agnes", "dalle"):
        return cfg.mode
    # 便捷推断（非兼容逻辑）：显式提供了 extra_body，或模型名包含 agnes → 按 agnes 处理
    if cfg.extra_body is not None or "agnes" in (cfg.model_name or "").lower():
        return "agnes"
    return "dalle"
