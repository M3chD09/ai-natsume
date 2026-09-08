"""配置管理 — 加载 config.yaml 并提供带验证的配置模型

支持:
  1. 从 config.yaml 加载基础配置
  2. 通过 .env 文件或环境变量覆盖敏感字段
  3. 运行时优先级: settings.json > 环境变量 > .env 文件 > config.yaml > 默认值
  4. 使用 Pydantic 做类型验证和别名
  5. 纯环境变量启动（config.yaml 缺失时自动回退到默认值 + 环境变量）
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

# ========== 默认常量 ==========

DEFAULT_OPENAI_BASE_URL: str = "https://api.openai.com/v1"
DEFAULT_CONFIG_FILENAME: str = "config.yaml"


def _project_root() -> str:
    """项目根目录 = backend/ 的上两级（backend/config.py → 项目根）"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_data_dir() -> str:
    """获取唯一运行时数据根目录

    优先级（任意模式统一）：
        1. NATSUME_DATA_DIR 环境变量（绝对路径直接用；相对路径基于项目根解析）
        2. 打包模式 → 固定系统应用数据目录（不可配置）：
               Windows: %APPDATA%/AI Natsume
               macOS:   ~/Library/Application Support/AI Natsume
               Linux:   ~/.local/share/AI Natsume
          开发模式 → config.data_dir（来自 config.yaml；相对路径基于项目根解析）
        3. 默认：打包版同上固定目录；开发版 <project_root>/data

    所有运行时数据（chat.db、settings.json、images/、logs/）均直接位于此目录下。
    """
    env_data_dir = os.environ.get("NATSUME_DATA_DIR", "").strip()
    if env_data_dir:
        root = _project_root()
        if os.path.isabs(env_data_dir):
            return env_data_dir
        return os.path.join(root, env_data_dir)

    if getattr(sys, "frozen", False):
        # PyInstaller 打包模式
        if sys.platform == "win32":
            appdata = os.environ.get("APPDATA", "")
            if appdata:
                return os.path.join(appdata, "AI Natsume")
            # APPDATA 缺失时兜底，避免落入 _MEIPASS 程序目录
            return os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "AI Natsume")
        if sys.platform == "darwin":
            return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "AI Natsume")
        return os.path.join(os.path.expanduser("~"), ".local", "share", "AI Natsume")

    root = _project_root()
    data_dir = (config.data_dir or "").strip()
    if not data_dir:
        return os.path.join(root, "data")
    if os.path.isabs(data_dir):
        return data_dir
    # 相对路径 → 基于项目根解析，而非 cwd（cwd 在打包版会被 chdir 到 _MEIPASS）
    return os.path.join(root, data_dir)


# ========== 嵌套配置模型 ==========


class LLMConfig(BaseModel):
    """LLM 配置"""

    type: str = Field(default="openai", min_length=1)
    api_key: str = ""
    base_url: str = Field(default=DEFAULT_OPENAI_BASE_URL, min_length=1)
    model_name: str = Field(default="gpt-4o-mini", min_length=1)
    max_tokens: int = Field(default=2048, ge=1, le=1_000_000)
    temperature: float = Field(default=0.8, ge=0.0, le=2.0)


class SceneTriggerConfig(BaseModel):
    """场景触发配置"""

    enabled: bool = True
    label: str = ""  # 场景显示名称（如 "🏫 校园"），为空时使用 key
    base_prompt: str = "{scene_part}"
    negative_prompt: str = ""
    scene_part: str = ""
    variations: list[str] = []


class AutoImageConfig(BaseModel):
    """AI 自动发图设置"""

    enabled: bool = True
    max_per_session: int = Field(default=5, ge=0, le=100)
    cooldown_messages: int = Field(default=3, ge=0, le=100)


