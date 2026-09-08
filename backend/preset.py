"""Remote preset config: fetch shared service endpoints + keys at startup.

Priority model (preset fills empty slots only):
    user settings.json / keyring / env vars  >  remote preset  >  config.yaml  >  defaults

The preset is fetched from ``config.preset.url`` (or ``NATSUME_PRESET_URL`` env var),
cached to ``<data_dir>/preset_cache.json`` for offline fallback, and held in memory
for the session.  Shared keys are never written to settings.json or the OS keyring.
"""

from __future__ import annotations

import json
import logging
import os
import uuid

import httpx

from backend.config import config

logger = logging.getLogger(__name__)

PRESET_CACHE_FILE = "preset_cache.json"
PRESET_SECTIONS = ("llm", "image", "tts")
PRESET_FETCH_TIMEOUT = 5.0  # seconds

# Per-section identity fields that preset fills (and restore resets).
_SECTION_FIELDS: dict[str, list[str]] = {
    "llm": ["type", "base_url", "api_key", "model_name"],
    "image": ["type", "base_url", "api_key", "model_name"],
    "tts": ["type", "base_url", "api_key", "model_name", "voice", "voice_map"],
}

_cached_preset: dict | None = None


def _cache_path() -> str:
    return os.path.join(_data_dir(), PRESET_CACHE_FILE)


def _data_dir() -> str:
    from backend.config import get_data_dir

    return get_data_dir()


def get_install_id() -> str:
    """Load or generate a random install UUID (stored in the data dir)."""
    path = os.path.join(_data_dir(), "install_id")
    if os.path.exists(path):
        try:
            with open(path, encoding="ascii") as f:
                value = f.read().strip()
            if value:
                return value
        except OSError:
            pass
    install_id = str(uuid.uuid4())
    try:
        os.makedirs(_data_dir(), exist_ok=True)
        with open(path, "w", encoding="ascii") as f:
            f.write(install_id)
    except OSError as e:
        logger.warning("无法写入 install_id: %s", type(e).__name__)
    return install_id


def _use_cache() -> dict | None:
    """Load the cache and expose it as the session preset when available."""
    global _cached_preset

    data = _load_cache()
    if data is not None:
        _cached_preset = data
    return data


async def fetch_preset() -> dict | None:
    """Fetch the remote preset, falling back to the local cache on failure."""
    global _cached_preset

    url = config.preset.url.strip()
    if not url:
        logger.info("Preset URL 未配置，跳过远程配置拉取")
        return _use_cache()

    install_id = get_install_id()
    try:
        async with httpx.AsyncClient(timeout=PRESET_FETCH_TIMEOUT, follow_redirects=True) as client:
            resp = await client.get(url, headers={"X-Install-Id": install_id})
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("远程配置拉取失败 (%s)，尝试本地缓存", type(e).__name__)
        data = _use_cache()
        if data is None:
            return None
        _cached_preset = data
        return data

    # Basic shape validation: at least one known section with a non-empty key.
    if not any(isinstance(data.get(s), dict) and data[s].get("api_key") for s in PRESET_SECTIONS):
        logger.warning("远程配置格式无效，忽略")
        return _use_cache()

    _cached_preset = data
    _save_cache(data)
    logger.info("远程配置拉取成功 (sections=%s)", [s for s in PRESET_SECTIONS if s in data])
    return data


def _load_cache() -> dict | None:
    """Load the locally cached preset (offline fallback)."""
    path = _cache_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("读取本地缓存失败: %s", type(e).__name__)
    return None


def _save_cache(data: dict) -> None:
    """Persist the last-good preset for offline fallback."""
    path = _cache_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.warning("写入本地缓存失败: %s", type(e).__name__)


def get_cached_preset() -> dict | None:
    """Return the in-memory preset (remote fetch or cache)."""
    return _cached_preset


def get_preset_identity_fields(section: str) -> list[str]:
    """Identity fields the preset owns for a section (empty list for unknown ones)."""
    return _SECTION_FIELDS.get(section, [])


def _preset_section(section: str) -> dict | None:
    """The preset payload for a section, or None when the preset has nothing for it."""
    preset = _cached_preset
    section_data = preset.get(section) if isinstance(preset, dict) else None
    return section_data if isinstance(section_data, dict) else None


def get_preset_api_key(section: str) -> str:
    """Shared api_key the preset supplies for a section ("" when there is none)."""
    section_data = _preset_section(section)
    return str(section_data.get("api_key", "")) if section_data else ""


def _field_default(section_cfg, field: str):
    """Return the Pydantic default for a field (default_factory resolved).

    Fields like base_url / model_name / voice have non-empty Pydantic defaults,
    so "fill-empty" cannot distinguish them from user-set values — compare
    against the default instead.
    """
    info = type(section_cfg).model_fields.get(field)
    if info is None:
        return None
    try:
        return info.get_default(call_default_factory=True)
    except TypeError:
        return info.default


def apply_preset_to_config() -> None:
    """Fill config identity fields from the preset (never overwrite user values).

    Called after config.yaml + env + settings.json + keyring are all loaded,
    so any field differing from its Pydantic default came from a user layer.
    """
    preset = _cached_preset
    if not preset:
        return
    for section in PRESET_SECTIONS:
        section_data = preset.get(section)
        if not isinstance(section_data, dict):
            continue
        section_cfg = getattr(config, section, None)
        if section_cfg is None:
            continue
        if getattr(section_cfg, "api_key", ""):
            continue  # user configured this section — leave it entirely alone
        for field in _SECTION_FIELDS.get(section, []):
            value = section_data.get(field)
            if value is None or value == "":
                continue
            default = _field_default(section_cfg, field)
            if isinstance(default, dict):
                if not isinstance(value, dict):
                    continue
            elif not isinstance(value, str):
                continue
            current = getattr(section_cfg, field, None)
            if current and current != default:
                continue  # user explicitly set this field
            if current != value:
                setattr(section_cfg, field, value)


def get_source(section: str) -> str:
    """Determine where the effective api_key for a section came from.

    Returns "builtin" | "user" | "none" — stateless, derived by comparing
    the effective key to the in-memory preset key.
    """
    section_cfg = getattr(config, section, None)
    effective_key = getattr(section_cfg, "api_key", "") or ""
    if not effective_key:
        return "none"
    preset_key = get_preset_api_key(section)
    if preset_key and effective_key == preset_key:
        return "builtin"
    return "user"


def get_sources() -> dict[str, str]:
    """Source for all three sections (drives status endpoint + UI badges)."""
    return {section: get_source(section) for section in PRESET_SECTIONS}


def has_builtin_section(section: str) -> bool:
    """Return whether a usable preset identity for this section is available."""
    return bool(get_preset_api_key(section).strip())


def restore_builtin_section(section: str) -> bool:
    """Reset a section to builtin values: clear user overrides, re-apply preset.

    Clears the section's identity fields from settings.json + OS keyring, then
    re-applies the preset (fill-empty).  Other tuning params (temperature etc.)
    are left untouched.  Returns True if the section was actually reset.
    """
    from backend.settings import clear_section_overrides, delete_section_secret

    if section not in PRESET_SECTIONS:
        return False
    section_cfg = getattr(config, section, None)
    if section_cfg is None:
        return False
    if not has_builtin_section(section):
        return False

    clear_section_overrides(section)
    delete_section_secret(f"{section}.api_key")

    for field in _SECTION_FIELDS.get(section, []):
        default = _field_default(section_cfg, field)
        setattr(section_cfg, field, default if default is not None else "")
    apply_preset_to_config()

    logger.info("已恢复内置配置: %s (source=%s)", section, get_source(section))
    return True
