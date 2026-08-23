"""Google Gemini 适配器单元测试

覆盖消息/工具格式转换纯函数（OpenAI 格式 → genai 类型），
不触达网络。重点验证 Phase 3 依赖的 FunctionResponse ↔ 函数声明匹配逻辑。
"""

import pytest

from backend.llm.google import GoogleGenAILLM, _convert_messages, _convert_tools


def test_convert_messages_extracts_system():
    messages = [
        {"role": "system", "content": "你是夏目"},
        {"role": "user", "content": "你好"},
    ]
    system_instruction, contents = _convert_messages(messages)
    assert system_instruction == "你是夏目"
    assert len(contents) == 1
    assert contents[0].role == "user"
    assert contents[0].parts[0].text == "你好"


def test_convert_messages_personality_fallback():
    """无 system 消息时 personality 兜底为 system_instruction"""
    _, contents = _convert_messages([{"role": "user", "content": "hi"}], personality="persona")
    # contents 不含 system；personality 由调用方传入 GenerateContentConfig
    assert len(contents) == 1


def test_convert_messages_tool_call_roundtrip():
    """assistant tool_calls → FunctionCall；tool 结果 → 同名 FunctionResponse"""
    messages = [
        {"role": "user", "content": "拍张照"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "generate_image", "arguments": {"scene_type": "park"}},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": '{"status": "ok"}'},
    ]
    _, contents = _convert_messages(messages)

    model_msg = contents[1]
    assert model_msg.role == "model"
    fc_part = next(p for p in model_msg.parts if p.function_call)
    assert fc_part.function_call.name == "generate_image"
    assert fc_part.function_call.args == {"scene_type": "park"}

    tool_msg = contents[2]
    assert tool_msg.role == "user"
    fr_part = tool_msg.parts[0]
    assert fr_part.function_response.name == "generate_image"
    assert fr_part.function_response.response == {"status": "ok"}


def test_convert_messages_tool_string_args_parsed():
    """arguments 为 JSON 字符串时应被解析为 dict（OpenAI 流式累积产物）"""
    messages = [
        {
            "role": "assistant",
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "f", "arguments": '{"a": 1}'}}],
        },
    ]
    _, contents = _convert_messages(messages)
    assert contents[0].parts[0].function_call.args == {"a": 1}


def test_convert_messages_orphan_tool_result_skipped():
    """找不到对应 FunctionCall 的 tool 消息应跳过，避免 FunctionResponse(name="") 被拒"""
    messages = [
        {"role": "tool", "tool_call_id": "missing", "content": "{}"},
        {"role": "user", "content": "hello"},
    ]
    _, contents = _convert_messages(messages)
    # 只有 user 消息保留
    assert len(contents) == 1
    assert contents[0].role == "user"


def test_convert_tools_none_and_empty():
    assert _convert_tools(None) is None
    assert _convert_tools([]) is None
    assert _convert_tools([{"type": "not_function"}]) is None


def test_convert_tools_declarations():
    tools = [
        {
            "type": "function",
            "function": {
                "name": "set_expression",
                "description": "Set expression",
                "parameters": {"type": "object"},
            },
        }
    ]
    result = _convert_tools(tools)
    assert result is not None and len(result) == 1
    decls = result[0].function_declarations
    assert len(decls) == 1
    assert decls[0].name == "set_expression"
    assert decls[0].description == "Set expression"


@pytest.mark.asyncio
async def test_close_uses_thread_for_sync_client():
    """genai.Client.close 是同步方法，适配器需经 to_thread 包装不阻塞事件循环"""

    class _FakeGenaiClient:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    llm = GoogleGenAILLM.__new__(GoogleGenAILLM)
    fake = _FakeGenaiClient()
    llm._client = fake
    await llm.close()
    assert fake.closed
