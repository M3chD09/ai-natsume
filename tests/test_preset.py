"""preset 模块测试 — 远程配置拉取、缓存降级、fill-empty 语义、来源判断、恢复内置"""

import json
import uuid
from copy import deepcopy

import httpx
import pytest


@pytest.fixture
def preset_env(monkeypatch, tmp_path):
    """Redirect data dir to a temp dir, reset the in-memory preset and restore config."""
    from backend import preset as preset_mod
    from backend.config import config

    baseline = deepcopy(config)
    monkeypatch.setattr(preset_mod, "_data_dir", lambda: str(tmp_path))
    preset_mod._cached_preset = None
    yield tmp_path
    preset_mod._cached_preset = None
    config.__dict__.update(deepcopy(baseline).__dict__)


SAMPLE_PRESET = {
    "version": 1,
    "llm": {
        "type": "openai",
        "base_url": "https://relay.example.com/v1",
        "api_key": "sk-shared-llm",
        "model_name": "deepseek-chat",
    },
    "image": {
        "type": "openai",
        "base_url": "https://relay.example.com/v1",
        "api_key": "sk-shared-img",
        "model_name": "dall-e-3",
    },
    "tts": {
        "type": "openai",
        "base_url": "https://relay.example.com/v1",
        "api_key": "sk-shared-tts",
        "model_name": "tts-1",
        "voice": "nova",
        "voice_map": {"giggling": "shimmer"},
    },
}


class TestInstallId:
    def test_generates_and_persists(self, preset_env):
        from backend.preset import get_install_id

        first = get_install_id()
        assert uuid.UUID(first)  # valid UUID
        assert get_install_id() == first  # stable across calls


class TestFetchPreset:
    async def test_no_url_loads_cache_into_session(self, preset_env):
        from backend import preset as preset_mod

        cache_file = preset_env / "preset_cache.json"
        cache_file.write_text(json.dumps(SAMPLE_PRESET), encoding="utf-8")

        assert await preset_mod.fetch_preset() == SAMPLE_PRESET
        assert preset_mod.get_cached_preset() == SAMPLE_PRESET

    async def test_fetch_success_caches(self, preset_env, monkeypatch):
        from backend import preset as preset_mod
        from backend.config import config

        monkeypatch.setattr(config.preset, "url", "https://preset.example.com/config.json")

        async def fake_get(url, headers=None, **kwargs):
            class Resp:
                def raise_for_status(self):
                    pass

                def json(self):
                    return SAMPLE_PRESET

            return Resp()

        monkeypatch.setattr(httpx.AsyncClient, "get", lambda self, url, **kw: fake_get(url, **kw))

        data = await preset_mod.fetch_preset()
        assert data is not None
        assert data["llm"]["api_key"] == "sk-shared-llm"
        # Cache file written
        cache_file = preset_env / "preset_cache.json"
        assert cache_file.exists()
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        assert cached["tts"]["api_key"] == "sk-shared-tts"

    async def test_fetch_failure_falls_back_to_cache(self, preset_env, monkeypatch):
        from backend import preset as preset_mod
        from backend.config import config

        monkeypatch.setattr(config.preset, "url", "https://preset.example.com/config.json")
        # Pre-seed the cache
        cache_file = preset_env / "preset_cache.json"
        cache_file.write_text(json.dumps(SAMPLE_PRESET), encoding="utf-8")

        async def fake_get(self, url, **kw):
            raise httpx.ConnectError("network down")

        monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

        data = await preset_mod.fetch_preset()
        assert data is not None
        assert data["image"]["api_key"] == "sk-shared-img"

    async def test_invalid_response_uses_cached_preset(self, preset_env, monkeypatch):
        from backend import preset as preset_mod
        from backend.config import config

        monkeypatch.setattr(config.preset, "url", "https://preset.example.com/config.json")
        cache_file = preset_env / "preset_cache.json"
        cache_file.write_text(json.dumps(SAMPLE_PRESET), encoding="utf-8")

        async def fake_get(self, url, **kw):
            class Resp:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {"unexpected": "shape"}

            return Resp()

        monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

        assert await preset_mod.fetch_preset() == SAMPLE_PRESET
        assert preset_mod.get_cached_preset() == SAMPLE_PRESET


