"""长期记忆路由 — 记忆列表 / 增删改 / 清空 / 滚动摘要"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.app_context import AppContext, get_context

router = APIRouter()


class MemoryCreateRequest(BaseModel):
    content: str = Field(min_length=1, max_length=5000)
    kind: Literal["fact", "episode"] = "fact"
    importance: float = Field(default=0.5, ge=0.0, le=1.0)


class MemoryUpdateRequest(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=5000)
    kind: Literal["fact", "episode"] | None = None
    importance: float | None = Field(default=None, ge=0.0, le=1.0)


def require_memory(ctx: AppContext):
    """记忆服务未初始化时抛出 503"""
    if not ctx.memory:
        raise HTTPException(status_code=503, detail="记忆服务未初始化")
    return ctx.memory


@router.get("/api/memories")
async def get_memories(
    limit: int = Query(100, ge=1, le=1000),
    ctx: AppContext = Depends(get_context),
):
    """获取长期记忆列表（按更新时间倒序）"""
    memory = require_memory(ctx)
    memories = await memory.list_memories(limit)
    return {"memories": [m.to_dict() for m in memories]}


@router.post("/api/memories")
async def create_memory(
    req: MemoryCreateRequest,
    ctx: AppContext = Depends(get_context),
):
    """手动新增一条记忆"""
    memory = require_memory(ctx)
    if not req.content.strip():
        raise HTTPException(status_code=400, detail="内容不能为空")
    saved = await memory.remember(req.content, req.kind, req.importance)
    return {"memory": saved.to_dict()}


@router.put("/api/memories/{memory_id}")
async def update_memory(
    memory_id: int,
    req: MemoryUpdateRequest,
    ctx: AppContext = Depends(get_context),
):
    """编辑一条记忆"""
    memory = require_memory(ctx)
    try:
        ok = await memory.update_memory(memory_id, req.content, req.kind, req.importance)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    if not ok:
        raise HTTPException(status_code=404, detail="记忆不存在")
    return {"status": "ok"}


@router.delete("/api/memories/{memory_id}")
async def delete_memory(
    memory_id: int,
    ctx: AppContext = Depends(get_context),
):
    """删除一条记忆"""
    memory = require_memory(ctx)
    ok = await memory.delete_memory(memory_id)
    if not ok:
        raise HTTPException(status_code=404, detail="记忆不存在")
    return {"status": "ok"}


@router.post("/api/memories/clear")
async def clear_memories(
    ctx: AppContext = Depends(get_context),
):
    """清空所有记忆（含会话摘要与提取游标）"""
    memory = require_memory(ctx)
    await memory.clear_memories()
    return {"status": "ok"}


@router.get("/api/memories/summary")
async def get_memory_summary(
    ctx: AppContext = Depends(get_context),
):
    """获取滚动会话摘要（只读）"""
    memory = require_memory(ctx)
    summary, covered = await memory.get_summary()
    return {"summary": summary, "covered_through_id": covered}


@router.post("/api/memories/summary/reset")
async def reset_memory_summary(
    ctx: AppContext = Depends(get_context),
):
    """重置会话摘要"""
    memory = require_memory(ctx)
    await memory.reset_summary()
    return {"status": "ok"}
