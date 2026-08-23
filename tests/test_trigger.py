"""图片触发管理器测试 — 限流 / 冷却 / 场景校验"""

from backend.config import AutoImageConfig, SceneTriggerConfig
from backend.image.trigger import ImageTriggerManager, PromptBuilder


def _make_manager(**overrides) -> ImageTriggerManager:
    cfg = AutoImageConfig(**overrides)
    scenes = {
        "school": SceneTriggerConfig(scene_part="school uniform"),
        "cafe": SceneTriggerConfig(scene_part="café apron"),
    }
    return ImageTriggerManager(triggers_cfg=scenes, auto_image_cfg=cfg)


class TestCooldown:
    def test_initial_can_trigger(self):
        m = _make_manager(enabled=True, max_per_session=5, cooldown_messages=3)
        assert m.can_trigger()

    def test_cooldown_blocks_after_trigger(self):
        m = _make_manager(enabled=True, max_per_session=5, cooldown_messages=3)
        assert m.trigger_from_tool_call("school")
        m.record_trigger()
        # 冷却期内不允许触发
        assert not m.can_trigger()
        # 记录 3 轮对话后恢复
        for _ in range(3):
            m.record_message()
        assert m.can_trigger()

    def test_session_cap(self):
        m = _make_manager(enabled=True, max_per_session=2, cooldown_messages=0)
        assert m.trigger_from_tool_call("school")
        m.record_trigger()
        m.record_message()
        assert m.trigger_from_tool_call("cafe")
        m.record_trigger()
        m.record_message()
        # 达到 session 上限
        assert not m.can_trigger()

    def test_disabled(self):
        m = _make_manager(enabled=False, max_per_session=5, cooldown_messages=0)
        assert not m.can_trigger()
        assert m.trigger_from_tool_call("school") is None

    def test_unknown_scene(self):
        m = _make_manager(enabled=True, max_per_session=5, cooldown_messages=0)
        assert m.trigger_from_tool_call("unknown") is None

    def test_custom_prompt_without_scene(self):
        m = _make_manager(enabled=True, max_per_session=5, cooldown_messages=0)
        # 无 scene 但有 custom_prompt → 允许
        assert m.trigger_from_tool_call("", "sakura tree") is not None
        # 无 scene 也无 custom_prompt → 拒绝
        assert m.trigger_from_tool_call("", "") is None


class TestPromptBuilder:
    def test_scene_template(self):
        cfg = SceneTriggerConfig(
            base_prompt="{scene_part}{custom_prompt}, quality",
            scene_part="school uniform",
        )
        prompt, negative = PromptBuilder.build(cfg, "smiling")
        assert "school uniform" in prompt
        assert "smiling" in prompt
        assert ", quality" in prompt

    def test_unknown_placeholder_left_as_is(self):
        """未识别的占位符保留原样，避免提示词被悄悄丢弃"""
        cfg = SceneTriggerConfig(
            base_prompt="{appearance} {scene_part}",
            scene_part="café",
        )
        prompt, _ = PromptBuilder.build(cfg)
        assert "{appearance}" in prompt
        assert "café" in prompt
