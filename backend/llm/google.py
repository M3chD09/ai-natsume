"""Google Gemini API 适配器（基于 google-genai SDK）

支持: Gemini 2.0 Flash / Gemini 2.5 Pro 等
使用 Google AI Studio API Key (https://aistudio.google.com/apikey)
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any, cast

from google import genai
from google.genai import types as genai_types

from backend.config import config as app_config
from backend.llm.base import BaseLLM, LLMStreamEvent
from backend.llm.tracker import LLMTracker

logger = logging.getLogger(__name__)


def _convert_messages(
    messages: list[dict[str, Any]],
    personality: str = "",
) -> tuple[str | None, list[genai_types.Content]]:
    """OpenAI 格式消息 → Google system_instruction + contents

    Args:
        messages: OpenAI 格式的消息列表
        personality: 个性设定文本（兜底 system_instruction）

    Returns:
        (system_instruction, contents)
    """
    system_instruction = None
    contents: list[genai_types.Content] = []
    tool_call_map: dict[str, str] = {}

    for msg in messages:
        role = msg["role"]

        if role == "system":
            system_instruction = msg["content"]
            continue

        if role == "assistant":
            g_role = "model"
            parts: list[genai_types.Part] = []
            if msg.get("content"):
                parts.append(genai_types.Part(text=msg["content"]))
            for tc in msg.get("tool_calls", []):
                fn_name = tc["function"]["name"]
                tool_call_map[tc["id"]] = fn_name
                args = tc["function"].get("arguments", {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except (json.JSONDecodeError, TypeError):
                        args = {}
                parts.append(
                    genai_types.Part(
                        function_call=genai_types.FunctionCall(
                            id=tc["id"],
                            name=fn_name,
                            args=args,
                        )
                    )
                )

        elif role == "tool":
            g_role = "user"
            fn_name = tool_call_map.get(msg["tool_call_id"], "")
            if not fn_name:
                # 找不到对应的函数声明时跳过，避免 FunctionResponse(name="") 被 Google API 拒绝
                continue
            response = msg["content"]
            if isinstance(response, str):
                try:
                    response = json.loads(response)
                except (json.JSONDecodeError, TypeError):
                    response = {"result": response}
            parts = [
                genai_types.Part(
                    function_response=genai_types.FunctionResponse(
                        name=fn_name,
                        response=response,
                    )
                )
            ]

        else:  # user
            g_role = "user"
            parts = [genai_types.Part(text=msg["content"])]

        contents.append(genai_types.Content(role=g_role, parts=parts))

    if personality and not system_instruction:
        system_instruction = personality

    return system_instruction, contents


def _convert_tools(tools: list[dict] | None) -> list[genai_types.Tool] | None:
    """OpenAI 格式 tools → Google Tool 列表（None / 空 → None）"""
    if not tools:
        return None

    declarations = []
    for tool in tools:
        if tool.get("type") == "function":
            fn = tool["function"]
            declarations.append(
                genai_types.FunctionDeclaration(
                    name=fn["name"],
                    description=fn.get("description", ""),
                    parameters=fn.get("parameters", {}),
                )
            )

    return [genai_types.Tool(function_declarations=declarations)] if declarations else None


class GoogleGenAILLM(BaseLLM):
    """Google Gemini API 适配器"""

    def __init__(
        self,
        api_key: str,
        model_name: str = "gemini-2.0-flash",
        max_tokens: int = 2048,
        temperature: float = 0.8,
    ):
        self._client = genai.Client(api_key=api_key)
        self._model_name = model_name
        self._max_tokens = max_tokens
        self._temperature = temperature

    async def close(self) -> None:
        """释放底层客户端（运行时重建时调用）"""
        # genai.Client 仅提供同步 close()
        await asyncio.to_thread(self._client.close)

    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        personality: str = "",
        tools: list[dict] | None = None,
    ) -> AsyncIterator[str]:
        """流式对话

        tools 用于含 tool 消息的历史轮次（Phase 3）：消息中的 FunctionResponse
        必须有对应的函数声明，否则 Gemini API 拒绝请求。
        """
        system_instruction, contents = _convert_messages(messages, personality)
        self._log_request(messages, tools)

        config_kwargs: dict[str, Any] = {
            "system_instruction": system_instruction,
            "temperature": self._temperature,
            "max_output_tokens": self._max_tokens,
        }
        google_tools = _convert_tools(tools)
        if google_tools:
            config_kwargs["tools"] = google_tools
        config = genai_types.GenerateContentConfig(**config_kwargs)

        stream = await self._client.aio.models.generate_content_stream(
            model=self._model_name,
            contents=contents,
            config=config,
        )

        tracker = LLMTracker(model_name=self._model_name)
        async for chunk in stream:
            if not chunk.candidates:
                continue
            text = chunk.text
            if text:
                tracker.record_chars(len(text))
                yield text
        tracker.log_done()

    async def chat_stream_with_tools(
        self,
        messages: list[dict[str, str]],
        tools: list[dict],
        personality: str = "",
    ) -> AsyncIterator[LLMStreamEvent]:
        """流式对话（支持工具调用）

        Yields:
            {"type": "text", "content": "..."} | {"type": "tool_call", "tool_call": {...}}
        """
        system_instruction, contents = _convert_messages(messages, personality)
        google_tools = _convert_tools(tools)
        self._log_request(messages, tools)

        config = genai_types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=self._temperature,
            max_output_tokens=self._max_tokens,
            # SDK 的 tools 联合类型含 Callable；Tool 是合法子集，cast 消除声明差异
            tools=cast(Any, google_tools),
        )

        # 工具调用缓冲（按 function call id 索引；id 缺失时按函数名分组）
        # Gemini 可能对同一函数发起多个调用，按 id 分组避免互相覆盖。
        tool_call_buffers: dict[str, dict] = {}

        stream = await self._client.aio.models.generate_content_stream(
            model=self._model_name,
            contents=contents,
            config=config,
        )

        tracker = LLMTracker(model_name=self._model_name)
        async for chunk in stream:
            if not chunk.candidates:
                continue

            text = chunk.text
            if text:
                tracker.record_chars(len(text))
                yield {"type": "text", "content": text}

            function_calls = chunk.function_calls
            if function_calls:
                for fc in function_calls:
                    tracker.record_tool_call()
                    fn_name = fc.name or ""
                    if not fn_name:
                        continue
                    # 优先使用 Gemini 提供的 id；缺失时按函数名分组
                    # （同一函数调用跨多个流式 chunk 时使用相同 key，避免拆散参数）
                    call_key = fc.id or f"_fn_{fn_name}"
                    if call_key not in tool_call_buffers:
                        tool_call_buffers[call_key] = {
                            "id": fc.id or "",
                            "function": {"name": fn_name, "arguments": {}},
                        }
                    else:
                        # 同 id 的后续流块：补充 id / 参数
                        buf = tool_call_buffers[call_key]
                        if fc.id:
                            buf["id"] = fc.id
                    if fc.args:
                        # 流式多 chunk 参数逐块到达，需合并而非覆盖
                        tool_call_buffers[call_key]["function"]["arguments"].update(fc.args)

        # 流结束，发送完整的 tool_call 结果
        tracker.log_done()
        tool_call_count = 0
        for buf in tool_call_buffers.values():
            if buf["function"]["name"]:
                tool_call_count += 1
                # 工具参数（含 remember 记忆内容等）属用户内容，受 logging.llm_request 控制
                if app_config.logging.llm_request:
                    logger.info(
                        "[LLM TOOL] #%d | name=%s | args=%s",
                        tool_call_count,
                        buf["function"]["name"],
                        buf["function"]["arguments"],
                    )
                else:
                    logger.info("[LLM TOOL] #%d | name=%s", tool_call_count, buf["function"]["name"])
                yield {
                    "type": "tool_call",
                    "tool_call": {
                        "id": buf["id"],
                        "type": "function",
                        "function": buf["function"],
                    },
                }

    async def chat_complete(
        self,
        messages: list[dict[str, str]],
        personality: str = "",
        temperature: float | None = None,
    ) -> str:
        """非流式对话（供后台记忆提取/摘要使用）"""
        system_instruction, contents = _convert_messages(messages, personality)
        self._log_request(messages)

        cfg = genai_types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=self._temperature if temperature is None else temperature,
            max_output_tokens=self._max_tokens,
        )

        resp = await self._client.aio.models.generate_content(
            model=self._model_name,
            contents=contents,
            config=cfg,
        )
        return resp.text or ""
