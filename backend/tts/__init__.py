"""TTS 工厂 — 根据配置类型创建相应的 TTS 实例"""

from backend.tts.base import BaseTTS
from backend.tts.openai import OpenAITTSEngine


def create_tts(cfg) -> BaseTTS:
    """TTS 工厂函数

    Args:
        cfg: TTSConfig 实例（包含 type 及对应参数字段）

    Returns:
        BaseTTS 子类实例

    Raises:
        ValueError: 不支持的 type
    """
    if cfg.type == "openai":
        return OpenAITTSEngine(
            api_key=cfg.api_key,
            base_url=cfg.base_url,
            model_name=cfg.model_name,
            voice=cfg.voice,
            speed=cfg.speed,
            response_format=cfg.response_format,
        )
    else:
        raise ValueError(f"不支持的 TTS 类型: {cfg.type}")
