"""运行时设置管理

保存/加载 settings.json 覆盖 config.yaml 的配置项。
支持运行时热更新 LLM / Image / TTS 等配置，无需重启。

设置优先级:
    settings.json > 环境变量 > .env > config.yaml > 默认值
"""

import json
import logging
import os
from collections.abc import Callable
from copy import deepcopy
from typing import Any

from backend.config import AppConfig, config
from backend.secrets import SecretStoreError, get_secret, set_secret

logger = logging.getLogger(__name__)

# 设置文件路径（基于 data_dir）
_SETTINGS_FILE = "settings.json"

# 需要重启服务才能生效的配置项
_RESTART_REQUIRED_KEYS = {
    "server.host",
    "server.port",
    "server.static_dir",
    "server.auth_token",
    "logging.level",
    "logging.log_file",
}

# 需重启字段的中文展示标签（随 GET /api/settings 下发，前端不再硬编码副本）
_RESTART_LABELS = {
    "server.host": "监听地址",
    "server.port": "端口",
    "server.static_dir": "前端目录",
    "server.auth_token": "访问令牌",
    "logging.level": "日志级别",
    "logging.log_file": "日志文件",
}

# 敏感字段（存入操作系统凭据存储，API 返回时仅显示部分字符）
_SENSITIVE_KEYS = {
    "llm.api_key",
    "image.api_key",
    "tts.api_key",
    "server.auth_token",
}


