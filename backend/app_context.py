"""应用上下文 — 持有所有服务实例，通过 FastAPI Depends 注入"""

import asyncio
from dataclasses import dataclass, field

from backend.database import Database
from backend.image.base import BaseImageGenerator
from backend.image.trigger import ImagePromptData, ImageTriggerManager
from backend.llm.base import BaseLLM
from backend.memory.protocol import MemoryServiceProtocol
from backend.tts.base import BaseTTS


@dataclass
class AppContext:
    """应用上下文 — 持有所有服务实例，通过 FastAPI Depends 注入"""

    db: Database = field(default_factory=Database)
    llm: BaseLLM | None = None
    image: BaseImageGenerator | None = None
    image_trigger: ImageTriggerManager | None = None
    image_base_prompt: str = ""  # 全局画图模板，从 prompts.yaml 加载
    image_prompts: ImagePromptData | None = None  # 缓存的画图提示词配置，避免每次请求重新解析 YAML
    tts: BaseTTS | None = None
    memory: MemoryServiceProtocol | None = None  # MemoryService，lifespan 中初始化
    memory_tasks: set[asyncio.Task] = field(default_factory=set)  # 正在运行的后台记忆提取任务
    recent_chat_request_ids: set[str] = field(default_factory=set)  # 防止前端重试重复保存用户消息
    chat_request_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_context: AppContext | None = None


def get_context() -> AppContext:
    """FastAPI Depends: 获取应用上下文"""
    if _context is None:
        raise RuntimeError("应用尚未初始化")
    return _context


def get_context_no_dep() -> AppContext | None:
    """获取应用上下文（不依赖 FastAPI，返回 None 表示未就绪）"""
    return _context


def set_context(ctx: AppContext | None) -> None:
    """设置全局应用上下文（lifespan 启动时调用）"""
    global _context
    _context = ctx
