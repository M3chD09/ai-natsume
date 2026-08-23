"""Config 模块测试"""

import os
import sys
import tempfile

import pytest
import yaml

# 确保 backend 可导入
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class TestConfig:
    """测试配置加载和 Pydantic 验证"""

    @pytest.fixture
    def sample_yaml(self):
        """生成一个最小可用配置"""
        cfg = {
            "llm": {
                "type": "openai",
                "api_key": "test-key-123",
                "base_url": "https://test.api.com/v1",
                "model_name": "test-model",
                "max_tokens": 1024,
                "temperature": 0.5,
            },
            "tts": {
                "type": "openai",
                "api_key": "sk-tts-test",
                "base_url": "https://test-tts.com/v1",
                "model_name": "tts-test",
                "voice": "echo",
                "speed": 1.5,
                "response_format": "wav",
            },
            "server": {
                "host": "0.0.0.0",
                "port": 9999,
                "static_dir": "./test_frontend",
            },
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            yaml.dump(cfg, f, allow_unicode=True)
            f.flush()
            yield f.name
        os.unlink(f.name)

    def test_load_config(self, sample_yaml):
        """测试基本配置加载（用局部 load_config 避免污染全局单例）"""
        from backend.config import load_config

        app_cfg = load_config(sample_yaml)
        assert app_cfg.llm.api_key == "test-key-123"
        assert app_cfg.llm.model_name == "test-model"
        assert app_cfg.llm.max_tokens == 1024
        assert app_cfg.llm.temperature == 0.5
        assert app_cfg.server.host == "0.0.0.0"
        assert app_cfg.server.port == 9999

    def test_default_values(self):
        """测试配置缺失时使用默认值"""
        from backend.config import load_config

        # 空配置应该用全默认值
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            yaml.dump({}, f)
            f.flush()
            path = f.name

        try:
            app_cfg = load_config(path)
            assert app_cfg.llm.api_key == ""
            assert app_cfg.llm.base_url == "https://api.openai.com/v1"
            assert app_cfg.server.port == 8766
            assert app_cfg.image.model_name == "dall-e-3"
            assert app_cfg.tts.type == "openai"
            assert app_cfg.tts.api_key == ""
            assert app_cfg.tts.base_url == "https://api.openai.com/v1"
            assert app_cfg.tts.voice_map == {}
        finally:
            os.unlink(path)

    def test_env_override(self, sample_yaml):
        """测试环境变量覆盖 YAML 配置"""
        from backend.config import load_config

        os.environ["NATSUME_LLM_API_KEY"] = "env-key-456"
        try:
            app_cfg = load_config(sample_yaml)
            assert app_cfg.llm.api_key == "env-key-456"
        finally:
            del os.environ["NATSUME_LLM_API_KEY"]

    def test_string_env_values_remain_strings(self, monkeypatch):
        """字符串字段不能因值恰好为 true/false 而被转换成布尔值"""
        from backend.config import load_config

        monkeypatch.setenv("NATSUME_LLM_MODEL_NAME", "false")
        monkeypatch.setenv("NATSUME_LLM_BASE_URL", "true")
        app_cfg = load_config(None)
        assert app_cfg.llm.model_name == "false"
        assert app_cfg.llm.base_url == "true"

    def test_empty_env_values_do_not_override(self, monkeypatch):
        """空字符串环境变量不应覆盖默认值，也不应触发校验失败"""
        from backend.config import load_config

        monkeypatch.setenv("NATSUME_SERVER_PORT", "")
        monkeypatch.setenv("NATSUME_LLM_MAX_TOKENS", "")
        app_cfg = load_config(None)
        assert app_cfg.server.port == 8766
        assert app_cfg.llm.max_tokens == 2048

    def test_none_env_value_is_not_special(self, monkeypatch):
        """非空非空串的环境变量原样参与校验；"none" 不再被当作清空标记"""
        from pydantic import ValidationError

        from backend.config import load_config

        monkeypatch.setenv("NATSUME_SERVER_PORT", "none")
        with pytest.raises(ValidationError):
            load_config(None)

    def test_missing_file(self):
        """测试配置文件不存在时使用默认值 + 环境变量（不再抛出异常）"""
        from backend.config import load_config

        # 缺失文件应返回默认配置，而非抛出异常
        app_cfg = load_config("/nonexistent/path/config.yaml")
        assert app_cfg.llm.api_key == ""
        assert app_cfg.server.port == 8766
        assert app_cfg.tts.type == "openai"

    def test_env_override_all_fields(self):
        """测试所有字段通过环境变量覆盖"""
        from backend.config import load_config

        env_vars = {
            # LLM
            "NATSUME_LLM_TYPE": "google",
            "NATSUME_LLM_API_KEY": "sk-llm-test",
            "NATSUME_LLM_BASE_URL": "https://test-llm.com/v1",
            "NATSUME_LLM_MODEL_NAME": "gemini-test",
            "NATSUME_LLM_MAX_TOKENS": "4096",
            "NATSUME_LLM_TEMPERATURE": "0.9",
            # Image
            "NATSUME_IMAGE_API_KEY": "sk-img-test",
            "NATSUME_IMAGE_BASE_URL": "https://test-img.com/v1",
            "NATSUME_IMAGE_MODEL_NAME": "test-model",
            "NATSUME_IMAGE_SIZE": "512x512",
            "NATSUME_IMAGE_RATIO": "1:1",
            "NATSUME_IMAGE_RESPONSE_FORMAT": "url",
            "NATSUME_IMAGE_N": "2",
            # AutoImage
            "NATSUME_IMAGE_AUTO_IMAGE_ENABLED": "false",
            "NATSUME_IMAGE_AUTO_IMAGE_MAX_PER_SESSION": "3",
            "NATSUME_IMAGE_AUTO_IMAGE_COOLDOWN": "5",
            # TTS
            "NATSUME_TTS_TYPE": "openai",
            "NATSUME_TTS_API_KEY": "sk-tts-test",
            "NATSUME_TTS_BASE_URL": "https://test-tts.com/v1",
            "NATSUME_TTS_MODEL_NAME": "tts-test",
            "NATSUME_TTS_VOICE": "echo",
            "NATSUME_TTS_SPEED": "1.5",
            "NATSUME_TTS_RESPONSE_FORMAT": "wav",
            # Server
            "NATSUME_SERVER_HOST": "0.0.0.0",
            "NATSUME_SERVER_PORT": "8080",
            "NATSUME_SERVER_STATIC_DIR": "./test-static",
            # Data
            "NATSUME_DATA_DIR": "./custom-data",
            # Logging
            "NATSUME_LOG_LEVEL": "DEBUG",
            "NATSUME_LOG_FILE": "false",
            "NATSUME_LOG_LLM_REQUEST": "false",
            "NATSUME_LOG_LLM_RESPONSE": "false",
        }

        # 设置环境变量
        for k, v in env_vars.items():
            os.environ[k] = v
        try:
            # 不加载 YAML，仅使用环境变量
            app_cfg = load_config(None)

            # LLM
            assert app_cfg.llm.type == "google"
            assert app_cfg.llm.api_key == "sk-llm-test"
            assert app_cfg.llm.base_url == "https://test-llm.com/v1"
            assert app_cfg.llm.model_name == "gemini-test"
            assert app_cfg.llm.max_tokens == 4096
            assert app_cfg.llm.temperature == 0.9

            # Image
            assert app_cfg.image.type == "openai"
            assert app_cfg.image.api_key == "sk-img-test"
            assert app_cfg.image.base_url == "https://test-img.com/v1"
            assert app_cfg.image.model_name == "test-model"
            assert app_cfg.image.size == "512x512"
            assert app_cfg.image.ratio == "1:1"
            assert app_cfg.image.response_format == "url"
            assert app_cfg.image.n == 2

            # Image nested: AutoImage
            assert app_cfg.image.auto_image.enabled is False
            assert app_cfg.image.auto_image.max_per_session == 3
            assert app_cfg.image.auto_image.cooldown_messages == 5

            # TTS
            assert app_cfg.tts.type == "openai"
            assert app_cfg.tts.api_key == "sk-tts-test"
            assert app_cfg.tts.base_url == "https://test-tts.com/v1"
            assert app_cfg.tts.model_name == "tts-test"
            assert app_cfg.tts.voice == "echo"
            assert app_cfg.tts.speed == 1.5
            assert app_cfg.tts.response_format == "wav"

            # Server
            assert app_cfg.server.host == "0.0.0.0"
            assert app_cfg.server.port == 8080
            assert app_cfg.server.static_dir == "./test-static"

            # Data
            assert app_cfg.data_dir == "./custom-data"

            # Logging
            assert app_cfg.logging.level == "DEBUG"
            assert app_cfg.logging.log_file is False
            assert app_cfg.logging.llm_request is False
            assert app_cfg.logging.llm_response is False
        finally:
            for k in env_vars:
                del os.environ[k]

    def test_env_extra_body_json(self):
        """测试环境变量支持 JSON 格式的复杂类型"""
        from backend.config import load_config

        os.environ["NATSUME_IMAGE_EXTRA_BODY"] = '{"provider": "test", "options": {"quality": "high"}}'
        try:
            app_cfg = load_config(None)
            assert app_cfg.image.extra_body is not None
            assert app_cfg.image.extra_body["provider"] == "test"
            assert app_cfg.image.extra_body["options"]["quality"] == "high"
        finally:
            del os.environ["NATSUME_IMAGE_EXTRA_BODY"]

    def test_tts_voice_map(self):
        """测试 voice_map 从 YAML 加载"""
        from backend.config import load_config

        cfg = {
            "tts": {
                "voice_map": {
                    "giggling": "fable",
                    "heart-eyes": "alloy",
                    "darkened": "echo",
                },
            },
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            yaml.dump(cfg, f, allow_unicode=True)
            f.flush()
            path = f.name

        try:
            app_cfg = load_config(path)
            assert app_cfg.tts.voice_map == {
                "giggling": "fable",
                "heart-eyes": "alloy",
                "darkened": "echo",
            }
        finally:
            os.unlink(path)


class TestGetDataDir:
    """测试 get_data_dir() 的统一数据目录解析"""

    def _project_root(self) -> str:
        """项目根 = tests/ 的上两级（tests/test_config.py → 项目根）"""
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_dev_default(self, monkeypatch):
        """开发模式无配置 → <项目根>/data"""
        from backend.config import config, get_data_dir

        monkeypatch.delenv("NATSUME_DATA_DIR", raising=False)
        monkeypatch.setattr(config, "data_dir", "")
        monkeypatch.setattr(sys, "frozen", False, raising=False)
        assert get_data_dir() == os.path.join(self._project_root(), "data")

    def test_dev_absolute(self, monkeypatch, tmp_path):
        """开发模式 data_dir 为绝对路径 → 直接用"""
        from backend.config import config, get_data_dir

        monkeypatch.delenv("NATSUME_DATA_DIR", raising=False)
        monkeypatch.setattr(config, "data_dir", str(tmp_path))
        monkeypatch.setattr(sys, "frozen", False, raising=False)
        assert get_data_dir() == str(tmp_path)

    def test_dev_relative(self, monkeypatch):
        """开发模式 data_dir 为相对路径 → 基于项目根解析"""
        from backend.config import config, get_data_dir

        monkeypatch.delenv("NATSUME_DATA_DIR", raising=False)
        monkeypatch.setattr(config, "data_dir", "my_data")
        monkeypatch.setattr(sys, "frozen", False, raising=False)
        assert get_data_dir() == os.path.join(self._project_root(), "my_data")

    def test_frozen_win32(self, monkeypatch):
        """打包版 Windows → %APPDATA%/AI Natsume"""
        from backend.config import get_data_dir

        monkeypatch.delenv("NATSUME_DATA_DIR", raising=False)
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "platform", "win32", raising=False)
        monkeypatch.setenv("APPDATA", r"C:\Roaming")
        assert get_data_dir() == os.path.join(r"C:\Roaming", "AI Natsume")

    def test_env_overrides_frozen(self, monkeypatch, tmp_path):
        """环境变量 NATSUME_DATA_DIR 覆盖打包版固定目录"""
        from backend.config import get_data_dir

        monkeypatch.setenv("NATSUME_DATA_DIR", str(tmp_path))
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "platform", "win32", raising=False)
        monkeypatch.setenv("APPDATA", r"C:\Roaming")
        assert get_data_dir() == str(tmp_path)

    def test_env_overrides_dev_config(self, monkeypatch, tmp_path):
        """环境变量 NATSUME_DATA_DIR 覆盖开发版 config.data_dir"""
        from backend.config import config, get_data_dir

        monkeypatch.setenv("NATSUME_DATA_DIR", str(tmp_path))
        monkeypatch.setattr(config, "data_dir", "my_data")
        monkeypatch.setattr(sys, "frozen", False, raising=False)
        assert get_data_dir() == str(tmp_path)
