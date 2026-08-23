"""图片持久化 — 生成结果保存到磁盘并记录到聊天历史"""

import asyncio

from backend.app_context import AppContext
from backend.image import storage as img_storage


async def persist_image(result: dict) -> str:
    """把图片生成结果持久化到磁盘

    base64 优先（无需二次下载）；无 base64 时从 image_url 下载保存；两者皆无返回空串。
    """
    if not result:
        return ""
    if result.get("base64"):
        return await asyncio.to_thread(img_storage.save_image_from_base64, result["base64"])
    if result.get("image_url"):
        return await img_storage.save_image_from_url(result["image_url"])
    return ""


async def save_image_and_record(result: dict, ctx: AppContext, user_prompt: str, ai_content: str) -> str:
    """保存图片并记录到聊天历史

    Returns:
        图片的相对路径
    """
    image_path = await persist_image(result)
    if image_path:
        # 两条消息一次提交
        await ctx.db.save_message("user", user_prompt, commit=False)
        await ctx.db.save_message("assistant", ai_content, image_path, commit=True)
    return image_path