class ImageConfig(BaseModel):
    """图片生成配置"""

    type: str = Field(default="openai", min_length=1)
    api_key: str = ""
    base_url: str = Field(default=DEFAULT_OPENAI_BASE_URL, min_length=1)
    model_name: str = Field(default="dall-e-3", min_length=1)
    mode: str = "auto"  # auto（按模型名推断） | dalle | agnes
    size: str = Field(default="1024x1024", min_length=1)
    ratio: str = Field(default="1:1", min_length=1)
    response_format: str = "b64_json"
    extra_body: dict[str, Any] | None = None
    n: int = Field(default=1, ge=1, le=16)
    prompt_file: str = Field(default="prompts/image/prompts.yaml", min_length=1)  # 画图提示词模板文件（角色 + 场景）
    auto_image: AutoImageConfig = Field(default_factory=AutoImageConfig)


class ServerConfig(BaseModel):
    """服务器配置"""

    host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=8766, ge=1, le=65535)
    static_dir: str = Field(default="./dist/frontend", min_length=1)
    auth_token: str = Field(default="", max_length=512)


class PresetConfig(BaseModel):
    """Remote preset config source (built-in shared service endpoints)."""

    url: str = ""  # empty = preset disabled; env NATSUME_PRESET_URL overrides


class TTSConfig(BaseModel):
    """TTS 配置"""

    type: str = Field(default="openai", min_length=1)  # openai: OpenAI 兼容 TTS API
    api_key: str = ""
    base_url: str = Field(default=DEFAULT_OPENAI_BASE_URL, min_length=1)
    model_name: str = Field(default="tts-1", min_length=1)
    voice: str = Field(default="alloy", min_length=1)
    speed: float = Field(default=1.0, ge=0.25, le=4.0)
    response_format: str = ""
    voice_map: dict[str, str] = Field(default_factory=dict)  # emotion → voice 映射（如 {"giggling": "fable"}）


class LoggingConfig(BaseModel):
    """日志配置"""

    level: str = "INFO"
    log_file: bool = True
    llm_request: bool = False  # 默认不记录用户消息、工具参数或提示词
    llm_response: bool = True  # 记录 LLM 响应详情（TTFT / 完成统计）


class MemoryConfig(BaseModel):
    """长期记忆配置

    记忆系统分层：
    - 事实/事件记忆：存 memories 表，检索方式由 retrieval 决定（keyword / 未来 embedding）
    - 滚动会话摘要：存 conversation_summary 表，突破短时上下文限制
    """

    enabled: bool = True  # 记忆系统总开关
    retrieval: str = "keyword"  # 检索实现：keyword（LIKE 子串）| 未来 "embedding"
    max_context_memories: int = Field(default=8, ge=0, le=100)  # 每轮注入的相关记忆数上限
    core_memories: int = Field(default=3, ge=0, le=100)  # 核心记忆数上限
    extract_every_n_turns: int = Field(default=10, ge=1, le=1000)  # 每隔 N 轮对话做一次后台批量提取
    summary_trigger_messages: int = Field(default=30, ge=1, le=100_000)  # 历史超过该条数时开始滚动摘要
    summary_keep_recent: int = Field(default=15, ge=0, le=100_000)  # 摘要时保留最近 N 条原始消息不压缩
    max_memories: int = Field(default=200, ge=0, le=100_000)  # 记忆条数上限，0 表示不限制


