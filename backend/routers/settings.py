"""设置路由 — 运行时设置、AI 自动发图开关、模型列表探测"""

import logging
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.app_context import AppContext, get_context
from backend.security import validate_upstream_url

logger = logging.getLogger(__name__)

router = APIRouter()


class ModelListRequest(BaseModel):
    base_url: str = Field(default="", max_length=2048)
    api_key: str = Field(default="", max_length=512)
    section: Literal["llm", "image", "tts"] = "llm"  # 配置节名称，用于从正确的节恢复脱敏 Key


@router.get("/api/settings")
async def get_settings():
    """获取当前所有配置（API Key 脱敏）"""
    try:
        from backend.settings import get_settings as _get_settings

        return _get_settings()
    except Exception as e:
        logger.error("读取设置失败: %s", type(e).__name__)
        return {"error": "读取设置失败"}


@router.put("/api/settings")
async def save_settings(data: dict):
    """保存运行时设置到 settings.json"""
    try:
        from backend.settings import save_settings as _save_settings

        return _save_settings(data)
    except Exception as e:
        logger.error("保存设置失败: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="保存设置失败") from None


@router.get("/api/settings/auto_image")
async def get_auto_image(ctx: AppContext = Depends(get_context)):
    """获取 AI 自动发图开关状态"""
    enabled = ctx.image_trigger.auto_image_enabled if ctx.image_trigger else False
    return {"enabled": enabled}


@router.put("/api/settings/auto_image")
async def set_auto_image(data: dict, ctx: AppContext = Depends(get_context)):
    """设置 AI 自动发图开关（持久化到 settings.json，重启后保持）"""
    enabled = bool(data.get("enabled", True))
    if ctx.image_trigger:
        ctx.image_trigger.set_auto_image_enabled(enabled)
    try:
        from backend.settings import save_auto_image_setting

        save_auto_image_setting(enabled)
    except Exception as e:
        # 持久化失败不应导致请求失败，但记录以便排查
        logger.warning("[AUTO_IMAGE] 持久化开关失败: %s", type(e).__name__)
    return {"ok": True}


@router.post("/api/models/list")
async def fetch_model_list(req: ModelListRequest):
    """从 OpenAI 兼容 API 获取模型列表"""
    if not req.base_url or not req.api_key:
        return {"models": [], "error": "请先填写 API 地址和 Key"}
    validate_upstream_url(req.base_url)

    # 如果 API Key 是脱敏格式（含 ****），从已保存的设置中恢复真实 Key
    api_key = req.api_key
    if "****" in api_key:
        from backend.settings import load_settings

        saved = load_settings()
        # 用指定的 section 恢复（如 "llm" → saved["llm"]["api_key"]）
        real_key = saved.get(req.section, {}).get("api_key", "")
        if real_key and "****" not in real_key:
            api_key = real_key

    # 确保 base_url 以 /v1 结尾
    base_url = req.base_url.rstrip("/")
    if not base_url.endswith("/v1"):
        base_url += "/v1"

    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            resp = await client.get(
                f"{base_url}/models",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if resp.status_code == 401:
                return {"models": [], "error": "API Key 无效"}
            if resp.status_code == 404:
                # 尝试不带 /v1 前缀
                alt_url = req.base_url.rstrip("/")
                resp = await client.get(
                    f"{alt_url}/models",
                    headers={"Authorization": f"Bearer {api_key}"},
                )
            if resp.status_code != 200:
                return {"models": [], "error": f"请求失败 (HTTP {resp.status_code})"}

            data = resp.json()
            models = [m["id"] for m in data.get("data", []) if m.get("id")]
            models.sort()
            return {"models": models, "error": None}
    except httpx.ConnectError:
        return {"models": [], "error": "无法连接到服务器，请检查 API 地址"}
    except httpx.TimeoutException:
        return {"models": [], "error": "连接超时，请检查 API 地址"}
    except Exception as e:
        logger.warning("模型列表请求失败: %s", type(e).__name__)
        return {"models": [], "error": "请求模型列表失败，请检查地址和配置"}


@router.post("/api/settings/{section}/restore_preset")
async def restore_preset(section: str):
    """Reset a section (llm / image / tts) to builtin preset values.

    Clears user overrides from settings.json + OS keyring, re-applies the
    preset, rebuilds the affected service, and returns the new source.
    """
    from backend.preset import get_source, restore_builtin_section

    if section not in ("llm", "image", "tts"):
        raise HTTPException(status_code=400, detail=f"无效的配置节: {section}")

    if not restore_builtin_section(section):
        return {"restored": False, "source": get_source(section)}

    # Rebuild the affected service so the restored values take effect immediately.
    from backend.app_context import get_context_no_dep
    from backend.services import rebuild_image, rebuild_image_trigger, rebuild_llm, rebuild_tts

    ctx = get_context_no_dep()
    if ctx is not None:
        # The user's overrides are already gone at this point, so a rebuild error must
        # not turn into "restore failed" — report the reset and flag the restart need.
        try:
            if section == "llm":
                rebuild_llm(ctx)
            elif section == "image":
                rebuild_image(ctx)
                ctx.image_base_prompt, ctx.image_prompts = rebuild_image_trigger(ctx)
            else:
                rebuild_tts(ctx)
        except Exception as e:
            logger.warning("恢复内置配置后重建服务失败: %s", type(e).__name__)
            return {
                "restored": True,
                "source": get_source(section),
                "warning": "已恢复内置配置，但服务未能立即重建，请重启应用后生效",
            }

    return {"restored": True, "source": get_source(section)}
