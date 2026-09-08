"""图片生成模块单元测试"""

import asyncio
import base64
from typing import Any, cast

import httpx

from backend.image.openai import AgnesImageGenerator, _is_retryable, _normalize_size


class TestIsRetryable:
    def test_timeout_not_retryable(self) -> None:
        """超时一次等于再等一个完整生成周期，不应重试"""
        assert _is_retryable(httpx.ReadTimeout("too slow")) is False

    def test_connect_error_retryable(self) -> None:
        assert _is_retryable(httpx.ConnectError("refused")) is True

    def test_http_5xx_retryable(self) -> None:
        resp = httpx.Response(502, request=httpx.Request("POST", "https://x"))
        assert _is_retryable(httpx.HTTPStatusError("bad", request=resp.request, response=resp)) is True

    def test_http_4xx_not_retryable(self) -> None:
        resp = httpx.Response(400, request=httpx.Request("POST", "https://x"))
        assert _is_retryable(httpx.HTTPStatusError("bad", request=resp.request, response=resp)) is False

    def test_unknown_error_not_retryable(self) -> None:
        assert _is_retryable(RuntimeError("boom")) is False

    # ---- OpenAI SDK 异常（生产中最常见的重试分支） ----

    def test_openai_api_connection_error_retryable(self) -> None:
        from openai import APIConnectionError

        assert _is_retryable(APIConnectionError(request=cast(Any, httpx.Request("POST", "https://x")))) is True

    def test_openai_internal_server_error_retryable(self) -> None:
        from openai import InternalServerError

        req = httpx.Request("POST", "https://x")
        resp = httpx.Response(500, request=req)
        assert _is_retryable(InternalServerError(message="boom", response=cast(Any, resp), body=None)) is True

    def test_openai_api_timeout_not_retryable(self) -> None:
        """APITimeoutError 继承 APIConnectionError，但按类名判断应落入不重试"""
        from openai import APITimeoutError

        assert _is_retryable(APITimeoutError(request=cast(Any, httpx.Request("POST", "https://x")))) is False


class TestAgnesImageGenerator:
    def test_normalize_unicode_multiplication_sign(self) -> None:
        assert _normalize_size(" 1024×1024 ") == "1024x1024"

    def test_retry_without_unsupported_negative_prompt(self, monkeypatch) -> None:
        """Agnes 2.5 文生图队列返回不支持负向词时，应降级重试"""
        request = httpx.Request("POST", "https://agnes.test/images/generations")
        bodies = []

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs) -> None:
                pass

            async def post(self, path: str, *, json: dict) -> httpx.Response:
                bodies.append(json)
                if len(bodies) == 1:
                    return httpx.Response(
                        400,
                        json={"message": "negative_prompt is not supported by text image queue"},
                        request=request,
                    )
                return httpx.Response(200, json={"data": [{"b64_json": "aW1hZ2U="}]}, request=request)

            async def aclose(self) -> None:
                pass

        monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
        generator = AgnesImageGenerator(
            api_key="test-key",
            base_url="https://agnes.test/v1",
            model_name="agnes-image-2.5-flash",
            size="1024×1024",
        )
        result = asyncio.run(generator.generate("1girl", "lowres"))

        assert result == {"base64": "aW1hZ2U="}
        assert len(bodies) == 2
        assert bodies[0]["size"] == "1024x1024"
        assert bodies[0]["extra_body"]["negative_prompt"] == "lowres"
        assert "negative_prompt" not in bodies[1]["extra_body"]


class TestImageFormatSniff:
    """图片魔数校验 — 拒绝伪装成图片的非图像数据"""

    def test_sniff_png(self) -> None:
        from backend.image.storage import _sniff_image_format

        assert _sniff_image_format(b"\x89PNG\r\n\x1a\n" + b"rest") == ".png"

    def test_sniff_jpeg(self) -> None:
        from backend.image.storage import _sniff_image_format

        assert _sniff_image_format(b"\xff\xd8\xff\xe0" + b"rest") == ".jpg"

    def test_sniff_webp(self) -> None:
        from backend.image.storage import _sniff_image_format

        assert _sniff_image_format(b"RIFF\x00\x00\x00\x00WEBP") == ".webp"

    def test_sniff_gif(self) -> None:
        from backend.image.storage import _sniff_image_format

        assert _sniff_image_format(b"GIF89a" + b"rest") == ".gif"

    def test_sniff_rejects_html(self) -> None:
        from backend.image.storage import _sniff_image_format

        assert _sniff_image_format(b"<html><script>alert(1)</script>") is None

    def test_decode_base64_rejects_html(self) -> None:
        """base64 解码后必须是图像，HTML/JS 伪装 base64 应被拒绝"""
        import pytest

        from backend.image.storage import _decode_base64_image

        html_b64 = base64.b64encode(b"<html><body>fake</body></html>").decode()
        with pytest.raises(ValueError):
            _decode_base64_image(html_b64)

    def test_decode_base64_accepts_png(self) -> None:
        from backend.image.storage import _decode_base64_image

        # 简单构造一个格式合法的 PNG 魔数（后接任意字节，不打开真实文件）
        png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32).decode()
        data = _decode_base64_image(png_b64)
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
