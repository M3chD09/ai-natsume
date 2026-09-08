"""FastAPI 后端主入口 — 应用组装层

负责创建 FastAPI 应用、挂载中间件、include 各 APIRouter、生命周期管理、
静态文件挂载与 uvicorn 入口。业务逻辑按领域拆分至各子模块。
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.app_context import (
    AppContext,
    get_context,  # noqa: F401 — re-export：测试经 backend.main 引用同一对象
    get_context_no_dep,  # noqa: F401 — re-export
    set_context,
)
from backend.chat_service import ChatRequest  # noqa: F401 — re-export：测试经 backend.main 引用
from backend.config import config
from backend.image import storage as img_storage
from backend.prompts import read_prompt_file
from backend.routers.chat import router as chat_router
from backend.routers.image import router as image_router
from backend.routers.memory import router as memory_router
from backend.routers.misc import router as misc_router
from backend.routers.settings import router as settings_router
from backend.security import protect_remote_requests, requires_auth

logger = logging.getLogger(__name__)


# ========== FastAPI 应用 ==========


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理（替代废弃的 @app.on_event）"""
    if requires_auth() and not config.server.auth_token.strip():
        raise RuntimeError("server.host 非 loopback 时必须配置 server.auth_token")

    mount_static()

    ctx = AppContext()
    set_context(ctx)

    await init_preset()

    await ctx.db.init()
    await init_llm(ctx)
    await init_image_generator(ctx)
    await init_image_trigger(ctx)
    await init_tts(ctx)
    await init_memory(ctx)

    print(f"服务启动完成: http://{config.server.host}:{config.server.port}")

    yield  # 应用在此运行

    # shutdown
    # 先取消并等待后台记忆提取任务，避免 db.close() 后任务使用已关闭的连接
    if ctx and ctx.memory_tasks:
        for t in list(ctx.memory_tasks):
            t.cancel()
        await asyncio.gather(*ctx.memory_tasks, return_exceptions=True)
    if ctx and ctx.db:
        await ctx.db.close()
    await img_storage.close_client()


app = FastAPI(title="AI Natsume", lifespan=lifespan)

# 统一认证 + CSRF 防护（实现位于 backend/security.py，独立函数便于测试直接调用）
app.middleware("http")(protect_remote_requests)

app.include_router(chat_router)
app.include_router(image_router)
app.include_router(settings_router)
app.include_router(memory_router)
app.include_router(misc_router)


# ========== 静态文件 ==========

_static_mounted = False  # 防止多次 lifespan / 热加载下重复 mount "/"


def mount_static():
    """挂载前端静态文件（只挂载一次，防止多次 lifespan / 热加载重复 mount）"""
    global _static_mounted
    if _static_mounted:
        return
    static_path = os.path.abspath(config.server.static_dir)
    if os.path.exists(static_path):
        app.mount("/", StaticFiles(directory=static_path, html=True), name="static")
    _static_mounted = True


# ========== 启动初始化辅助函数 ==========


async def init_preset() -> None:
    """Fetch remote preset (shared service endpoints + keys) and fill empty config fields."""
    try:
        from backend.preset import apply_preset_to_config, fetch_preset

        await fetch_preset()
        apply_preset_to_config()
    except Exception as e:
        logger.warning("Preset 初始化失败: %s", type(e).__name__)


async def init_llm(ctx: AppContext) -> None:
    """初始化 LLM"""
    try:
        from backend.services import rebuild_llm

        rebuild_llm(ctx)
        print(f"[LLM] 已加载: {config.llm.model_name} via {config.llm.base_url}")
    except Exception as e:
        print(f"[LLM] 加载失败: {e}")


async def init_image_generator(ctx: AppContext) -> None:
    """初始化图片生成器"""
    try:
        from backend.services import rebuild_image

        rebuild_image(ctx)
        if ctx.image:
            print(f"[Image] 已加载: {config.image.type}")
        else:
            print(f"[Image] 不支持的图片生成器类型: {config.image.type}")
    except Exception as e:
        print(f"[Image] 加载失败: {e}")


async def init_image_trigger(ctx: AppContext) -> None:
    """初始化图片触发管理器，动态更新工具描述"""
    try:
        from backend.services import rebuild_image_trigger

        ctx.image_base_prompt, ctx.image_prompts = rebuild_image_trigger(ctx, update_tool=True)
        if ctx.image_trigger:
            print("[Trigger] 图片触发管理器已初始化")
        else:
            print("[Trigger] 自动发图已禁用")
    except Exception as e:
        print(f"[Trigger] 触发管理器初始化失败: {e}")
        ctx.image_trigger = None


async def init_tts(ctx: AppContext) -> None:
    """初始化 TTS"""
    try:
        from backend.services import rebuild_tts

        rebuild_tts(ctx)
        print(f"[TTS] 已加载: {config.tts.type}")
    except Exception as e:
        print(f"[TTS] 加载失败: {e}")


async def init_memory(ctx: AppContext) -> None:
    """初始化记忆服务（建表 + 挂载 MemoryService）"""
    try:
        from backend.memory import create_memory_service

        service = create_memory_service(ctx, read_prompt_file)
        await service.init()
        ctx.memory = service
        print(f"[Memory] 已加载: retrieval={config.memory.retrieval} | enabled={config.memory.enabled}")
    except Exception as e:
        print(f"[Memory] 加载失败: {e}")
        ctx.memory = None


# ========== 入口 ==========


def run():
    """启动服务"""
    uvicorn.run(
        app,
        host=config.server.host,
        port=config.server.port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    run()
