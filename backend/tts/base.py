"""TTS 抽象基类 — 支持多后端扩展"""

from abc import ABC, abstractmethod
from typing import Any


class BaseTTS(ABC):
    """TTS 抽象基类

    支持:
    - openai: OpenAI 兼容 TTS API
    """

    @abstractmethod
    async def synthesize(self, text: str, voice: str | None = None) -> dict[str, Any]:
        """将文本合成为语音

        Args:
            text: 要合成的文本
            voice: 可选的语音覆盖，为 None 时使用默认语音

        Returns:
            {"audio": "<base64 编码音频>", "format": "<音频格式>"}  — 与前端期望的格式一致
        """
        pass