class TestApplyPreset:
    def test_fills_empty_fields_only(self, preset_env, monkeypatch):
        from backend import preset as preset_mod
        from backend.config import config

        preset_mod._cached_preset = SAMPLE_PRESET
        # User already set their own LLM key (simulates settings.json layer)
        config.llm.api_key = "sk-user-own-key"
        config.llm.base_url = "https://user-own.com/v1"
        config.image.api_key = ""
        config.tts.api_key = ""
        config.tts.voice = "alloy"  # Pydantic default — should be overridden by preset
        config.tts.voice_map = {}

        preset_mod.apply_preset_to_config()

        # User values untouched
        assert config.llm.api_key == "sk-user-own-key"
        assert config.llm.base_url == "https://user-own.com/v1"
        # Empty fields filled from preset
        assert config.image.api_key == "sk-shared-img"
        assert config.tts.api_key == "sk-shared-tts"
        # TTS voice + emotion map applied (defaults overridden by preset)
        assert config.tts.voice == "nova"
        assert config.tts.voice_map == {"giggling": "shimmer"}

    def test_overrides_pydantic_defaults(self, preset_env, monkeypatch):
        """Preset base_url/model_name must override non-empty Pydantic defaults
        when the section has no user api_key — this is how the relay reaches
        the packaged app, whose config.yaml leaves official defaults in place."""
        from backend import preset as preset_mod
        from backend.config import config

        preset_mod._cached_preset = SAMPLE_PRESET
        config.llm.api_key = ""
        config.llm.base_url = "https://api.openai.com/v1"  # template default
        config.llm.model_name = "gpt-4o-mini"  # template default
        config.tts.model_name = "tts-1"  # template default

        preset_mod.apply_preset_to_config()

        assert config.llm.base_url == "https://relay.example.com/v1"
        assert config.llm.model_name == "deepseek-chat"  # default overridden by preset
        assert config.tts.model_name == "tts-1"

    def test_user_fields_preserved_without_key(self, preset_env, monkeypatch):
        """User-set (non-default) fields survive even when api_key is empty —
        e.g. local LLM server with no key but a custom base_url."""
        from backend import preset as preset_mod
        from backend.config import config

        preset_mod._cached_preset = SAMPLE_PRESET
        config.llm.api_key = ""
        config.llm.base_url = "http://localhost:1234/v1"  # user custom, not default

        preset_mod.apply_preset_to_config()

        assert config.llm.base_url == "http://localhost:1234/v1"

    def test_no_preset_noop(self, preset_env):
        from backend import preset as preset_mod
        from backend.config import config

        config.llm.api_key = ""
        preset_mod.apply_preset_to_config()
        assert config.llm.api_key == ""


class TestGetSource:
    def test_builtin_matches_preset_key(self, preset_env):
        from backend import preset as preset_mod
        from backend.config import config

        preset_mod._cached_preset = SAMPLE_PRESET
        config.llm.api_key = "sk-shared-llm"
        assert preset_mod.get_source("llm") == "builtin"

    def test_user_key_differs_from_preset(self, preset_env):
        from backend import preset as preset_mod
        from backend.config import config

        preset_mod._cached_preset = SAMPLE_PRESET
        config.llm.api_key = "sk-user-own-key"
        assert preset_mod.get_source("llm") == "user"

    def test_none_when_empty(self, preset_env):
        from backend import preset as preset_mod
        from backend.config import config

        preset_mod._cached_preset = SAMPLE_PRESET
        config.llm.api_key = ""
        assert preset_mod.get_source("llm") == "none"

    def test_no_preset_any_key_is_user(self, preset_env):
        from backend import preset as preset_mod
        from backend.config import config

        preset_mod._cached_preset = None
        config.llm.api_key = "sk-user-own-key"
        assert preset_mod.get_source("llm") == "user"


class TestRestoreBuiltin:
    def test_restores_preset_values(self, preset_env, monkeypatch):
        from backend import preset as preset_mod
        from backend import settings as settings_mod
        from backend.config import config

        preset_mod._cached_preset = SAMPLE_PRESET
        # User overrode LLM
        config.llm.api_key = "sk-user-own-key"
        config.llm.base_url = "https://user-own.com/v1"
        config.llm.model_name = "user-model"
        config.llm.temperature = 0.9
        # Simulate settings.json with user overrides
        settings_path = preset_env / "settings.json"
        settings_override = {"llm": {"api_key": "", "base_url": "https://user-own.com/v1", "temperature": 0.9}}
        settings_path.write_text(json.dumps(settings_override), encoding="utf-8")
        monkeypatch.setattr(settings_mod, "_settings_path", lambda: str(settings_path))

        assert preset_mod.restore_builtin_section("llm") is True
        # Config object now has preset values
        assert config.llm.api_key == "sk-shared-llm"
        assert config.llm.base_url == "https://relay.example.com/v1"
        assert config.llm.model_name == "deepseek-chat"
        # Tuning params preserved
        assert config.llm.temperature == 0.9
        # settings.json identity fields cleared
        saved = json.loads(settings_path.read_text(encoding="utf-8"))
        assert "api_key" not in saved["llm"]
        assert "base_url" not in saved["llm"]
        assert saved["llm"]["temperature"] == 0.9
        # Source is now builtin
        assert preset_mod.get_source("llm") == "builtin"

    def test_invalid_section_returns_false(self, preset_env):
        from backend import preset as preset_mod

        assert preset_mod.restore_builtin_section("server") is False

    def test_restore_without_preset_preserves_custom_values(self, preset_env, monkeypatch):
        """A custom service must not be wiped when the restore button is clicked."""
        from backend import preset as preset_mod
        from backend.config import config

        preset_mod._cached_preset = None
        monkeypatch.setattr(config.llm, "api_key", "sk-user-own-key")
        monkeypatch.setattr(config.llm, "base_url", "https://user-own.com/v1")
        monkeypatch.setattr(config.llm, "model_name", "user-model")

        assert preset_mod.restore_builtin_section("llm") is False
        assert config.llm.api_key == "sk-user-own-key"
        assert config.llm.base_url == "https://user-own.com/v1"


