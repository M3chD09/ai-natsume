"""图片生成抽象基类 — 预留多后端扩展"""

from abc import ABC, abstractmethod
from typing import Any


class BaseImageGenerator(ABC):
    """图片生成抽象基类
    支持: API (DALL-E / SD API) 等
    """

    @abstractmethod
    async def generate(self, prompt: str, negative_prompt: str = "") -> dict[str, Any]:
        """生成图片

        Args:
            prompt: 正向提示词
            negative_prompt: 负向提示词

        Returns:
            {"image_url": "https://...", "base64": "..."}
        """
        pass