class AppConfig(BaseModel):
    """应用顶层配置"""

    data_dir: str = ""  # 开发模式数据目录；空=默认 <项目根>/data。打包模式忽略。环境变量 NATSUME_DATA_DIR 覆盖。
    llm: LLMConfig = Field(default_factory=LLMConfig)
    image: ImageConfig = Field(default_factory=ImageConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    preset: PresetConfig = Field(default_factory=PresetConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)


# ========== 环境变量辅助 ==========

_ENV_KEY_MAP: dict[str, str] = {
    # ---- Data ----
    "NATSUME_DATA_DIR": "data_dir",
    # ---- LLM ----
    "NATSUME_LLM_TYPE": "llm.type",
    "NATSUME_LLM_API_KEY": "llm.api_key",
    "NATSUME_LLM_BASE_URL": "llm.base_url",
    "NATSUME_LLM_MODEL_NAME": "llm.model_name",
    "NATSUME_LLM_MAX_TOKENS": "llm.max_tokens",
    "NATSUME_LLM_TEMPERATURE": "llm.temperature",
    # ---- Image ----
    "NATSUME_IMAGE_TYPE": "image.type",
    "NATSUME_IMAGE_API_KEY": "image.api_key",
    "NATSUME_IMAGE_BASE_URL": "image.base_url",
    "NATSUME_IMAGE_MODEL_NAME": "image.model_name",
    "NATSUME_IMAGE_MODE": "image.mode",
    "NATSUME_IMAGE_SIZE": "image.size",
    "NATSUME_IMAGE_RATIO": "image.ratio",
    "NATSUME_IMAGE_RESPONSE_FORMAT": "image.response_format",
    "NATSUME_IMAGE_N": "image.n",
    "NATSUME_IMAGE_EXTRA_BODY": "image.extra_body",
    # AutoImage 嵌套
    "NATSUME_IMAGE_AUTO_IMAGE_ENABLED": "image.auto_image.enabled",
    "NATSUME_IMAGE_AUTO_IMAGE_MAX_PER_SESSION": "image.auto_image.max_per_session",
    "NATSUME_IMAGE_AUTO_IMAGE_COOLDOWN": "image.auto_image.cooldown_messages",
    # Prompt 文件路径
    "NATSUME_IMAGE_PROMPT_FILE": "image.prompt_file",
    # ---- TTS ----
    "NATSUME_TTS_TYPE": "tts.type",
    "NATSUME_TTS_API_KEY": "tts.api_key",
    "NATSUME_TTS_BASE_URL": "tts.base_url",
    "NATSUME_TTS_MODEL_NAME": "tts.model_name",
    "NATSUME_TTS_VOICE": "tts.voice",
    "NATSUME_TTS_SPEED": "tts.speed",
    "NATSUME_TTS_RESPONSE_FORMAT": "tts.response_format",
    # ---- Server ----
    "NATSUME_SERVER_HOST": "server.host",
    "NATSUME_SERVER_PORT": "server.port",
    "NATSUME_SERVER_STATIC_DIR": "server.static_dir",
    "NATSUME_SERVER_AUTH_TOKEN": "server.auth_token",
    # ---- Preset ----
    "NATSUME_PRESET_URL": "preset.url",
    # ---- Logging ----
    "NATSUME_LOG_LEVEL": "logging.level",
    "NATSUME_LOG_FILE": "logging.log_file",
    "NATSUME_LOG_LLM_REQUEST": "logging.llm_request",
    "NATSUME_LOG_LLM_RESPONSE": "logging.llm_response",
    # ---- Memory ----
    "NATSUME_MEMORY_ENABLED": "memory.enabled",
    "NATSUME_MEMORY_RETRIEVAL": "memory.retrieval",
    "NATSUME_MEMORY_MAX_CONTEXT": "memory.max_context_memories",
    "NATSUME_MEMORY_CORE": "memory.core_memories",
    "NATSUME_MEMORY_EXTRACT_EVERY": "memory.extract_every_n_turns",
    "NATSUME_MEMORY_SUMMARY_TRIGGER": "memory.summary_trigger_messages",
    "NATSUME_MEMORY_SUMMARY_KEEP_RECENT": "memory.summary_keep_recent",
    "NATSUME_MEMORY_MAX": "memory.max_memories",
}


def _find_dotenv() -> str | None:
    """按优先级查找 .env 文件"""
    # 1. 当前工作目录
    cwd = Path.cwd() / ".env"
    if cwd.exists():
        return str(cwd)
    # 2. exe 所在目录（PyInstaller 打包场景）
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).parent / ".env"
        if exe_dir.exists():
            return str(exe_dir)
    # 3. 脚本所在目录
    script_dir = Path(__file__).resolve().parent.parent / ".env"
    if script_dir.exists():
        return str(script_dir)
    return None


