"""图片路由 — 自定义提示词画图、场景画图、场景列表、图片文件服务"""

import asyncio
import logging
import random

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from backend.app_context import AppContext, get_context, get_context_no_dep
from backend.chat_service import IMAGE_TIMEOUT
from backend.config import config
from backend.image import storage as img_storage
from backend.image.persist import save_image_and_record
from backend.image.trigger import PromptBuilder, load_image_prompts

logger = logging.getLogger(__name__)

router = APIRouter()


class ImageRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    negative_prompt: str = Field(default="", max_length=4000)


class SceneImageRequest(BaseModel):
    """场景画图请求"""

    scene_type: str = Field(default="", max_length=128)
    custom_prompt: str = Field(default="", max_length=4000)


@router.post("/api/image/generate")
async def generate_image(
    req: ImageRequest,
    ctx: AppContext = Depends(get_context),
):
    """图片生成 — 自定义提示词（用户输入文本，自动用 NovelAI 风格包裹）"""
    if not ctx.image:
        return JSONResponse({"error": "图片生成器未初始化"}, status_code=503)

    enhanced_prompt = PromptBuilder.build_from_text(req.prompt, ctx.image_base_prompt)
    result = await generate_image_or_500(ctx, enhanced_prompt, req.negative_prompt)

    image_path = await save_image_and_record(result, ctx, req.prompt, "🎨 给你拍了一张照片~")
    if image_path:
        result["image_path"] = image_path
    # 图片已持久化为本地文件，原始数据不再随响应传输（base64 可达数 MB）
    _strip_raw_image_data(result)

    return JSONResponse(result)


def _strip_raw_image_data(result: dict) -> None:
    """移除生成器返回的原始图片数据（base64 / 供应商 URL）。

    图片已持久化为本地文件并通过 /api/images/ 提供，原始数据不再随响应传输
    （base64 可达数 MB，供应商 URL 还可能回显内嵌凭据）。
    """
    result.pop("base64", None)
    result.pop("image_url", None)


async def generate_image_or_500(ctx: AppContext, prompt: str, negative: str = "") -> dict:
    """调用图片生成器，出错时统一抛出 HTTPException(500)"""
    # 提示词属用户内容，受 logging.llm_request 开关控制（关闭时不进日志）
    if config.logging.llm_request:
        logger.info("[IMAGE] prompt: %s", prompt)
        if negative:
            logger.info("[IMAGE] negative: %s", negative)
    # 调用方（路由端点）已确认 ctx.image 非空
    assert ctx.image is not None
    try:
        return await asyncio.wait_for(ctx.image.generate(prompt, negative), timeout=IMAGE_TIMEOUT)
    except TimeoutError:
        raise HTTPException(status_code=500, detail="图片生成超时") from None
    except Exception as e:
        logger.error("[IMAGE] 生成失败: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="图片生成失败，请检查配置后重试") from None


@router.get("/api/image/scenes")
async def get_image_scenes():
    """返回可用的画图场景列表（从 prompts 文件读取）"""
    ctx = get_context_no_dep()
    prompts = ctx.image_prompts if ctx else None
    if prompts is None:
        prompts = load_image_prompts(config.image.prompt_file)
    scenes = []
    for key, cfg in prompts.triggers.items():
        if cfg.enabled:
            desc = cfg.scene_part.split(",")[0] if cfg.scene_part else key
            scenes.append(
                {
                    "id": key,
                    "label": cfg.label or key,
                    "description": desc.strip(),
                }
            )
    return {"scenes": scenes}


@router.post("/api/image/generate/scene")
async def generate_scene_image(
    req: SceneImageRequest,
    ctx: AppContext = Depends(get_context),
):
    """场景画图 — 使用 prompts.yaml 中的模板构建提示词"""
    if not ctx.image:
        return JSONResponse({"error": "图片生成器未初始化"}, status_code=503)

    if not req.scene_type:
        if not req.custom_prompt:
            return JSONResponse({"error": "缺少场景描述"}, status_code=400)
        prompt = PromptBuilder.build_from_text(req.custom_prompt, ctx.image_base_prompt)
        result = await generate_image_or_500(ctx, prompt)
        image_path = await save_image_and_record(result, ctx, req.custom_prompt, "📸 拍了一张照片~")
        if image_path:
            result["image_path"] = image_path
        _strip_raw_image_data(result)
        return JSONResponse(result)

    prompts = ctx.image_prompts
    if prompts is None:
        prompts = load_image_prompts(config.image.prompt_file)
    scene_cfg = prompts.triggers.get(req.scene_type)
    if scene_cfg is None:
        return JSONResponse({"error": f"未知场景: {req.scene_type}"}, status_code=400)

    custom = req.custom_prompt
    if not custom and scene_cfg.variations:
        custom = random.choice(scene_cfg.variations)

    prompt, negative = PromptBuilder.build(scene_cfg, custom)
    result = await generate_image_or_500(ctx, prompt, negative)

    msg = f"📸 {scene_cfg.label or ''}拍了一张照片~"
    image_path = await save_image_and_record(result, ctx, custom, msg)
    if image_path:
        result["image_path"] = image_path
    _strip_raw_image_data(result)

    return JSONResponse(result)


@router.get("/api/images/{filename:path}")
async def get_image(filename: str):
    """提供已保存的聊天图片"""
    images_dir = img_storage.get_images_dir()
    filepath = (images_dir / filename).resolve()
    # 防止路径穿越：解析后的路径必须仍在图片目录内
    try:
        filepath.relative_to(images_dir.resolve())
    except ValueError:
        raise HTTPException(status_code=404, detail="图片不存在")
    if not filepath.is_file():
        raise HTTPException(status_code=404, detail="图片不存在")
    # 不显式指定 media_type：由文件名扩展名推断 Content-Type（png/jpg/webp/gif 均可）
    return FileResponse(filepath)
