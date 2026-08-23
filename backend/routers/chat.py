"""聊天路由 — POST /api/chat/stream（薄壳，业务逻辑在 chat_service.stream_chat）"""

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from backend.app_context import AppContext, get_context
from backend.chat_service import ChatRequest, sse_event, stream_chat

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/chat/stream")
async def chat_stream(
    req: ChatRequest,
    ctx: AppContext = Depends(get_context),
):
    """SSE 流式聊天（支持 Function Calling 自动发图）"""
    if not ctx.llm:
        # 以 SSE 格式返回错误，前端按 error 事件提示（比 JSONResponse(503) 友好）
        return StreamingResponse(
            sse_event("error", "LLM 未初始化，请先在设置页配置 API Key") + "data: [DONE]\n\n",
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    return StreamingResponse(
        stream_chat(ctx, message=req.message, request_id=req.request_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