def _try_load_dotenv(dotenv_path: str | None = None) -> None:
    """简易 .env 加载器（避免引入 python-dotenv 依赖）

    如果未指定路径，则按优先级搜索 .env 文件。
    已存在的环境变量不会被覆盖。
    """
    if dotenv_path is None:
        dotenv_path = _find_dotenv()
    if dotenv_path is None:
        return
    path = Path(dotenv_path)
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip("\"'")
            if key and key not in os.environ:
                os.environ[key] = value


def _try_convert(value: str, target_type: type) -> Any:
    """将环境变量字符串值转换为目标类型

    字符串字段必须优先按字符串处理；否则模型名或 URL 恰好为 ``"true"``
    时会被错误转换成布尔值。空字符串由 _apply_env_overrides 提前过滤，
    不进入本函数。
    """
    if target_type is str:
        return value
    if target_type is bool:
        if value.lower() in ("true", "yes", "1"):
            return True
        if value.lower() in ("false", "no", "0"):
            return False
        return value
    if target_type is int:
        try:
            return int(value)
        except ValueError:
            return value
    if target_type is float:
        try:
            return float(value)
        except ValueError:
            return value
    return value


def _try_parse_json(value: str) -> Any:
    """尝试将字符串解析为 JSON（用于 dict/list 等复杂类型）"""
    if not value.startswith(("{", "[")):
        return value  # 非 JSON 格式，原样返回
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value


def _apply_env_overrides(cfg: dict) -> dict:
    """用环境变量覆盖 dict 中的字段（支持点号路径）"""
    for env_key, cfg_path in _ENV_KEY_MAP.items():
        env_val = os.environ.get(env_key)
        # 空字符串不覆盖，避免空值触发必填字段的 Pydantic 校验失败
        if env_val is None or env_val == "":
            continue
        parts = cfg_path.split(".")
        target = cfg
        for part in parts[:-1]:
            if part not in target:
                target[part] = {}
            target = target[part]
        # 类型转换
        last_part = parts[-1]
        if last_part in target:
            existing = target[last_part]
            if existing is not None:
                target[last_part] = _try_convert(env_val, type(existing))
            else:
                # 值为 None：尝试 JSON 解析（用于 Optional[dict] 等字段）
                target[last_part] = _try_parse_json(env_val)
        else:
            # 键不存在：尝试 JSON 解析，否则保留原字符串
            target[last_part] = _try_parse_json(env_val)
    return cfg


# ========== 配置加载器 ==========


def load_config(path: str | None = DEFAULT_CONFIG_FILENAME) -> AppConfig:
    """从 YAML 文件加载配置，返回带验证的 AppConfig 对象

    Args:
        path: config.yaml 路径。如果为 None 或文件不存在，则只使用环境变量 + 默认值。

    Returns:
        AppConfig 实例

    注意：本函数不修改模块级 ``config`` 全局对象；需要安装到全局时使用
    :func:`load_config_global`。
    """
    # 尝试加载 .env
    _try_load_dotenv()

    # 加载 YAML（可选）
    raw: dict[str, Any] = {}
    if path:
        config_path = Path(path)
        if config_path.exists():
            with open(config_path, encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
        else:
            import logging as _log

            _log.getLogger(__name__).info("配置文件 %s 不存在，仅使用环境变量 + 默认值", path)

    # 环境变量覆盖
    raw = _apply_env_overrides(raw)

    # Pydantic 验证
    return AppConfig.model_validate(raw)


def load_config_global(path: str | None = DEFAULT_CONFIG_FILENAME) -> AppConfig:
    """加载配置并安装为模块级 ``config`` 单例

    启动时（launcher）或测试中调用。通过原地更新 ``config`` 对象的方式安装，
    因此任何早已 ``from backend.config import config`` 绑定了旧对象的调用方
    （main.py、settings.py、scripts）无需重新导入，仍能看到新值。

    Args:
        path: config.yaml 路径。

    Returns:
        安装后的 AppConfig 实例
    """
    global config
    loaded = load_config(path)
    config.__dict__.update(loaded.__dict__)
    return config


# 全局配置单例（启动时通过 load_config_global 原地更新，否则为默认值）
config: AppConfig = AppConfig()
