"""聊天流水线 — 消息装配、4 阶段流式处理、工具调用、SSE 事件生成

路由层（routers/chat.py）只负责 HTTP 薄壳，这里承载实际业务逻辑与完整
stream_chat 生成器。
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import BaseModel, Field

from backend.app_context import AppContext
from backend.config import config
from backend.image.trigger import TriggerResult
from backend.tools import GENERATE_IMAGE_TOOL, REMEMBER_TOOL, SET_EXPRESSION_TOOL

logger = logging.getLogger(__name__)


# LLM 流式响应超时（秒）。与图片生成 phase4 的 120s 对齐，避免 LLM 服务挂起时
# SSE 连接长期无数据、前端一直停留在"正在输入"。
LLM_STREAM_TIMEOUT = 120.0

# 图片生成超时（秒）。前端 api.js/chat.js 的 IMAGE_TIMEOUT/STALL_TIMEOUT 与它联动。
IMAGE_TIMEOUT = 120.0

# 聊天历史注入条数（LLM 上下文窗口内的最近消息数）
HISTORY_LIMIT = 20


class ChatRequest(BaseModel):
    """聊天请求；使用 POST 避免把用户消息暴露在 URL/query 日志中"""

    message: str = Field(min_length=1, max_length=4000)
    request_id: str = Field(default="", max_length=128)


# ========== 工具注册表（Tool Registry） ==========
# 每个工具处理器接受 (args, ctx, shared_state) 并返回 tool_result JSON 字符串
# shared_state 用于在 Phase 2（执行）和 Phase 3（构建 tool result 消息）之间传递状态


@dataclass
class ToolExecContext:
    """工具执行上下文，在各个阶段之间共享状态"""

    trigger: TriggerResult | None = None
    tool_results: dict[str, Any] = field(default_factory=dict)  # 以 tool_call_id 为 key 缓存 handler 执行结果


ToolHandler = Callable[[dict[str, Any], AppContext, ToolExecContext], str | Any]


async def call_tool_handler(
    handler: ToolHandler,
    args: dict[str, Any],
    ctx: AppContext,
    state: ToolExecContext,
) -> str:
    """调用工具 handler，兼容同步/异步实现，返回 tool_result JSON 字符串"""
    result = handler(args, ctx, state)
    if asyncio.iscoroutine(result):
        result = await result
    return result


def handle_set_expression(args: dict, ctx: AppContext, state: ToolExecContext) -> str:
    """处理 set_expression 工具调用"""
    emotion = args.get("emotion", "")
    if emotion:
        logger.info("[CHAT TOOL] set_expression -> %s", emotion)
    return json.dumps({"status": "ok", "emotion": emotion})


def handle_generate_image(args: dict, ctx: AppContext, state: ToolExecContext) -> str:
    """处理 generate_image 工具调用；每轮最多预留一张图"""
    if state.trigger is not None:
        return json.dumps({"status": "skipped", "reason": "one image per turn"})
    trigger = (
        ctx.image_trigger.trigger_from_tool_call(
            scene_type=args.get("scene_type", ""),
            custom_prompt=args.get("custom_prompt", ""),
        )
        if ctx.image_trigger
        else None
    )
    state.trigger = trigger
    # 场景/提示词属用户内容，受 logging.llm_request 开关控制（关闭时只记工具名）
    if config.logging.llm_request:
        if trigger:
            logger.info(
                "[CHAT TOOL] generate_image triggered: scene=%s | custom=%s",
                args.get("scene_type", ""),
                args.get("custom_prompt", ""),
            )
        else:
            logger.info(
                "[CHAT TOOL] generate_image blocked: scene=%s | custom=%s",
                args.get("scene_type", ""),
                args.get("custom_prompt", ""),
            )
    return json.dumps({"status": "ok", "triggered": trigger is not None})


async def handle_remember(args: dict, ctx: AppContext, state: ToolExecContext) -> str:
    """处理 remember 工具调用 — 写入一条长期记忆"""
    if not ctx.memory or not ctx.memory.enabled:
        return json.dumps({"status": "disabled"})
    content = str(args.get("content", "")).strip()
    if not content:
        return json.dumps({"status": "error", "message": "content is required"})
    kind = args.get("kind", "fact")
    importance = args.get("importance", 0.5)
    await ctx.memory.remember(content, kind, importance)
    # 记忆内容属用户私密信息，受 logging.llm_request 开关控制（关闭时只记类型与长度）
    if config.logging.llm_request:
        logger.info("[CHAT TOOL] remember -> kind=%s | %s", kind, content)
    else:
        logger.info("[CHAT TOOL] remember -> kind=%s | len=%d", kind, len(content))
    return json.dumps({"status": "ok", "saved": content})


TOOL_HANDLERS: dict[str, ToolHandler] = {
    "set_expression": handle_set_expression,
    "generate_image": handle_generate_image,
    "remember": handle_remember,
}


# ========== SSE 事件辅助函数 ==========


def sse_event(event_type: str, content: Any, **extra: Any) -> str:
    """构建 SSE 事件字符串（可附带额外字段，如 error 事件的 retryable）"""
    payload = {"type": event_type, "content": content, **extra}
    return f"data: {json.dumps(payload)}\n\n"


def accumulate_text_chunk(chunk: str, full_reply: str) -> tuple[str, str | None]:
    """累加一段流式文本：首块去除前导空白；空块不产生 SSE 事件

    Returns:
        (累加后的完整文本, 该块的 SSE 事件字符串或 None)
    """
    if not full_reply:
        chunk = chunk.lstrip()
    full_reply += chunk
    return full_reply, (sse_event("text", chunk) if chunk else None)


def classify_chat_error(e: Exception) -> tuple[str, bool]:
    """将聊天流异常分类为不泄露供应商详情的中文提示

    Returns:
        (提示文案, 是否可重试)
    """
    err_lower = str(e).lower()
    if any(token in err_lower for token in ("401", "authentication", "unauthorized", "invalid api key", "api key")):
        return "对话服务认证失败，请检查 API Key 配置", False
    if isinstance(e, httpx.ConnectError) or "connecterror" in err_lower or "connection" in err_lower:
        return "对话出错: 无法连接到模型服务，请检查 base_url 与网络", True
    if isinstance(e, (httpx.TimeoutException, TimeoutError)) or "timed out" in err_lower or "timeout" in err_lower:
        return "对话出错: 请求超时，请稍后重试", True
    if "429" in err_lower or "rate limit" in err_lower or "too many requests" in err_lower:
        return "对话出错: 请求过于频繁，请稍后再试", True
    return "对话服务暂时不可用，请稍后重试", False


# ========== 聊天流辅助函数 ==========


def build_messages(
    personality_text: str,
    summary_text: str,
    history: list[dict[str, str]],
    message: str,
) -> list[dict[str, str]]:
    """构建发送给 LLM 的消息列表（人格 + 会话摘要合并为单条 system 消息）"""
    messages = []
    system_parts = []
    if personality_text:
        system_parts.append(personality_text)
    if summary_text:
        system_parts.append(summary_text)
    if system_parts:
        messages.append({"role": "system", "content": "\n\n".join(system_parts)})
    for h in history:
        messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": message})
    return messages


def build_tools(ctx: AppContext) -> list[dict]:
    """构建工具列表：表情工具始终可用；记忆服务启用时加 remember 工具；
    图片工具仅在自动发图开启且图片生成器可用时传入"""
    tools = [SET_EXPRESSION_TOOL]
    if ctx.memory and ctx.memory.enabled:
        tools.append(REMEMBER_TOOL)
    if ctx.image_trigger and ctx.image and ctx.image_trigger.auto_image_enabled:
        tools.append(GENERATE_IMAGE_TOOL)
    return tools


async def with_timeout[T](aiter: AsyncIterator[T]) -> AsyncIterator[T]:
    """为 async 生成器迭代包一层整体超时。

    对每次 __anext__ 单独 wait_for 即可实现"流式期间任一 chunk 间隔超时即中止"，
    比整体 wait_for 更贴合流式语义（长回复允许持续吐字，但停顿超时会中止）。
    """
    while True:
        try:
            yield await asyncio.wait_for(aiter.__anext__(), timeout=LLM_STREAM_TIMEOUT)
        except StopAsyncIteration:
            return


async def phase1_stream(
    ctx: AppContext,
    messages: list[dict[str, str]],
    tools: list[dict],
    personality_text: str,
    result: dict,
) -> AsyncIterator[str]:
    """Phase 1：流式对话，收集文本和工具调用（直接 yield SSE 事件，不缓冲）

    通过 result dict 返回 first_pass_text 和 tool_calls 给调用方。
    """
    first_pass_text = ""
    tool_calls = []
    # 调用方（chat_stream 路由）已确认 ctx.llm 非空，此处收窄类型供 mypy 使用
    assert ctx.llm is not None

    try:
        async for event in with_timeout(ctx.llm.chat_stream_with_tools(messages, tools, personality_text)):
            if event["type"] == "text":
                chunk = event["content"]
                if not first_pass_text:
                    chunk = chunk.lstrip()
                first_pass_text += chunk
                if chunk:
                    yield sse_event("text", chunk)
            elif event["type"] == "tool_call":
                tool_calls.append(event["tool_call"])
    except RuntimeError as e:
        if first_pass_text:
            logger.warning("流式调用在已有输出后失败，保留部分文本并跳过回退: %s", type(e).__name__)
            # 不再回退重放（前端已显示部分文本），改为显式告知中断；
            # 路由据此跳过后续阶段与存库，前端按可重试错误行收尾
            result["interrupted"] = True
            yield sse_event("error", "回复中断，请重试", retryable=True)
        else:
            logger.warning("流式调用失败，回退到非流式模式: %s", type(e).__name__)
            async for chunk in with_timeout(ctx.llm.chat_stream(messages, personality_text)):
                first_pass_text, evt = accumulate_text_chunk(chunk, first_pass_text)
                if evt:
                    yield evt
            logger.info("[CHAT] fallback_done: len=%d", len(first_pass_text))

    result["text"] = first_pass_text
    result["tool_calls"] = tool_calls


async def phase2_execute_tools(
    tool_calls: list[dict],
    ctx: AppContext,
    state: ToolExecContext,
) -> list[str]:
    """Phase 2：执行工具调用，生成 SSE 事件

    Returns:
        SSE 事件列表
    """
    sse_events: list[str] = []

    for tc in tool_calls:
        fn_name = tc["function"]["name"]
        args = tc["function"]["arguments"]
        # 工具参数（如 remember 的记忆内容、generate_image 的提示词）属用户内容，
        # 受 logging.llm_request 开关控制（关闭时只记工具名）
        if config.logging.llm_request:
            logger.info(
                "[CHAT TOOL] name=%s | args=%s",
                fn_name,
                json.dumps(args, ensure_ascii=False),
            )
        else:
            logger.info("[CHAT TOOL] name=%s", fn_name)

        handler = TOOL_HANDLERS.get(fn_name)
        if handler is None:
            logger.warning("[CHAT TOOL] 未知工具: %s", fn_name)
            continue

        # 调用 handler 获取结果并缓存（以 tool_call_id 为 key），Phase 3 复用，避免重复执行
        state.tool_results[tc["id"]] = await call_tool_handler(handler, args, ctx, state)

        # 生成 SSE 事件
        if fn_name == "set_expression" and isinstance(args, dict):
            emotion = args.get("emotion", "")
            if emotion:
                sse_events.append(sse_event("expression", emotion))

    return sse_events


async def build_tool_result_messages(
    tool_calls: list[dict],
    ctx: AppContext,
    state: ToolExecContext,
) -> list[dict[str, str]]:
    """构建 Phase 3 所需的 tool result 消息列表"""
    messages = []
    for tc in tool_calls:
        fn_name = tc["function"]["name"]
        args = tc["function"]["arguments"]
        handler = TOOL_HANDLERS.get(fn_name)
        if handler:
            # 优先使用 Phase 2 中缓存的执行结果（按 tool_call_id），避免重复调用
            result = state.tool_results.get(tc["id"])
            if result is None:
                result = await call_tool_handler(handler, args, ctx, state)
        else:
            result = json.dumps({"status": "ok"})
        messages.append(
            {
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": result,
            }
        )
    return messages


async def phase3_regenerate_text(
    ctx: AppContext,
    messages: list[dict[str, Any]],
    tool_calls: list[dict],
    state: ToolExecContext,
    first_pass_text: str,
    personality_text: str,
    tools: list[dict],
) -> tuple[str, list[str]]:
    """Phase 3：如果工具调用后没有有效文本，重新生成文本

    Args:
        tools: 本轮的完整工具定义。透传给 chat_stream（Google 适配器需要
               FunctionResponse 有对应函数声明，否则 API 拒绝）

    Returns:
        (full_reply, sse_events)
    """
    sse_events: list[str] = []

    # 两种情况跳过 Phase 3：1. 没有 tool_calls（无需再生） 2. first_pass 有文本（工具调用是补充，不是替代）
    if not tool_calls or first_pass_text.strip():
        return first_pass_text, sse_events

    # 构建 assistant 消息（含 tool_calls）
    assistant_msg: dict[str, Any] = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": tc["id"],
                "type": "function",
                "function": {
                    "name": tc["function"]["name"],
                    "arguments": json.dumps(tc["function"]["arguments"], ensure_ascii=False),
                },
            }
            for tc in tool_calls
        ],
    }
    messages.append(assistant_msg)

    # 添加 tool 执行结果
    tool_result_msgs = await build_tool_result_messages(tool_calls, ctx, state)
    messages.extend(tool_result_msgs)

    logger.info(
        "[CHAT] second_pass: tool_calls=%d | first_pass_len=%d",
        len(tool_calls),
        len(first_pass_text),
    )

    # 调用方（chat_stream 路由）已确认 ctx.llm 非空
    assert ctx.llm is not None
    # 第二轮生成（带 tools 声明，Google 适配器需要 FunctionResponse 有对应声明）
    full_reply = ""
    async for chunk in with_timeout(ctx.llm.chat_stream(messages, personality_text, tools=tools)):
        full_reply, event = accumulate_text_chunk(chunk, full_reply)
        if event:
            sse_events.append(event)

    return full_reply, sse_events


async def phase4_generate_image(
    ctx: AppContext,
    trigger: TriggerResult | None,
) -> tuple[str, list[str]]:
    """Phase 4：如果触发了图片生成，生成图片

    Note: image_pending SSE 事件需在调用此函数前 yield，以确保前端实时收到提示。

    Returns:
        (image_path, sse_events) — 包含 image 或 image_error 事件
    """
    from backend.image.persist import persist_image

    sse_events: list[str] = []
    image_path = ""

    def release_trigger() -> None:
        if ctx.image_trigger:
            release = getattr(ctx.image_trigger, "record_trigger_failed", None)
            if release:
                release()

    if not trigger or not ctx.image:
        # 生成器不可用时释放预留，避免该轮占用的触发额度永久丢失
        if trigger:
            release_trigger()
        return image_path, sse_events

    # 走到这里说明 trigger 非空，触发管理器必已就绪
    assert ctx.image_trigger is not None
    assert ctx.image is not None
    try:
        prompt, negative_prompt = await ctx.image_trigger.build_prompt(trigger)
    except Exception as e:
        release_trigger()
        logger.error("[IMAGE] 构建提示词失败: %s", type(e).__name__)
        return image_path, [sse_event("image_error", "图片提示词构建失败")]

    try:
        # 提示词属用户内容，受 logging.llm_request 开关控制（关闭时不进日志）
        if config.logging.llm_request:
            logger.info("[IMAGE] prompt: %s", prompt)
            if negative_prompt:
                logger.info("[IMAGE] negative: %s", negative_prompt)
        result = await asyncio.wait_for(
            ctx.image.generate(prompt, negative_prompt),
            timeout=IMAGE_TIMEOUT,
        )
        if result and (result.get("base64") or result.get("image_url")):
            image_path = await persist_image(result)
            if not image_path:
                release_trigger()
                sse_events.append(sse_event("image_error", "图片保存失败"))
                return image_path, sse_events
            # 只有成功保存本地文件后才记录触发次数；不向浏览器暴露供应商原始 URL。
            ctx.image_trigger.record_trigger()
            event_data = {"type": "image", "content": {"image_path": image_path}}
            sse_events.append(f"data: {json.dumps(event_data)}\n\n")
        else:
            release_trigger()
            sse_events.append(sse_event("image_error", "图片生成返回为空"))
    except TimeoutError:
        release_trigger()
        sse_events.append(sse_event("image_error", "图片生成超时"))
    except Exception as e:
        release_trigger()
        logger.error("[IMAGE] 生成失败: %s", type(e).__name__)
        if config.logging.llm_request:
            log_image_error_detail(e)
        # 只把通用文案发给客户端；服务商异常详情（可能回显请求/URL）留在服务端日志
        sse_events.append(sse_event("image_error", "图片生成失败，请稍后重试"))

    return image_path, sse_events


def log_image_error_detail(e: Exception) -> None:
    """记录图片生成错误的详细信息"""
    if isinstance(e, httpx.HTTPStatusError):
        try:
            resp_body = e.response.json()
            logger.error("[IMAGE] API 响应: status=%d | body=%s", e.response.status_code, resp_body)
        except Exception:
            logger.error("[IMAGE] API 响应: status=%d | text=%s", e.response.status_code, e.response.text)
    elif hasattr(e, "response") and hasattr(e.response, "status_code"):
        try:
            body = e.response.json()
            logger.error("[IMAGE] API 响应: status=%d | body=%s", e.response.status_code, body)
        except Exception:
            logger.error(
                "[IMAGE] API 响应: status=%d | text=%s", e.response.status_code, getattr(e.response, "text", "")
            )


def fix_empty_reply(full_reply: str, has_trigger: bool, image_ok: bool = False) -> str:
    """修复空回复：LLM 可能只返回 tool_calls 没有 text

    图片生成失败时不能回"拍好了"文案，避免谎报 + 空耗发图机会。
    """
    if not full_reply.strip() and has_trigger:
        if image_ok:
            return "给你拍了张照片~ 📸"
        return "照片没拍成，稍后再试哦"
    elif not full_reply.strip():
        return "嗯…"
    return full_reply


async def save_reply(ctx: AppContext, full_reply: str, image_path: str, has_trigger: bool) -> None:
    """保存 AI 回复到数据库，更新冷却计数"""
    logger.info(
        "[CHAT] save_reply: len=%d | image=%s | trigger=%s",
        len(full_reply),
        image_path or "none",
        has_trigger,
    )
    await ctx.db.save_message("assistant", full_reply, image_path)

    # 记录对话轮次，用于冷却计数
    if ctx.image_trigger:
        ctx.image_trigger.record_message()


async def rollback_turn(ctx: AppContext, mark_id: int) -> None:
    """回滚本轮已落库的消息（user + 可能已保存的 assistant），独立 task 中运行"""
    try:
        rolled = await ctx.db.delete_messages_after(mark_id)
        if rolled:
            logger.info("[CHAT] 客户端中止，回滚本轮消息 %d 条 (id>%d)", rolled, mark_id)
    except Exception as e:
        logger.error("[CHAT] 回滚失败: %s", type(e).__name__)


# ========== 完整聊天流生成器 ==========


async def stream_chat(
    ctx: AppContext,
    *,
    message: str,
    request_id: str,
) -> AsyncIterator[str]:
    """完整的 SSE 聊天流生成器：request_id 去重 + 4 阶段流水线 + 错误掩码

    由 routers/chat.py 的 POST /api/chat/stream 端点包装进 StreamingResponse。
    """
    from backend.prompts import get_active_personality

    personality = await get_active_personality(ctx)
    # 注入长期记忆（核心记忆 + 与当前消息相关的记忆）与滚动会话摘要
    personality_text = await ctx.memory.build_context(personality or "", message) if ctx.memory else (personality or "")
    summary_text = await ctx.memory.get_summary_text() if ctx.memory else ""
    history = await ctx.db.get_history(limit=HISTORY_LIMIT)
    request_id = request_id.strip()
    async with ctx.chat_request_lock:
        is_retry = bool(request_id and request_id in ctx.recent_chat_request_ids)
        if not is_retry:
            # 立即提交用户消息：流中途报错时该消息也不丢失；重试通过 request_id 去重。
            mark_id = await ctx.db.max_message_id()
            await ctx.db.save_message("user", message)
            if request_id:
                if len(ctx.recent_chat_request_ids) >= 1000:
                    ctx.recent_chat_request_ids.clear()
                ctx.recent_chat_request_ids.add(request_id)
    # 重试沿用同一个 request_id：历史中已有第一次保存的用户消息，构造上下文时移除它，
    # 避免 LLM 看到重复的 user turn。
    if is_retry and history and history[-1].get("role") == "user" and history[-1].get("content") == message:
        history = history[:-1]

    full_reply = ""
    image_path = ""
    state = ToolExecContext()
    # 本轮落库起点（user 消息保存前的最大 id）：客户端中止时据此回滚本轮消息
    mark_id: int | None = None
    try:
        messages = build_messages(personality_text, summary_text, history, message)
        tools = build_tools(ctx)

        # 用户消息属隐私内容，受 logging.llm_request 开关控制（关闭时只记消息长度）
        if config.logging.llm_request:
            logger.info(
                "[CHAT] user_msg=%s | history=%d | personality=%d | auto_image=%s | tools=%d",
                message[:100],
                len(history),
                len(personality_text or ""),
                ctx.image_trigger is not None and ctx.image_trigger.auto_image_enabled,
                len(tools),
            )
        else:
            logger.info(
                "[CHAT] user_msg_len=%d | history=%d | personality=%d | auto_image=%s | tools=%d",
                len(message),
                len(history),
                len(personality_text or ""),
                ctx.image_trigger is not None and ctx.image_trigger.auto_image_enabled,
                len(tools),
            )

        # ----- Phase 1: 流式对话，收集文本和工具调用 -----
        phase1_result: dict[str, Any] = {}
        async for event in phase1_stream(ctx, messages, tools, personality_text, phase1_result):
            yield event
        first_pass_text = phase1_result.get("text", "")
        tool_calls = phase1_result.get("tool_calls", [])

        if phase1_result.get("interrupted"):
            # 已有部分文本的流中断：不发 done、不存库（与其他错误路径一致），
            # 避免截断回复被持久化成"完整回复"；重试复用同一 request_id 去重。
            return

        # ----- Phase 2: 执行工具 -----
        phase2_events = await phase2_execute_tools(tool_calls, ctx, state)
        for event in phase2_events:
            yield event

        # ----- Phase 3: 如果工具调用后没有有效文本，重新生成 -----
        full_reply, phase3_events = await phase3_regenerate_text(
            ctx,
            messages,
            tool_calls,
            state,
            first_pass_text,
            personality_text,
            tools,
        )
        for event in phase3_events:
            yield event

        # ----- Phase 4: 生成图片（如果触发了） -----
        # 先 yield image_pending 事件，让前端实时显示"正在拍照"
        if state.trigger and ctx.image:
            yield sse_event("image_pending", "")
        image_path, phase4_events = await phase4_generate_image(ctx, state.trigger)
        for event in phase4_events:
            yield event

        # ----- 修复空回复 -----
        full_reply = fix_empty_reply(full_reply, state.trigger is not None, bool(image_path))

        # ----- 保存回复 -----
        await save_reply(ctx, full_reply, image_path, state.trigger is not None)

        # ----- 后台记忆提取（周期批量 + 滚动摘要，不阻塞 SSE）-----
        if ctx.memory:
            task = asyncio.create_task(ctx.memory.maybe_extract())
            # 保留引用直到任务完成，避免服务关闭时出现 pending task 销毁警告
            ctx.memory_tasks.add(task)
            task.add_done_callback(ctx.memory_tasks.discard)

        # ----- 发送完成信号 -----
        yield sse_event("done", full_reply)

    except asyncio.CancelledError:
        # 客户端断开（如前端"停止并撤回"）：starlette 在生成器下一个 await 点注入取消。
        # 此时 user 消息已入库、save_reply 可能刚执行完——不回滚会留下与被撤回轮
        # 不配对的孤儿回复。CancelledError 继承 BaseException，必须显式捕获。
        # 注意：取消发生在 anyio cancel scope 内，scope 保持在取消态直到退出，
        # 此处直接 await 会再次被取消，回滚须放到独立 task 中执行。
        if mark_id is not None:
            task = asyncio.create_task(rollback_turn(ctx, mark_id))
            # 挂到 AppContext 现有后台任务集合，防 GC 并在关停时统一取消
            ctx.memory_tasks.add(task)
            task.add_done_callback(ctx.memory_tasks.discard)
        raise
    except TimeoutError:
        if state.trigger and ctx.image_trigger:
            release = getattr(ctx.image_trigger, "record_trigger_failed", None)
            if release:
                release()
        logger.warning("[CHAT] stream timed out after %.0fs", LLM_STREAM_TIMEOUT)
        yield sse_event("error", "回复超时，请重试", retryable=True)
    except Exception as e:
        if state.trigger and ctx.image_trigger:
            release = getattr(ctx.image_trigger, "record_trigger_failed", None)
            if release:
                release()
        logger.error("Chat stream error: %s", type(e).__name__)
        err_msg, retryable = classify_chat_error(e)
        yield sse_event("error", err_msg, retryable=retryable)
    finally:
        yield "data: [DONE]\n\n"