class TestPresetSettingsPersistence:
    """Ordinary settings writes must not freeze shared preset identity fields."""

    @pytest.fixture
    def secret_store(self, monkeypatch):
        from backend import settings as settings_mod

        store: dict[str, str] = {}
        monkeypatch.setattr(settings_mod, "get_secret", lambda path: store.get(path, ""))

        def set_secret(path: str, value: str) -> None:
            if value:
                store[path] = value
            else:
                store.pop(path, None)

        monkeypatch.setattr(settings_mod, "set_secret", set_secret)
        return store

    def test_save_preserves_ephemeral_builtin_key(self, preset_env, monkeypatch, tmp_path):
        from backend import preset as preset_mod
        from backend import settings as settings_mod
        from backend.config import LLMConfig, config
        from backend.settings import get_settings, save_settings

        monkeypatch.setattr(config, "llm", LLMConfig())
        monkeypatch.setattr(settings_mod, "_settings_path", lambda: str(tmp_path / "settings.json"))
        preset_mod._cached_preset = {
            "llm": {
                "type": "openai",
                "base_url": "https://relay.example.com/v1",
                "api_key": "sk-shared-v1",
                "model_name": "relay-model-v1",
            }
        }
        preset_mod.apply_preset_to_config()

        submitted = get_settings()["config"]
        submitted["llm"]["temperature"] = 0.9
        result = save_settings(submitted)

        assert result["applied"] == ["llm.temperature"]
        saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
        assert "api_key" not in saved["llm"]

    def test_stale_form_cannot_undo_restore(self, preset_env, monkeypatch, tmp_path):
        from backend import preset as preset_mod
        from backend import settings as settings_mod
        from backend.config import LLMConfig, config
        from backend.settings import get_settings, save_settings

        monkeypatch.setattr(config, "llm", LLMConfig())
        monkeypatch.setattr(settings_mod, "_settings_path", lambda: str(tmp_path / "settings.json"))
        config.llm.api_key = "sk-user-custom"
        config.llm.base_url = "https://custom.example.com/v1"
        config.llm.model_name = "custom-model"
        stale_form = get_settings()["config"]

        preset_mod._cached_preset = {"llm": SAMPLE_PRESET["llm"]}
        assert preset_mod.restore_builtin_section("llm") is True

        fresh_section = get_settings()["config"]["llm"]
        for field in ("type", "base_url", "api_key", "model_name"):
            stale_form["llm"][field] = fresh_section[field]
        stale_form["llm"]["temperature"] = 0.9
        result = save_settings(stale_form)

        assert result["applied"] == ["llm.temperature"]
        assert config.llm.base_url == "https://relay.example.com/v1"

    def test_own_key_keeps_relay_endpoint(self, preset_env, monkeypatch, tmp_path, secret_store):
        """换掉内置 Key 但沿用中转地址时，地址与模型必须一起落盘。

        否则重启后 Key 还在（keyring），地址/模型却回退到出厂默认，聊天直接不可用。
        """
        from backend import preset as preset_mod
        from backend import settings as settings_mod
        from backend.config import LLMConfig, config
        from backend.settings import get_settings, load_settings, save_settings

        relay = {
            "type": "openai",
            "base_url": "https://relay.example.com/v1",
            "api_key": "sk-shared-v1",
            "model_name": "relay-model-v1",
        }
        monkeypatch.setattr(config, "llm", LLMConfig())
        monkeypatch.setattr(settings_mod, "_settings_path", lambda: str(tmp_path / "settings.json"))
        preset_mod._cached_preset = {"llm": relay}
        preset_mod.apply_preset_to_config()

        submitted = get_settings()["config"]
        submitted["llm"]["api_key"] = "sk-user-own-key"
        save_settings(submitted)

        assert secret_store["llm.api_key"] == "sk-user-own-key"
        saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
        assert saved["llm"]["base_url"] == "https://relay.example.com/v1"
        assert saved["llm"]["model_name"] == "relay-model-v1"

        # 模拟重启：内置 Key 已轮换，用户配置必须原样恢复
        monkeypatch.setattr(config, "llm", LLMConfig())
        preset_mod._cached_preset = {"llm": {**relay, "api_key": "sk-shared-v2"}}
        load_settings()
        preset_mod.apply_preset_to_config()

        assert config.llm.base_url == "https://relay.example.com/v1"
        assert config.llm.model_name == "relay-model-v1"
        assert config.llm.api_key == "sk-user-own-key"
        assert preset_mod.get_source("llm") == "user"

    def test_ordinary_save_keeps_rotation_working(self, preset_env, monkeypatch, tmp_path, secret_store):
        """普通保存不能把内置 Key 固化下来，否则下次启动换 Key 会被旧值挡住。"""
        from backend import preset as preset_mod
        from backend import settings as settings_mod
        from backend.config import LLMConfig, config
        from backend.settings import get_settings, load_settings, save_settings

        monkeypatch.setattr(config, "llm", LLMConfig())
        monkeypatch.setattr(settings_mod, "_settings_path", lambda: str(tmp_path / "settings.json"))
        preset_mod._cached_preset = {"llm": SAMPLE_PRESET["llm"] | {"api_key": "sk-shared-v1"}}
        preset_mod.apply_preset_to_config()

        submitted = get_settings()["config"]
        submitted["llm"]["temperature"] = 0.9
        result = save_settings(submitted)

        assert result["applied"] == ["llm.temperature"]
        assert secret_store == {}  # 内置 Key 不落 keyring

        # 服务端轮换 Key 后重启：新值必须生效
        monkeypatch.setattr(config, "llm", LLMConfig())
        preset_mod._cached_preset = {"llm": SAMPLE_PRESET["llm"] | {"api_key": "sk-shared-v2"}}
        load_settings()
        preset_mod.apply_preset_to_config()

        assert config.llm.api_key == "sk-shared-v2"
        assert preset_mod.get_source("llm") == "builtin"


