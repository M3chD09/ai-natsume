"""图片生成模块 — 工厂函数 + 抽象基类"""

from backend.config import ImageConfig
from backend.image.base import BaseImageGenerator


def create_image_generator(cfg: ImageConfig) -> BaseImageGenerator | None:
    """创建图片生成器实例

    Args:
        cfg: ImageConfig 配置对象

    Returns:
        BaseImageGenerator 实例，type 不匹配时返回 None
    """
    if cfg.type == "openai":
        from backend.image.openai import AgnesImageGenerator, OpenAICompatImageGenerator, resolve_image_mode

        if resolve_image_mode(cfg) == "agnes":
            return AgnesImageGenerator(
                api_key=cfg.api_key,
                base_url=cfg.base_url,
                model_name=cfg.model_name,
                size=cfg.size,
                ratio=cfg.ratio,
                response_format=cfg.response_format,
                extra_body=cfg.extra_body,
                n=cfg.n,
            )
        return OpenAICompatImageGenerator(
            api_key=cfg.api_key,
            base_url=cfg.base_url,
            model_name=cfg.model_name,
            size=cfg.size,
            ratio=cfg.ratio,
            response_format=cfg.response_format,
            n=cfg.n,
        )
    else:
        import logging

        logging.getLogger(__name__).warning("不支持的图片生成器类型: %s", cfg.type)
        return None
