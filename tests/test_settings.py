"""settings 模块测试 — 脱敏、敏感字段恢复、运行时应用"""


class TestMaskSensitive:
    """测试 _mask_sensitive 递归脱敏"""

    def test_mask_api_key(self):
        from backend.settings import _mask_key

        # 前 4 字符 + **** + 后 4 字符
        assert _mask_key("sk-proj-abcdefgh") == "sk-p****efgh"
        assert _mask_key("short") == "****"

    def test_mask_sensitive_dict(self):
        from backend.settings import _mask_sensitive

        data = {
            "llm": {"api_key": "sk-12345678", "model_name": "gpt"},
            "tts": {"api_key": "", "voice": "alloy"},
        }
        masked = _mask_sensitive(data, "")
        assert "****" in masked["llm"]["api_key"]
        assert masked["llm"]["api_key"] == "sk-1****5678"
        # 空字符串不脱敏
        assert masked["tts"]["api_key"] == ""
        # 非敏感字段不受影响
        assert masked["llm"]["model_name"] == "gpt"


class TestRestoreUnmasked:
    """测试 _restore_unmasked 恢复未修改的敏感字段"""

    def test_restore_masked_key(self):
        from backend.settings import _restore_unmasked

        submitted = {"llm": {"api_key": "sk-p****fgh"}}
        current = {"llm": {"api_key": "sk-REAL-KEY-123"}}
        _restore_unmasked(submitted, current, "")
        assert submitted["llm"]["api_key"] == "sk-REAL-KEY-123"

    def test_keep_new_key(self):
        from backend.settings import _restore_unmasked

        submitted = {"llm": {"api_key": "sk-NEW-KEY-999"}}
        current = {"llm": {"api_key": "sk-REAL-KEY-123"}}
        _restore_unmasked(submitted, current, "")
        # 未脱敏的值说明用户修改了，保留新值
        assert submitted["llm"]["api_key"] == "sk-NEW-KEY-999"


class TestApplyRuntime:
    """测试 _apply_runtime 仅更新变更的配置节，且不破坏嵌套模型"""

    def test_nested_model_preserved(self, monkeypatch):
        """只改 llm.api_key 时，image.auto_image 仍是 Pydantic 模型而非 dict"""
        from backend.config import config, load_config_global

        load_config_global(None)
        # 确认 auto_image 是模型实例
        from pydantic import BaseModel

        assert isinstance(config.image.auto_image, BaseModel)

        from backend.settings import _apply_runtime

        # 只改 llm.api_key，image 节的数据保持不变
        config_data = {"llm": {"api_key": "new-key-1"}}
        _apply_runtime(config_data, ["llm.api_key"])

        # auto_image 仍是模型实例，且可正常访问字段
        assert isinstance(config.image.auto_image, BaseModel)
        assert config.image.auto_image.max_per_session >= 1

    def test_save_settings_keeps_secrets_out_of_json(self, monkeypatch, tmp_path):
        import json

        import backend.settings as settings

        stored = {}
        monkeypatch.setattr(settings, "_settings_path", lambda: str(tmp_path / "settings.json"))
        monkeypatch.setattr(settings, "get_secret", lambda name: stored.get(name))
        monkeypatch.setattr(settings, "set_secret", lambda name, value: stored.__setitem__(name, value))

        settings.save_settings({"llm": {"api_key": "sk-new-secret"}})

        with open(tmp_path / "settings.json", encoding="utf-8") as f:
            saved = json.load(f)
        assert saved["llm"]["api_key"] == ""
        assert stored["llm.api_key"] == "sk-new-secret"

    def test_save_settings_degrades_gracefully_when_keyring_unavailable(self, monkeypatch, tmp_path):
        """keyring 不可用时：设置仍保存、非敏感改动不丢、key 明文落盘并返回警告"""
        import json

        import backend.settings as settings
        from backend.secrets import SecretStoreError

        monkeypatch.setattr(settings, "_settings_path", lambda: str(tmp_path / "settings.json"))
        monkeypatch.setattr(settings, "get_secret", lambda name: None)
        monkeypatch.setattr(
            settings,
            "set_secret",
            lambda name, value: (_ for _ in ()).throw(SecretStoreError("no cred manager")),
        )

        result = settings.save_settings({"llm": {"model_name": "gpt-4o", "api_key": "sk-plaintext"}})

        assert result["saved"] is True
        # key 必须以明文保留，不能丢
        with open(tmp_path / "settings.json", encoding="utf-8") as f:
            saved = json.load(f)
        assert saved["llm"]["api_key"] == "sk-plaintext"
        assert saved["llm"]["model_name"] == "gpt-4o"
        # 必须返回警告，且提及受影响的敏感字段
        assert "warning" in result
        assert "llm.api_key" in result["warning"]
        assert "明文" in result["warning"]


class TestSecretLoadPrecedence:
    """_load_secrets 应仅在显式配置（config.yaml/env）为空时补 keyring 值"""

    def test_keyring_does_not_override_explicit_value(self, monkeypatch):
        """显式配置非空时，keyring 旧值不应覆盖（避免 token 锁死/API Key 被旧值顶掉）"""
        from backend.settings import _load_secrets

        data = {"llm": {"api_key": ""}, "server": {"auth_token": "explicit-token"}}

        def fake_get_secret(name):
            # keyring 中存的是旧值
            return {"server.auth_token": "stale-keyring-token"}.get(name)

        monkeypatch.setattr("backend.settings.get_secret", fake_get_secret)
        _load_secrets(data)

        # 显式配置的 auth_token 保持，不被 keyring 旧值覆盖
        assert data["server"]["auth_token"] == "explicit-token"
        # api_key 为空 → 才从 keyring 补齐
        assert data["llm"]["api_key"] == ""

    def test_keyring_fills_empty_value(self, monkeypatch):
        """配置为空时才从 keyring 补齐"""
        from backend.settings import _load_secrets

        data = {"llm": {"api_key": ""}, "server": {"auth_token": ""}}

        def fake_get_secret(name):
            return {"llm.api_key": "sk-from-keyring"}.get(name)

        monkeypatch.setattr("backend.settings.get_secret", fake_get_secret)
        _load_secrets(data)

        assert data["llm"]["api_key"] == "sk-from-keyring"
        assert data["server"]["auth_token"] == ""