class TestRestorePresetRoute:
    """POST /api/settings/{section}/restore_preset 的返回必须与实际改动一致。"""

    @pytest.fixture
    def secret_store(self, monkeypatch, tmp_path):
        from backend import settings as settings_mod

        store = {"tts.api_key": "sk-user-tts"}
        monkeypatch.setattr(settings_mod, "_settings_path", lambda: str(tmp_path / "settings.json"))
        monkeypatch.setattr(settings_mod, "get_secret", lambda path: store.get(path, ""))

        def set_secret(path: str, value: str) -> None:
            if value:
                store[path] = value
            else:
                store.pop(path, None)

        monkeypatch.setattr(settings_mod, "set_secret", set_secret)
        return store

    async def test_rebuild_failure_reports_the_reset_it_performed(self, preset_env, secret_store, monkeypatch):
        """内置配置里的 TTS 类型本版本不支持时：用户配置已被清除，就不能只报「失败」。"""
        from backend import preset as preset_mod
        from backend.app_context import AppContext
        from backend.config import config
        from backend.routers.settings import restore_preset

        monkeypatch.setattr("backend.app_context._context", AppContext())
        monkeypatch.setattr(config.tts, "type", "openai")
        monkeypatch.setattr(config.tts, "api_key", "sk-user-tts")
        preset_mod._cached_preset = {
            "tts": {
                "type": "edge-tts",
                "base_url": "https://relay.example.com/v1",
                "api_key": "sk-shared-tts",
                "model_name": "tts-1",
            }
        }

        result = await restore_preset("tts")

        assert result["restored"] is True
        assert "重启" in result["warning"]
        assert "tts.api_key" not in secret_store  # restored=true 与「Key 已清掉」一致
        assert preset_mod.get_source("tts") == "builtin"

    async def test_restore_rebuilds_the_service(self, preset_env, secret_store, monkeypatch):
        from backend import preset as preset_mod
        from backend.app_context import AppContext
        from backend.config import config
        from backend.routers.settings import restore_preset

        ctx = AppContext()
        monkeypatch.setattr("backend.app_context._context", ctx)
        monkeypatch.setattr(config.tts, "api_key", "sk-user-tts")
        preset_mod._cached_preset = {"tts": SAMPLE_PRESET["tts"]}

        result = await restore_preset("tts")

        assert result == {"restored": True, "source": "builtin"}
        assert config.tts.api_key == "sk-shared-tts"
        assert ctx.tts is not None  # 服务按内置配置重建，立即可用
