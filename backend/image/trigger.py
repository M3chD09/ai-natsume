"""AI 绘图触发管理器 — 基于 Function Calling

通过 LLM 的 function calling 触发图片生成，构建绘图提示词并管理触发频率。
"""

import re
import threading
from dataclasses import dataclass
from pathlib import Path

import yaml

from backend.config import AutoImageConfig, SceneTriggerConfig


@dataclass
class ImagePromptData:
    """从 prompts 文件加载的场景触发配置数据"""

    triggers: dict[str, SceneTriggerConfig]


def load_image_prompts(path: str) -> ImagePromptData:
    """从 YAML 文件加载场景触发配置

    Args:
        path: YAML 文件路径

    Returns:
        ImagePromptData 实例，文件不存在或解析失败时使用默认值
    """
    yaml_path = Path(path)
    if not yaml_path.exists():
        return ImagePromptData(triggers={})

    with open(yaml_path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    # 读取顶层默认模板
    default_base = data.get("base_prompt", "")
    default_neg = data.get("negative_prompt", "")

    # 场景触发配置：注入顶层默认值
    triggers_data = data.get("triggers", {})
    triggers = {}
    if isinstance(triggers_data, dict):
        for key, val in triggers_data.items():
            if isinstance(val, dict):
                if "base_prompt" not in val and default_base:
                    val["base_prompt"] = default_base
                if "negative_prompt" not in val and default_neg:
                    val["negative_prompt"] = default_neg
                triggers[key] = SceneTriggerConfig(**val)

    return ImagePromptData(triggers=triggers)


@dataclass
class TriggerResult:
    """图片生成触发结果"""

    scene_type: str  # 场景 key（来自 prompts YAML），空字符串表示纯自定义
    custom_prompt: str = ""  # LLM 可选传入的自定义描述


class PromptBuilder:
    """构建最终绘图提示词（统一模板 + 场景 scene_part + 可选 custom_prompt）"""

    TEMPLATE_PLACEHOLDER_PATTERN = re.compile(r"\{(\w+)\}")

    @classmethod
    def build(cls, scene_config: SceneTriggerConfig, custom_prompt: str = "") -> tuple[str, str]:
        """返回 (prompt, negative_prompt)"""
        template = scene_config.base_prompt or "{scene_part}"
        prompt = cls._resolve_template(template, scene_config, custom_prompt)
        negative = scene_config.negative_prompt or ""
        return prompt, negative

    @classmethod
    def build_from_text(cls, text: str, base_prompt: str | None = None) -> str:
        """从用户输入构建提示词，使用 NovelAI 风格包裹

        当提供 base_prompt 模板时，用模板替换 {scene_part} 和 {custom_prompt}。
        否则使用内置默认模板。

        供 /api/image/generate 端点使用，参见 main.py 中的 generate_image()
        """
        if base_prompt:
            # 复用 _resolve_template：构造临时 SceneTriggerConfig
            temp_cfg = SceneTriggerConfig(
                base_prompt=base_prompt,
                scene_part="",
            )
            return cls._resolve_template(base_prompt, temp_cfg, text)
        # 兜底：硬编码模板
        return (
            "masterpiece, best quality, (shiki natsume:1.2), 1girl, solo, "
            "long black hair, (yellow eyes:1.1), (cold expression:0.5), "
            f"{text}, "
            "detailed face, detailed eyes, cinematic lighting, "
            "beautiful detailed background, (atmosphere:0.8)"
        )

    @classmethod
    def _resolve_template(cls, template: str, scene_config: SceneTriggerConfig, custom_prompt: str = "") -> str:
        replacements = {
            "scene_part": scene_config.scene_part or "",
            "custom_prompt": f", {custom_prompt}" if custom_prompt else "",
        }
        return cls.TEMPLATE_PLACEHOLDER_PATTERN.sub(lambda m: replacements.get(m.group(1), m.group(0)), template)


class ImageTriggerManager:
    """AI 绘图触发管理器

    职责：
    1. 从 Function Calling 参数构建触发结果
    2. 构建最终绘图提示词
    3. 管理触发频率（session 上限 + 冷却轮数）

    注意：当前为单用户设计，session 级状态（_session_count）在服务实例中保持。
    如需支持多用户并发，需改为 per-session 或 per-user 状态管理。
    """

    def __init__(
        self,
        triggers_cfg: dict[str, SceneTriggerConfig],
        auto_image_cfg: AutoImageConfig,
        base_prompt: str = "",
    ):
        self._scene_configs: dict[str, SceneTriggerConfig] = triggers_cfg or {}
        self._base_prompt = base_prompt
        self._auto_image_enabled = auto_image_cfg.enabled
        self._max_per_session = auto_image_cfg.max_per_session
        self._cooldown = auto_image_cfg.cooldown_messages

        # session 级状态；锁同时保护并发请求的触发预留
        self._state_lock = threading.Lock()
        self._session_count = 0
        self._pending_count = 0
        self._messages_since_last = self._cooldown  # 初始即可触发

    # ---- 配置读写 ----

    @property
    def auto_image_enabled(self) -> bool:
        return self._auto_image_enabled

    def set_auto_image_enabled(self, enabled: bool) -> None:
        self._auto_image_enabled = enabled

    # ---- 限流 ----

    def can_trigger(self) -> bool:
        """检查当前是否可以触发图片生成"""
        with self._state_lock:
            return self._can_trigger_unlocked()

    def _can_trigger_unlocked(self) -> bool:
        if not self._auto_image_enabled:
            return False
        if self._pending_count > 0:
            return False
        if self._session_count >= self._max_per_session:
            return False
        if self._messages_since_last < self._cooldown:
            return False
        return True

    def record_trigger(self) -> None:
        """每次成功触发后调用，并结算一次预留。"""
        with self._state_lock:
            self._pending_count = max(0, self._pending_count - 1)
            self._session_count += 1
            self._messages_since_last = 0

    def record_trigger_failed(self) -> None:
        """图片生成或保存失败时释放预留，不消耗触发次数。"""
        with self._state_lock:
            self._pending_count = max(0, self._pending_count - 1)

    def record_message(self) -> None:
        """每轮对话（无论是否触发）后调用，更新冷却计数。"""
        with self._state_lock:
            self._messages_since_last += 1

    # ---- 从工具调用参数构建 TriggerResult ----

    def trigger_from_tool_call(self, scene_type: str, custom_prompt: str = "") -> TriggerResult | None:
        """从 function calling 参数构建 TriggerResult"""
        # 有 scene_type 时检查是否有效
        if scene_type:
            if scene_type not in self._scene_configs:
                return None
        # 无 scene_type 时必须要有 custom_prompt
        elif not custom_prompt:
            return None

        with self._state_lock:
            if not self._can_trigger_unlocked():
                return None
            self._pending_count += 1
        return TriggerResult(
            scene_type=scene_type,
            custom_prompt=custom_prompt,
        )

    # ---- 构建提示词 ----

    async def build_prompt(self, trigger: TriggerResult) -> tuple[str, str]:
        """构建最终绘图提示词"""
        if not trigger.scene_type:
            # 无场景 → 纯自定义
            prompt = PromptBuilder.build_from_text(trigger.custom_prompt, self._base_prompt)
            return prompt, ""
        scene_cfg = self._scene_configs.get(trigger.scene_type)
        if scene_cfg is None:
            # 兜底：无场景配置时使用默认值
            scene_cfg = SceneTriggerConfig()
        return PromptBuilder.build(scene_cfg, trigger.custom_prompt)
