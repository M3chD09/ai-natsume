"""服务实例构建 — 统一的 LLM / Image / TTS / Trigger 初始化与重建入口

启动（backend.main 的 lifespan）与运行时热更新（backend.settings）共用本模块，
避免两套近乎相同的"创建 → 挂载到 AppContext"逻辑重复维护。
"""

from __future__ import annotations

import asyncio
import logging

from backend.config import SceneTriggerConfig
from backend.image.trigger import ImagePromptData

logger = logging.getLogger(__name__)


def _schedule_close(service) -> None:
    """尽力而为地关闭旧服务实例持有的 HTTP 客户端

    AsyncOpenAI / httpx.AsyncClient / genai.Client 均提供异步 close()。
    在事件循环运行中（运行时热更新路径）通过 create_task 调度关闭；
    无运行循环时（纯同步测试环境）直接忽略，避免阻塞。
    """
    if service is None:
        return
    close_fn = getattr(service, "close", None)
    if close_fn is None:
        return
    try:
        asyncio.get_event_loop().create_task(close_fn())
    except RuntimeError:
        pass


def rebuild_llm(ctx) -> None:
    """根据当前配置创建（或重建）LLM 实例并挂载到 ctx"""
    from backend.config import config
    from backend.llm import create_llm

    _schedule_close(getattr(ctx, "llm", None))
    ctx.llm = create_llm(config.llm)
    if getattr(ctx, "memory", None) is not None:
        set_llm = getattr(ctx.memory, "set_llm", None)
        if set_llm is not None:
            set_llm(ctx.llm)


def rebuild_image(ctx) -> None:
    """根据当前配置创建（或重建）图片生成器实例并挂载到 ctx"""
    from backend.config import config
    from backend.image import create_image_generator

    _schedule_close(getattr(ctx, "image", None))
    ctx.image = create_image_generator(config.image)


def rebuild_tts(ctx) -> None:
    """根据当前配置创建（或重建）TTS 实例并挂载到 ctx"""
    from backend.config import config
    from backend.tts import create_tts

    _schedule_close(getattr(ctx, "tts", None))
    ctx.tts = create_tts(config.tts)


def rebuild_memory(ctx) -> None:
    """根据当前配置重建记忆服务并挂载到 ctx

    记忆服务无 HTTP 客户端需关闭；表在启动 _init_memory 时已建（幂等），
    故 rebuild 仅重建对象，不重复 init()。
    """
    from backend.memory import create_memory_service
    from backend.prompts import read_prompt_file

    ctx.memory = create_memory_service(ctx, read_prompt_file)


def _update_image_tool_descriptions(
    prompts: ImagePromptData,
    first_cfg: SceneTriggerConfig | None,
) -> None:
    """动态更新画图工具的描述和场景枚举"""
    import re

    from backend.tools import GENERATE_IMAGE_TOOL, SCENE_TYPES

    params = GENERATE_IMAGE_TOOL["function"]["parameters"]["properties"]

    if first_cfg:
        base = first_cfg.base_prompt
        parts = re.split(r"\{scene_part\}\{custom_prompt\}", base)
        fixed_tags = "".join(parts).strip().strip(",").strip()
        fixed_tags = fixed_tags.replace(", ,", ",").replace(" ,", ",")
        params["custom_prompt"]["description"] = (
            f"English comma-separated tags for visual details. "
            f"The following are ALREADY included automatically and must NOT be repeated: "
            f"{fixed_tags}. "
            f"When scene_type is set: add ONLY details NOT already in the scene "
            f"(expression, pose, weather, lighting — but NOT clothing/background "
            f"that the scene already covers). "
            f"When scene_type is empty: describe the full scene including "
            f"clothing, background, pose, lighting, etc."
        )

    scene_prop = params["scene_type"]
    desc = "Optional predefined scene. When set, the following tags are ALREADY included:\n"
    # 动态更新 SCENE_TYPES 枚举从 YAML 加载的场景
    scene_types = []
    for key, cfg in prompts.triggers.items():
        if cfg.enabled and cfg.scene_part:
            scene_types.append(key)
            desc += f"- {key}: {cfg.scene_part}\n"
    desc += (
        "Your custom_prompt should add ONLY details NOT already in this list. "
        "Leave scene_type empty for completely custom scenes."
    )
    scene_prop["description"] = desc
    # 更新模块级 SCENE_TYPES 和工具定义中的 enum
    SCENE_TYPES.clear()
    SCENE_TYPES.extend(scene_types)
    scene_prop["enum"] = scene_types


def rebuild_image_trigger(ctx, *, update_tool: bool = True) -> tuple[str, ImagePromptData]:
    """根据当前配置创建（或重建）图片触发管理器并挂载到 ctx

    Returns:
        (base_prompt, prompts)：顶层画图模板 + 缓存的提示词配置（ImagePromptData），
        供调用方缓存到 ctx.image_base_prompt / ctx.image_prompts。
    """
    from backend.config import config
    from backend.image.trigger import ImageTriggerManager, load_image_prompts

    prompts = load_image_prompts(config.image.prompt_file)
    first_cfg: SceneTriggerConfig | None = next(iter(prompts.triggers.values()), None)
    base_prompt = first_cfg.base_prompt if first_cfg else ""

    if update_tool:
        _update_image_tool_descriptions(prompts, first_cfg)

    if config.image.auto_image.enabled:
        ctx.image_trigger = ImageTriggerManager(
            triggers_cfg=prompts.triggers,
            auto_image_cfg=config.image.auto_image,
            base_prompt=base_prompt,
        )
        logger.info(
            "图片触发管理器已重建: scenes=%d | max_per_session=%d | cooldown=%d",
            len(prompts.triggers),
            config.image.auto_image.max_per_session,
            config.image.auto_image.cooldown_messages,
        )
    else:
        ctx.image_trigger = None
        logger.info("自动发图已禁用")

    return base_prompt, prompts
