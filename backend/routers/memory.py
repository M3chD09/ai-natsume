"""长期记忆路由 — 记忆列表 / 增删改 / 清空 / 滚动摘要 / 导入导出"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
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


# ========== 导入导出（备份 / 迁移） ==========

# 导出文件格式版本：结构调整时递增，导入按版本分支处理
EXPORT_VERSION = 1


class ExportedMemory(BaseModel):
    content: str = Field(min_length=1, max_length=5000)
    kind: Literal["fact", "episode"] = "fact"
    importance: float = Field(default=0.5, ge=0.0, le=1.0)


class ImportMemoriesRequest(BaseModel):
    version: int = Field(default=EXPORT_VERSION, ge=1, le=EXPORT_VERSION)
    memories: list[ExportedMemory] = Field(default_factory=list, max_length=10000)


@router.get("/api/memories/export")
async def export_memories(
    ctx: AppContext = Depends(get_context),
):
    """导出全部记忆为 JSON（备份用，不含聊天记录与会话摘要）"""
    memory = require_memory(ctx)
    memories = await memory.list_memories(limit=10000)
    return JSONResponse(
        {
            "version": EXPORT_VERSION,
            "exported_at": datetime.now().isoformat(),
            "memories": [{"content": m.content, "kind": m.kind, "importance": m.importance} for m in memories],
        },
        headers={"Content-Disposition": "attachment; filename=ai-natsume-memories.json"},
    )


@router.post("/api/memories/import")
async def import_memories(
    req: ImportMemoriesRequest,
    ctx: AppContext = Depends(get_context),
):
    """导入记忆 JSON（remember 按 content 去重合并，不覆盖已有记忆的重要度）

    单条失败（如内容为空）跳过并计数，不中断整体导入。
    会话摘要不导入：属会话上下文，随对话自然重建。
    """
    memory = require_memory(ctx)
    imported = 0
    skipped = 0
    for m in req.memories:
        try:
            # prune=False：逐条 prune 是整表扫描，批量导入只在最后统一清理一次
            await memory.remember(m.content, m.kind, m.importance, prune=False)
            imported += 1
        except ValueError:
            skipped += 1
    await memory.prune()
    return {"status": "ok", "imported": imported, "skipped": skipped}
