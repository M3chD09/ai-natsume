"""聊天流程单元测试

覆盖 chat_stream 各阶段的辅助函数。
目前聚焦 Phase 3（工具调用后重新生成文本）：验证 tools 正确透传给 chat_stream，
这是 Gemini 适配器在含 FunctionResponse 消息的轮次必需的（否则 API 拒绝）。
"""

import json
from types import SimpleNamespace

from backend.chat_service import ToolExecContext, phase1_stream, phase3_regenerate_text


class _FakeLLM:
    """捕获 chat_stream 收到的 tools / messages，并逐块返回文本"""

    def __init__(self, chunks: list[str]) -> None:
        self._chunks = chunks
        self.last_tools: list | None = None
        self.last_messages: list | None = None

    async def chat_stream(self, messages, personality="", tools=None):
        self.last_tools = tools
        self.last_messages = messages
        for c in self._chunks:
            yield c


async def test_phase3_passes_tools_to_chat_stream():
    fake = _FakeLLM(["你好", "呀"])
    ctx = SimpleNamespace(llm=fake)
    state = ToolExecContext()
    tools = [
        {"type": "function", "function": {"name": "some_tool", "parameters": {"type": "object"}}},
    ]
    tool_calls = [
        {"id": "call_1", "type": "function", "function": {"name": "some_tool", "arguments": {"scene_type": "park"}}},
    ]

    reply, events = await phase3_regenerate_text(
        ctx,
        [],
        tool_calls,
        state,
        first_pass_text="",
        personality_text="persona",
        tools=tools,
    )

    # tools 必须透传到 chat_stream（Google 适配器据此补函数声明）
    assert fake.last_tools == tools
    # 组装后的消息应包含 assistant tool_calls 与 tool 结果
    assert fake.last_messages is not None
    assert any(m["role"] == "assistant" and m.get("tool_calls") for m in fake.last_messages)
    assert any(m["role"] == "tool" for m in fake.last_messages)
    # 文本事件逐块产出
    assert reply == "你好呀"
    assert len(events) == 2
    assert 'data: {"type": "text"' in events[0]


async def test_phase3_skipped_when_first_pass_has_text():
    """Phase 3 仅在 first_pass 无文本时执行；有文本时直接原样返回"""
    fake = _FakeLLM([])
    ctx = SimpleNamespace(llm=fake)
    state = ToolExecContext()
    tool_calls = [
        {"id": "call_1", "type": "function", "function": {"name": "some_tool", "arguments": {}}},
    ]

    reply, events = await phase3_regenerate_text(
        ctx,
        [],
        tool_calls,
        state,
        first_pass_text="已经有文本了",
        personality_text="persona",
        tools=[{"type": "function", "function": {"name": "some_tool"}}],
    )

    assert reply == "已经有文本了"
    assert events == []
    assert fake.last_tools is None  # 未触发第二轮，不会调用 chat_stream


async def test_phase1_partial_stream_emits_error_without_fallback():
    """已流出部分文本时，RuntimeError 不能触发整段重放，且要显式告知前端中断。"""

    class _PartialRuntimeLLM:
        async def chat_stream_with_tools(self, messages, tools, personality=""):
            yield {"type": "text", "content": "第一句。"}
            raise RuntimeError("stream interrupted")

        async def chat_stream(self, messages, personality="", tools=None):
            raise AssertionError("fallback must not replay already streamed text")

    result: dict = {}
    events = []
    ctx = SimpleNamespace(llm=_PartialRuntimeLLM())
    async for event in phase1_stream(ctx, [], [], "persona", result):
        events.append(event)

    assert len(events) == 2
    payload = json.loads(events[0][len("data: ") :])
    assert payload["type"] == "text"
    assert payload["content"] == "第一句。"
    err = json.loads(events[1][len("data: ") :])
    assert err["type"] == "error"
    assert err["retryable"] is True
    assert result["text"] == "第一句。"
    assert result["interrupted"] is True


