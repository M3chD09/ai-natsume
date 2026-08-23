"""LLM 工厂 — 根据配置类型创建相应的 LLM 实例"""

from backend.llm.base import BaseLLM
from backend.llm.google import GoogleGenAILLM
from backend.llm.openai import OpenAILLM


def create_llm(cfg) -> BaseLLM:
    """LLM 工厂函数

    Args:
        cfg: LLMConfig 实例（包含 type 及对应参数字段）

    Returns:
        BaseLLM 子类实例

    Raises:
        ValueError: 不支持的 type
    """
    if cfg.type == "openai":
        return OpenAILLM(
            api_key=cfg.api_key,
            base_url=cfg.base_url,
            model_name=cfg.model_name,
            max_tokens=cfg.max_tokens,
            temperature=cfg.temperature,
        )
    elif cfg.type == "google":
        return GoogleGenAILLM(
            api_key=cfg.api_key,
            model_name=cfg.model_name,
            max_tokens=cfg.max_tokens,
            temperature=cfg.temperature,
        )
    else:
        raise ValueError(f"不支持的 LLM 类型: {cfg.type}")