def _get_path(data: dict[str, Any], path: str) -> Any:
    value: Any = data
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _set_path(data: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    target = data
    for part in parts[:-1]:
        child = target.get(part)
        if not isinstance(child, dict):
            child = {}
            target[part] = child
        target = child
    target[parts[-1]] = value


def _load_secrets(data: dict[str, Any]) -> None:
    """将 OS 凭据存储中的值补到配置字典中尚未设置的敏感字段。

    仅覆盖当前为空（config.yaml/env 未提供）的敏感字段：keyring 是「配置之外」的
    存储，不应无条件压过 env/config 的显式配置（否则重启后新 auth token /
    API Key 会被旧凭据静默覆盖，导致认证僵局）。若显式配置了值，则以显式值为准。
    """
    for path in _SENSITIVE_KEYS:
        current = _get_path(data, path)
        # 已有显式值（来自 config.yaml / env / settings.json）时，keyring 不再覆盖
        if current:
            continue
        try:
            value = get_secret(path)
        except SecretStoreError as e:
            logger.warning("读取凭据失败: %s", type(e).__name__)
            continue
        if value:
            _set_path(data, path, value)


def _save_secrets_and_strip(data: dict[str, Any]) -> list[str]:
    """保存敏感字段到 OS 凭据存储，并从待写入 JSON 中移除明文。

    凭据存储不可用（如无头系统无 keyring）时降级：将明文保留在
    ``data`` 中（仍会写入 settings.json，key 不丢），记警告日志，
    并把对应敏感字段路径加入返回值，供调用方在响应中提示用户。

    Returns:
        因凭据存储不可用而回退为明文保存的敏感字段路径列表。
    """
    fallback_paths: list[str] = []
    for path in _SENSITIVE_KEYS:
        value = _get_path(data, path)
        if value is None:
            continue
        try:
            set_secret(path, str(value))
        except SecretStoreError as e:
            logger.warning("凭据存储不可用，%s 将明文保存在 settings.json: %s", path, type(e).__name__)
            fallback_paths.append(path)
            continue
        _set_path(data, path, "")
    return fallback_paths


def _settings_path() -> str:
    """获取 settings.json 的绝对路径"""
    from backend.config import get_data_dir

    return os.path.join(get_data_dir(), _SETTINGS_FILE)


def _mask_key(key: str) -> str:
    """脱敏 API Key: sk-proj-xxxx...abcd → sk-p****...abcd"""
    if len(key) <= 8:
        return "****"
    return key[:4] + "****" + key[-4:]


def load_settings() -> dict[str, Any]:
    """从 settings.json 加载设置，并覆盖到 config 对象

    Returns:
        完整的配置字典（config.yaml 默认值 + settings.json 覆盖）
    """
    from backend.config import config

    # 1. 获取 config.yaml 的默认值（通过配置对象反序列化）
    config_data = _config_to_dict(config)

    # 2. 加载 settings.json 覆盖
    settings_path = _settings_path()
    if os.path.exists(settings_path):
        try:
            with open(settings_path, encoding="utf-8") as f:
                overrides = json.load(f)
            _deep_merge(config_data, overrides)
            logger.info("已加载运行时设置: %s", settings_path)
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("设置文件加载失败: %s", type(e).__name__)

    _load_secrets(config_data)

    # 3. 校验运行时覆盖，避免任意 JSON 值直接写入 Pydantic 模型。
    try:
        config_data = AppConfig.model_validate(config_data).model_dump()
    except Exception as e:
        logger.warning("运行时设置包含无效值，忽略设置文件: %s", type(e).__name__)
        config_data = _config_to_dict(config)

    # 4. 将校验后的配置应用到 config 对象
    _apply_to_config(config_data)

    return config_data


def _apply_to_config(config_data: dict[str, Any]) -> None:
    """将配置字典的值应用到 config 对象

    遍历 settings.json 中的各节，覆盖 config 的对应字段。
    嵌套 Pydantic 模型按字段逐个赋值，避免 dict 替换模型对象。
    """
    from pydantic import BaseModel

    from backend.config import config

    for section_name in ("llm", "image", "tts", "server", "logging", "memory"):
        section_data = config_data.get(section_name)
        if not isinstance(section_data, dict):
            continue
        section_cfg = getattr(config, section_name, None)
        if section_cfg is None:
            continue
        for key, val in section_data.items():
            if not hasattr(section_cfg, key):
                continue
            current_val = getattr(section_cfg, key)
            # 如果当前值是 Pydantic 模型，新值是 dict → 逐个字段赋值
            if isinstance(current_val, BaseModel) and isinstance(val, dict):
                for sub_key, sub_val in val.items():
                    if hasattr(current_val, sub_key):
                        setattr(current_val, sub_key, sub_val)
            else:
                setattr(section_cfg, key, val)


def _config_to_dict(obj) -> dict[str, Any]:
    """将 Pydantic 模型转换为字典"""
    return obj.model_dump()


def _deep_merge(base: dict, override: dict) -> None:
    """递归合并字典，override 的值覆盖 base"""
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


def get_settings() -> dict[str, Any]:
    """获取当前配置（API Key 脱敏），供前端读取

    Returns:
        {
            "config": { ... },       # 完整配置值（Key 脱敏）
            "restart_required": [...], # 需要重启的字段列表
            "sensitive_fields": [...]  # 敏感字段列表
        }
    """
    config_data = load_settings()

    # 标记哪些字段是敏感字段
    sensitive = list(_SENSITIVE_KEYS)

    # 脱敏
    config_data = _mask_sensitive(config_data, "")

    return {
        "config": config_data,
        "restart_required": list(_RESTART_REQUIRED_KEYS),
        "restart_labels": _RESTART_LABELS,
        "sensitive_fields": sensitive,
    }


def _mask_sensitive(data: Any, prefix: str) -> Any:
    """递归脱敏，用点号路径匹配 _SENSITIVE_KEYS"""
    if isinstance(data, dict):
        return {k: _mask_sensitive(v, f"{prefix}.{k}" if prefix else k) for k, v in data.items()}
    if isinstance(data, str) and prefix in _SENSITIVE_KEYS:
        if data:  # 非空字符串才脱敏
            return _mask_key(data)
    return data


def save_settings(raw: dict[str, Any]) -> dict[str, Any]:
    """保存用户提交的设置到 settings.json

    Args:
        raw: 前端提交的完整配置字典（Key 可能已脱敏）

    Returns:
        保存后的配置摘要（含警告信息）
    """
    # 1. 加载当前设置（用于恢复未修改的敏感字段）
    current = load_settings()

    # 2. 如果用户提交的 Key 是脱敏格式（如 "sk-p****bcde"），
    #    说明用户没修改，保留原值
    _restore_unmasked(raw, current, "")

    # 3. 只接受 AppConfig 中声明的字段，并在写入/应用前统一校验。
    candidate = _config_to_dict(config)
    _deep_merge(candidate, raw)
    validated = AppConfig.model_validate(candidate).model_dump()
    runtime_data = validated
    persisted = deepcopy(runtime_data)
    # 身份字段的去留由「保存后是否仍在使用内置 Key」决定，两处裁剪必须用同一份计划，
    # 否则变更检测会把内置值误报成用户改动。
    ephemeral = _preset_ephemeral_fields(persisted, current)
    _drop_preset_identity(persisted, ephemeral)
    persisted.pop("data_dir", None)

    # data_dir 是启动期配置，不参与网页设置的变更检测或持久化。
    current_for_compare = deepcopy(current)
    _drop_preset_identity(current_for_compare, ephemeral)
    current_for_compare.pop("data_dir", None)
    changed = _detect_changes(persisted, current_for_compare)
    can_apply = [k for k in changed if k not in _RESTART_REQUIRED_KEYS]
    needs_restart = [k for k in changed if k in _RESTART_REQUIRED_KEYS]

    # 4. 写入经校验的配置，避免未知字段或非法类型进入 settings.json。
    settings_path = _settings_path()
    os.makedirs(os.path.dirname(settings_path), exist_ok=True)
    fallback_paths = _save_secrets_and_strip(persisted)
    with open(settings_path, "w", encoding="utf-8") as f:
        json.dump(persisted, f, ensure_ascii=False, indent=2)

    logger.info("设置已保存: %s", settings_path)

    # 5. 尝试运行时应用（某些配置需要重启）
    if can_apply:
        _apply_runtime(runtime_data, can_apply)

    result = {
        "saved": True,
        "applied": can_apply,
        "restart_required": needs_restart,
    }
    warnings: list[str] = []
    if needs_restart:
        warnings.append(f"部分配置需要重启服务才能生效: {', '.join(needs_restart)}")
    if fallback_paths:
        warnings.append(
            "操作系统凭据存储不可用，以下敏感配置已明文保存在 settings.json，"
            "请及时恢复凭据存储或删除文件: " + ", ".join(fallback_paths)
        )
    if warnings:
        result["warning"] = "；".join(warnings)

    return result


def clear_section_overrides(section: str) -> None:
    """Remove a section's identity fields from settings.json (restore-preset step 1).

    Clears only the identity fields (api_key / base_url / model_name / etc.)
    so that preset fill-empty can take over.  Other tuning params in the
    section (e.g. temperature, voice_map) are left untouched.
    """
    from backend.preset import _SECTION_FIELDS

    settings_path = _settings_path()
    if not os.path.exists(settings_path):
        return
    try:
        with open(settings_path, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("读取 settings.json 失败: %s", type(e).__name__)
        return

    section_data = data.get(section)
    if not isinstance(section_data, dict):
        return
    for field in _SECTION_FIELDS.get(section, []):
        section_data.pop(field, None)
    # Also clear api_key in case it fell back to plaintext in settings.json.
    section_data.pop("api_key", None)

    try:
        with open(settings_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.warning("写入 settings.json 失败: %s", type(e).__name__)


def _preset_ephemeral_fields(data: dict[str, Any], current: dict[str, Any]) -> dict[str, list[str]]:
    """Identity fields that a section's preset will re-supply on the next start.

    While a section still runs on the shared builtin key, persisting those fields
    would freeze that key into settings.json / the keyring, so a later remote key
    rotation gets ignored.  Once the submitted key is the user's own, the section
    is user-owned again: nothing may be dropped, or the relay address and model
    silently revert to the shipped defaults on the next start.

    Returns:
        section → list of field names to keep out of the persisted config.
    """
    from backend.preset import PRESET_SECTIONS, get_preset_api_key, get_preset_identity_fields

    plan: dict[str, list[str]] = {}
    for section in PRESET_SECTIONS:
        shared_key = get_preset_api_key(section)
        data_section = data.get(section)
        current_section = current.get(section)
        if not shared_key or not isinstance(data_section, dict) or not isinstance(current_section, dict):
            continue
        if data_section.get("api_key", "") != shared_key:
            continue  # user owns this section now — persist every field
        keep = [
            field
            for field in get_preset_identity_fields(section)
            if field in data_section and data_section[field] == current_section.get(field)
        ]
        if keep:
            plan[section] = keep
    return plan


def _drop_preset_identity(data: dict[str, Any], plan: dict[str, list[str]]) -> None:
    """Delete the planned (section, field) entries from a config dict in place."""
    for section, fields in plan.items():
        section_data = data.get(section)
        if not isinstance(section_data, dict):
            continue
        for field in fields:
            section_data.pop(field, None)


def delete_section_secret(path: str) -> None:
    """Delete a keyring entry for a sensitive field (restore-preset step 2)."""
    try:
        set_secret(path, "")
    except SecretStoreError as e:
        logger.warning("删除凭据失败 %s: %s", path, type(e).__name__)


def save_auto_image_setting(enabled: bool) -> None:
    """持久化 AI 自动发图开关到 settings.json，并同步到运行中的 config

    工具栏开关与设置页共用同一数据源；仅更新 image.auto_image.enabled 一个键，
    不影响其他配置（尤其不触碰已保存的 API Key）。
    """
    config_data = load_settings()
    image_section = config_data.setdefault("image", {})
    auto_image = image_section.get("auto_image")
    if not isinstance(auto_image, dict):
        auto_image = {}
        image_section["auto_image"] = auto_image
    auto_image["enabled"] = bool(enabled)

    settings_path = _settings_path()
    os.makedirs(os.path.dirname(settings_path), exist_ok=True)
    persisted = deepcopy(config_data)
    _drop_preset_identity(persisted, _preset_ephemeral_fields(persisted, config_data))
    _save_secrets_and_strip(persisted)
    with open(settings_path, "w", encoding="utf-8") as f:
        json.dump(persisted, f, ensure_ascii=False, indent=2)

    # 同步到运行中的 config，避免设置页保存 image 配置触发重建时把开关还原
    _apply_to_config(config_data)
    logger.info("AI 自动发图开关已持久化: %s", enabled)


def _restore_unmasked(submitted: Any, current: Any, prefix: str) -> None:
    """恢复未修改的敏感字段

    如果用户提交的值是脱敏格式（如 "sk-p****bcde"），
    说明用户没有修改，用 current 中的原始值替换。
    """
    if isinstance(submitted, dict) and isinstance(current, dict):
        for key in list(submitted.keys()):
            if key in current:
                new_prefix = f"{prefix}.{key}" if prefix else key
                if isinstance(submitted[key], dict) and isinstance(current[key], dict):
                    _restore_unmasked(submitted[key], current[key], new_prefix)
                elif new_prefix in _SENSITIVE_KEYS:
                    # 如果提交的值包含 ****，说明没修改
                    if isinstance(submitted[key], str) and "****" in submitted[key]:
                        submitted[key] = current[key]


def _detect_changes(new: dict[str, Any], old: dict[str, Any]) -> list:
    """检测哪些字段发生了变化，返回变化字段的点号路径列表"""
    changed = []

    def _walk(n, o, prefix):
        for key in {**n, **o}:  # 合并字典键并去重
            path = f"{prefix}.{key}" if prefix else key
            if key not in n:
                changed.append(path)
            elif key not in o:
                changed.append(path)
            elif isinstance(n[key], dict) and isinstance(o[key], dict):
                _walk(n[key], o[key], path)
            elif n[key] != o[key]:
                changed.append(path)

    _walk(new, old, "")
    return changed


def _apply_runtime(config_data: dict[str, Any], changed_keys: list) -> None:
    """将配置应用到运行中的服务（不重启）

    根据 changed_keys 检测实际变更的配置节，仅重建发生变更的服务。

    当前支持运行时更新的配置:
    - LLM: api_key, base_url, model_name, max_tokens, temperature
    - Image: api_key, base_url, model_name, auto_image
    - TTS: api_key, base_url, model_name, voice, speed
    - Memory: enabled, retrieval, max_context_memories, core_memories,
      extract_every_n_turns, summary_trigger_messages, summary_keep_recent
    """

    # 从 changed_keys 提取实际变更的配置节
    changed_sections = {s.split(".")[0] for s in changed_keys}

    # 仅对变更的配置节应用新值（复用 _apply_to_config 的嵌套模型安全赋值逻辑）
    changed_data = {
        section: config_data[section] for section in changed_sections if isinstance(config_data.get(section), dict)
    }
    _apply_to_config(changed_data)

    if "llm" in changed_sections:
        _recreate_llm()
    if "image" in changed_sections:
        _recreate_image_generator()
        _recreate_image_trigger()
    if "tts" in changed_sections:
        _recreate_tts()
    if "memory" in changed_sections:
        _recreate_memory()

    logger.info("运行时配置已更新: %s", changed_sections)


def _recreate(rebuild_fn: Callable[[Any], None], log_msg: str = "") -> None:
    """运行时重建某服务：获取 AppContext → 调 services.rebuild_* → 打日志

    rebuild_fn 由各 _recreate_* 从 backend.services 传入（保持惰性导入，避免环）。
    """
    try:
        from backend.app_context import get_context_no_dep

        ctx = get_context_no_dep()
        if ctx is None:
            return
        rebuild_fn(ctx)
        if log_msg:
            logger.info(log_msg)
    except Exception as e:
        logger.warning("重新创建服务失败: %s", type(e).__name__)


def _recreate_llm() -> None:
    """重新创建 LLM 实例（运行时切换 API Key / Model 时使用）"""
    from backend.services import rebuild_llm

    _recreate(rebuild_llm, f"LLM 已重新创建: {config.llm.model_name}")


def _recreate_image_generator() -> None:
    """重新创建图片生成器实例（运行时切换 API Key / Model 时使用）"""
    from backend.services import rebuild_image

    _recreate(rebuild_image, "图片生成器已重新创建")


def _recreate_tts() -> None:
    """重新创建 TTS 实例（运行时切换 API Key / Voice 时使用）"""
    from backend.services import rebuild_tts

    _recreate(rebuild_tts, f"TTS 已重新创建: {config.tts.voice}")


def _recreate_image_trigger() -> None:
    """重新创建图片触发管理器（运行时切换 auto_image 配置时使用）"""
    from backend.services import rebuild_image_trigger

    def _rb(ctx: Any) -> None:
        ctx.image_base_prompt, ctx.image_prompts = rebuild_image_trigger(ctx, update_tool=True)

    _recreate(_rb)


def _recreate_memory() -> None:
    """重新创建记忆服务（运行时切换检索方式 / 阈值时使用）"""
    from backend.services import rebuild_memory

    _recreate(rebuild_memory, "记忆服务已重新创建")
