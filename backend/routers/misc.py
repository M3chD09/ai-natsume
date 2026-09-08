"""杂项路由 — TTS、历史、系统提示词模式、表情列表、服务状态"""

import asyncio
import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.app_context import AppContext, get_context
from backend.config import config

logger = logging.getLogger(__name__)

router = APIRouter()


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    emotion: str = Field(default="", max_length=128)  # 前端直传的 emotion（用于 voice_map 选择 voice）


@router.post("/api/tts")
async def text_to_speech(
    req: TTSRequest,
    ctx: AppContext = Depends(get_context),
):
    """文本转语音 — 使用当前配置的 TTS 引擎

    前端在对话中收到 expression 事件后，会将该 emotion 随请求传入，
    用于从 voice_map 中查找对应 voice；未传入时使用默认 voice。
    """
    if not ctx.tts:
        return JSONResponse(
            {"error": "TTS 未初始化，请检查 TTS 配置"},
            status_code=503,
        )
    try:
        voice = config.tts.voice_map.get(req.emotion) if req.emotion else None
        result = await ctx.tts.synthesize(req.text, voice=voice)
        return JSONResponse(result)
    except httpx.ConnectError:
        return JSONResponse(
            {"error": "TTS 服务未启动，请检查 TTS 配置"},
            status_code=503,
        )
    except (httpx.TimeoutException, TimeoutError):
        return JSONResponse(
            {"error": "TTS 合成超时，请稍后重试"},
            status_code=503,
        )
    except Exception as e:
        logger.error("[TTS] 生成失败: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="TTS 合成失败，请检查配置后重试") from None


@router.get("/api/history")
async def get_history(
    limit: int = Query(50, ge=1, le=500),
    ctx: AppContext = Depends(get_context),
):
    """获取对话历史"""
    history = await ctx.db.get_history(limit)
    return {"history": history}


@router.post("/api/history/clear")
async def clear_history(
    ctx: AppContext = Depends(get_context),
):
    """清空对话历史"""
    await ctx.db.clear_history()
    return {"status": "ok"}


@router.post("/api/history/recall")
async def recall_last_message(
    ctx: AppContext = Depends(get_context),
):
    """撤回最后一轮未完成的对话（删除最后一条 user 消息）

    供前端"停止并撤回"调用：用户中止流式回复后，删除已入库的用户消息，
    避免刷新后该消息"复活"。助手回复此时尚未入库，无需处理。
    """
    deleted = await ctx.db.delete_last_message_if_user()
    return {"status": "ok", "deleted": deleted}


@router.get("/api/system-prompt/mode")
async def get_system_prompt_mode(
    ctx: AppContext = Depends(get_context),
):
    """获取当前系统提示词模式及括号描写/交往阶段设置"""
    from backend.system_prompt import (
        DEFAULT_PAREN,
        DEFAULT_STAGE,
        DEFAULT_SYSTEM_PROMPT_MODE,
        MODE_LABELS,
        PAREN_LABELS,
        PAREN_OPTIONS,
        PROMPT_STAGES,
        SETTING_KEY_MODE,
        SETTING_KEY_PAREN,
        SETTING_KEY_STAGE,
        STAGE_LABELS,
        SYSTEM_PROMPT_MODES,
        is_valid_paren,
        is_valid_stage,
    )

    mode = await ctx.db.get_setting(SETTING_KEY_MODE, DEFAULT_SYSTEM_PROMPT_MODE)
    paren_raw = await ctx.db.get_setting(SETTING_KEY_PAREN, DEFAULT_PAREN)
    stage_raw = await ctx.db.get_setting(SETTING_KEY_STAGE, DEFAULT_STAGE)
    return {
        "mode": mode,
        "available": list(SYSTEM_PROMPT_MODES),
        "labels": MODE_LABELS,
        "paren": paren_raw if is_valid_paren(paren_raw) else DEFAULT_PAREN,
        "stage": stage_raw if is_valid_stage(stage_raw) else DEFAULT_STAGE,
        "paren_options": list(PAREN_OPTIONS),
        "paren_labels": PAREN_LABELS,
        "stage_options": list(PROMPT_STAGES),
        "stage_labels": STAGE_LABELS,
    }


@router.put("/api/system-prompt/mode")
async def set_system_prompt_mode(
    data: dict,
    ctx: AppContext = Depends(get_context),
):
    """设置系统提示词模式、括号描写、交往阶段"""
    from backend.system_prompt import (
        DEFAULT_PAREN,
        DEFAULT_STAGE,
        DEFAULT_SYSTEM_PROMPT_MODE,
        PAREN_OPTIONS,
        PROMPT_STAGES,
        SETTING_KEY_MODE,
        SETTING_KEY_PAREN,
        SETTING_KEY_STAGE,
        SYSTEM_PROMPT_MODES,
        is_valid_mode,
        is_valid_paren,
        is_valid_stage,
    )

    mode = data.get("mode", DEFAULT_SYSTEM_PROMPT_MODE)
    paren = data.get("paren", DEFAULT_PAREN)
    stage = data.get("stage", DEFAULT_STAGE)
    if not is_valid_mode(mode):
        raise HTTPException(status_code=400, detail=f"无效的模式，可选: {', '.join(SYSTEM_PROMPT_MODES)}")
    if not is_valid_paren(paren):
        raise HTTPException(status_code=400, detail=f"无效的括号描写选项，可选: {', '.join(PAREN_OPTIONS)}")
    if not is_valid_stage(stage):
        raise HTTPException(status_code=400, detail=f"无效的交往阶段，可选: {', '.join(PROMPT_STAGES)}")
    await ctx.db.set_setting(SETTING_KEY_MODE, mode)
    await ctx.db.set_setting(SETTING_KEY_PAREN, paren)
    await ctx.db.set_setting(SETTING_KEY_STAGE, stage)
    logger.info("[SYSTEM PROMPT] 模式=%s paren=%s stage=%s", mode, paren, stage)
    return {"status": "ok", "mode": mode, "paren": paren, "stage": stage}


@router.get("/api/expressions")
async def get_expressions():
    """返回可用的表情列表（单一数据源：backend/tools.py EXPRESSIONS）"""
    from backend.tools import EXPRESSIONS

    return {"expressions": EXPRESSIONS}


@router.get("/api/status")
async def status(
    ctx: AppContext = Depends(get_context),
):
    """服务状态"""
    return {
        "llm_loaded": ctx.llm is not None,
        "image_loaded": ctx.image is not None,
        "image_trigger_loaded": ctx.image_trigger is not None,
        "auto_image_enabled": ctx.image_trigger.auto_image_enabled if ctx.image_trigger else False,
        "llm_type": config.llm.type,
        "image_type": config.image.type,
        "tts_type": config.tts.type,
        "tts_loaded": ctx.tts is not None,
        # 是否已配置非空 API Key（LLM/Image/TTS 构造时不校验 Key，用于首启引导提示）
        "llm_configured": bool(getattr(config.llm, "api_key", "").strip()),
        "image_configured": bool(getattr(config.image, "api_key", "").strip()),
        "tts_configured": bool(getattr(config.tts, "api_key", "").strip()),
        # Where each section's effective api_key came from: builtin / user / none
        "llm_source": _source("llm"),
        "image_source": _source("image"),
        "tts_source": _source("tts"),
    }


def _source(section: str) -> str:
    from backend.preset import get_source

    return get_source(section)


@router.post("/api/diagnostics/check")
async def diagnostics_check(ctx: AppContext = Depends(get_context)):
    """Connection check for all three services (LLM / image / TTS).

    Each check returns {"ok": bool, "code": str, "hint": str}.
    LLM uses a short completion; TTS uses a short synthesis; image only
    fetches the model list (no expensive generation request).
    """
    return {
        "llm": await _check_llm(ctx),
        "image": await _check_image(),
        "tts": await _check_tts(ctx),
    }


async def _check_llm(ctx: AppContext) -> dict:
    if not ctx.llm:
        return {"ok": False, "code": "not_loaded", "hint": "LLM 未加载，请检查设置"}
    if not getattr(config.llm, "api_key", "").strip():
        return {"ok": False, "code": "not_configured", "hint": "对话接口未配置 API Key"}
    try:
        await asyncio.wait_for(
            ctx.llm.chat_complete([{"role": "user", "content": "hi"}], temperature=0.0),
            timeout=15.0,
        )
        return {"ok": True, "code": "", "hint": ""}
    except TimeoutError:
        return {"ok": False, "code": "timeout", "hint": "连接超时，请检查网络或接口地址"}
    except Exception as e:
        code, hint = _classify_error(e)
        return {"ok": False, "code": code, "hint": hint}


async def _check_image() -> dict:
    api_key = getattr(config.image, "api_key", "")
    if not api_key.strip():
        return {"ok": False, "code": "not_configured", "hint": "图片接口未配置 API Key"}
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            for url in _model_list_urls(config.image.base_url):
                resp = await client.get(url, headers=headers)
                status_code = resp.status_code
                if status_code == 200:
                    return {"ok": True, "code": "", "hint": ""}
                if status_code in (401, 403):
                    return {"ok": False, "code": "auth", "hint": "图片接口 Key 无效，请检查设置"}
                if status_code == 429:
                    return {"ok": False, "code": "rate_limit", "hint": "请求过于频繁，请稍后重试"}
                if status_code >= 500:
                    return {"ok": False, "code": "server", "hint": "图片服务端错误，请稍后重试"}
                # 其余状态（404 / 405 / 重定向…）只说明该地址没有模型列表，换下一个候选
    except httpx.ConnectError:
        return {"ok": False, "code": "network", "hint": "无法连接图片服务，请检查网络或地址"}
    except httpx.TimeoutException:
        return {"ok": False, "code": "timeout", "hint": "图片接口连接超时，请检查网络"}
    except Exception as e:
        code, hint = _classify_error(e)
        return {"ok": False, "code": code, "hint": hint}
    # 所有候选地址都没有模型列表：只能说明该服务未实现 /models（画图走
    # /images/generations），据此判定「服务异常」会误报，按未验证处理。
    return {"ok": True, "code": "unverified", "hint": ""}


def _model_list_urls(base_url: str) -> list[str]:
    """模型列表探测地址：先按生成请求实际使用的 base_url，再试 /v1 变体。

    与 /api/models/list 保持同一套地址约定（该接口同样会在 /v1 与裸地址间回退），
    否则两处对同一个可用服务会给出相反结论。
    """
    trimmed = base_url.rstrip("/")
    if trimmed.endswith("/v1"):
        candidates = [trimmed, trimmed[: -len("/v1")].rstrip("/")]
    else:
        candidates = [trimmed, f"{trimmed}/v1"]
    urls = [f"{base}/models" for base in candidates if base]
    return list(dict.fromkeys(urls))


async def _check_tts(ctx: AppContext) -> dict:
    if not ctx.tts:
        return {"ok": False, "code": "not_loaded", "hint": "TTS 未加载，请检查设置"}
    if not getattr(config.tts, "api_key", "").strip():
        # 本地 TTS（无 Key）与未启用语音的用户都不该在每次启动时被打扰
        return {"ok": False, "code": "not_configured", "hint": "语音接口未配置 API Key"}
    try:
        await asyncio.wait_for(ctx.tts.synthesize("你好"), timeout=15.0)
        return {"ok": True, "code": "", "hint": ""}
    except TimeoutError:
        return {"ok": False, "code": "timeout", "hint": "语音合成超时，请检查网络或接口地址"}
    except Exception as e:
        code, hint = _classify_error(e)
        return {"ok": False, "code": code, "hint": hint}


def _classify_error(e: Exception) -> tuple[str, str]:
    """Map an exception to a (code, hint) pair with actionable Chinese text."""
    status = getattr(e, "status_code", None) or getattr(e, "code", None)
    try:
        status_int = int(status) if status is not None else None
    except (TypeError, ValueError):
        status_int = None
    if status_int == 401:
        return "auth", "API Key 无效或已过期，请检查设置"
    if status_int == 403:
        return "forbidden", "访问被拒绝，请检查 API Key 权限"
    if status_int == 429:
        return "rate_limit", "请求过于频繁，请稍后重试"
    if status_int is not None and status_int >= 500:
        return "server", "服务端错误，请稍后重试"
    type_name = type(e).__name__
    if "Connection" in type_name or "Connect" in type_name:
        return "network", "无法连接服务，请检查网络或接口地址"
    if "Timeout" in type_name:
        return "timeout", "连接超时，请检查网络或接口地址"
    if "NotFound" in type_name:
        return "not_found", "模型或接口不存在，请检查模型名称"
    return "error", "请求失败，请检查配置"
