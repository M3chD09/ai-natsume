"""杂项路由 — TTS、历史、系统提示词模式、表情列表、服务状态"""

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
    }
