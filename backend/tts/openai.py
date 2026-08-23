"""OpenAI 兼容 TTS API 适配器（基于 openai SDK）

支持 OpenAI TTS API 及所有兼容的服务商（如可灵、DeepSeek 等）。
使用 /v1/audio/speech 端点。
"""

import asyncio
import base64
import logging
from typing import Any

from openai import AsyncOpenAI

from backend.config import DEFAULT_OPENAI_BASE_URL
from backend.tts.base import BaseTTS

logger = logging.getLogger(__name__)

# TTS 合成超时（秒）：避免服务挂起时前端无限等待
TTS_TIMEOUT = 45.0

# 音频格式魔数检测
_AUDIO_MAGIC: dict[bytes, str] = {
    b"\xff\xfb": "mp3",
    b"\xff\xf3": "mp3",
    b"\xff\xf2": "mp3",
    b"\x49\x44\x33": "mp3",  # ID3 header
    b"\x52\x49\x46\x46": "wav",  # RIFF header
    b"\x4f\x67\x67\x53": "opus",  # OggS header
    b"\x66\x4c\x61\x43": "flac",  # fLaC header
    b"\x00\x00\x00\x20\x66\x74\x79\x70": "aac",  # MPEG-4 (AAC)
}


def _detect_audio_format(audio_bytes: bytes) -> str:
    """从音频数据的魔数字节检测实际格式

    当 response_format 为空时，用此函数检测服务端实际返回的格式。
    """
    for magic, fmt in _AUDIO_MAGIC.items():
        if audio_bytes[: len(magic)] == magic:
            return fmt
    logger.warning("[TTS] 无法检测音频格式（magic=%s），回退到 mp3", audio_bytes[:4].hex())
    return "mp3"


class OpenAITTSEngine(BaseTTS):
    """OpenAI 兼容 TTS API 适配器"""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_OPENAI_BASE_URL,
        model_name: str = "tts-1",
        voice: str = "alloy",
        speed: float = 1.0,
        response_format: str = "",
    ):
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url.rstrip("/"), timeout=TTS_TIMEOUT)
        self._model_name = model_name
        self._voice = voice
        self._speed = speed
        self._response_format = response_format

    async def close(self) -> None:
        """释放底层 HTTP 客户端连接（运行时重建时调用）"""
        await self._client.close()

    async def synthesize(self, text: str, voice: str | None = None) -> dict[str, Any]:
        """调用 OpenAI 兼容 TTS API 合成语音

        Args:
            text: 要合成的文本
            voice: 可选的语音覆盖，为 None 时使用默认语音

        Returns:
            {"audio": "<base64 编码音频>"}
        """
        selected_voice = voice or self._voice
        logger.info(
            "[TTS] OpenAI synthesize: text_len=%d | model=%s | voice=%s",
            len(text),
            self._model_name,
            selected_voice,
        )

        try:
            # 显式关键字参数调用（response_format 为空时不传，兼容不同 TTS 服务端）
            if self._response_format:
                response = await asyncio.wait_for(
                    self._client.audio.speech.create(
                        model=self._model_name,
                        input=text,
                        voice=selected_voice,
                        speed=self._speed,
                        response_format=self._response_format,  # type: ignore[arg-type]
                    ),
                    timeout=TTS_TIMEOUT,
                )
            else:
                response = await asyncio.wait_for(
                    self._client.audio.speech.create(
                        model=self._model_name,
                        input=text,
                        voice=selected_voice,
                        speed=self._speed,
                    ),
                    timeout=TTS_TIMEOUT,
                )
        except TimeoutError:
            raise TimeoutError("TTS 合成超时")

        # 读取音频内容
        audio_bytes = response.content
        audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")

        # 检测实际音频格式（优先级：配置 > 魔数检测 > 回退 mp3）
        actual_format = self._response_format or _detect_audio_format(audio_bytes)

        logger.info(
            "[TTS] OpenAI done: audio_len=%d | format=%s",
            len(audio_b64),
            actual_format,
        )
        return {"audio": audio_b64, "format": actual_format}