# ========== Phase 2：工具执行 ==========


def _make_ctx(memory=None, image_trigger=None, image=None):
    return SimpleNamespace(memory=memory, image_trigger=image_trigger, image=image)


async def test_phase2_unknown_tool_skipped():
    """未注册的工具名应跳过（不执行、不产生 SSE），但也不进缓存"""
    from backend.chat_service import ToolExecContext, phase2_execute_tools

    ctx = _make_ctx()
    state = ToolExecContext()
    tool_calls = [
        {"id": "call_x", "type": "function", "function": {"name": "no_such_tool", "arguments": {}}},
    ]

    events = await phase2_execute_tools(tool_calls, ctx, state)

    assert events == []
    assert "call_x" not in state.tool_results


async def test_phase2_set_expression_emits_event_and_caches_result():
    from backend.chat_service import ToolExecContext, phase2_execute_tools

    ctx = _make_ctx()
    state = ToolExecContext()
    tool_calls = [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "set_expression", "arguments": {"emotion": "giggling"}},
        },
    ]

    events = await phase2_execute_tools(tool_calls, ctx, state)

    # 表情事件 + handler 结果已按 tool_call_id 缓存
    assert len(events) == 1
    assert '"type": "expression"' in events[0]
    assert "giggling" in state.tool_results["call_1"]


async def test_phase2_result_cache_reused_by_build_tool_result_messages():
    """Phase 3 构建消息时应复用 Phase 2 的缓存，不重复执行 handler"""
    import json as _json

    from backend.chat_service import ToolExecContext, build_tool_result_messages, phase2_execute_tools

    calls = []

    async def fake_handler(args, ctx, state):
        calls.append(args)
        return _json.dumps({"status": "ok"})

    import backend.chat_service as cs

    cs.TOOL_HANDLERS["fake_tool"] = fake_handler
    try:
        tool_calls = [
            {"id": "c1", "type": "function", "function": {"name": "fake_tool", "arguments": {"n": 1}}},
        ]
        ctx = _make_ctx()
        state = ToolExecContext()

        await phase2_execute_tools(tool_calls, ctx, state)
        messages = await build_tool_result_messages(tool_calls, ctx, state)
        await build_tool_result_messages(tool_calls, ctx, state)  # 再次构建也不重复执行

        assert len(calls) == 1  # 只在 Phase 2 执行了一次
        assert messages[0]["role"] == "tool"
        assert messages[0]["tool_call_id"] == "c1"
    finally:
        del cs.TOOL_HANDLERS["fake_tool"]


# ========== classify_chat_error：错误分类矩阵 ==========


def test_classify_auth_error_not_retryable():
    from backend.chat_service import classify_chat_error

    msg, retryable = classify_chat_error(Exception("Error code: 401 - invalid api key"))
    assert "认证失败" in msg
    assert retryable is False


def test_classify_connection_error_retryable():
    import httpx

    from backend.chat_service import classify_chat_error

    msg, retryable = classify_chat_error(httpx.ConnectError("connection refused"))
    assert "无法连接" in msg
    assert retryable is True


def test_classify_timeout_error_retryable():
    import httpx

    from backend.chat_service import classify_chat_error

    msg, retryable = classify_chat_error(httpx.ReadTimeout("timed out"))
    assert "超时" in msg
    assert retryable is True


def test_classify_rate_limit_retryable():
    from backend.chat_service import classify_chat_error

    msg, retryable = classify_chat_error(Exception("429 Too Many Requests"))
    assert "频繁" in msg
    assert retryable is True


def test_classify_unknown_masks_provider_details():
    """未知异常只返回通用文案，不泄露供应商响应正文"""
    from backend.chat_service import classify_chat_error

    raw = "upstream secret: https://provider.example/internal?key=abc"
    msg, _ = classify_chat_error(Exception(raw))
    assert "provider.example" not in msg
    assert "key=abc" not in msg
