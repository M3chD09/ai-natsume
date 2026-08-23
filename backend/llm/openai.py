"""OpenAI 兼容 API 适配器（基于 openai SDK）

支持: OpenAI / DeepSeek / 通义千问 / 月之暗面 / Groq 等
所有兼容 OpenAI API 格式的服务商。
"""

import json
import logging
from collections.abc import AsyncIterator, Iterable
from typing import cast

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolParam

from backend.config import DEFAULT_OPENAI_BASE_URL
from backend.config import config as app_config
from backend.llm.base import BaseLLM, LLMStreamEvent
from backend.llm.tracker import LLMTracker

logger = logging.getLogger(__name__)


class OpenAILLM(BaseLLM):
    """OpenAI 兼容 API 适配器"""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_OPENAI_BASE_URL,
        model_name: str = "gpt-4o-mini",
        max_tokens: int = 2048,
        temperature: float = 0.8,
    ):
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url.rstrip("/"))
        self._model_name = model_name
        self._max_tokens = max_tokens
        self._temperature = temperature

    async def close(self) -> None:
        """释放底层 HTTP 客户端连接（运行时重建时调用）"""
        await self._client.close()

    async def chat_stream(
        self, messages: list[dict[str, str]], personality: str = "", tools: list[dict] | None = None
    ) -> AsyncIterator[str]:
        """流式对话（将 personality 插入消息头部；创建新列表，不修改原列表）

        tools 参数仅用于与 Gemini 适配器签名对齐：OpenAI 在含 tool 消息的
        轮次（Phase 3）无需再次下发工具定义，因此忽略该参数。
        """
        if personality and (not messages or messages[0].get("role") != "system"):
            messages = [{"role": "system", "content": personality}] + messages

        self._log_request(messages)

        stream = await self._client.chat.completions.create(
            model=self._model_name,
            messages=cast(Iterable[ChatCompletionMessageParam], messages),
            max_tokens=self._max_tokens,
            temperature=self._temperature,
            stream=True,
        )

        tracker = LLMTracker(model_name=self._model_name)
        async for chunk in stream:
            content = chunk.choices[0].delta.content or ""
            if content:
                tracker.record_chars(len(content))
                yield content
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
        if personality and (not messages or messages[0].get("role") != "system"):
            messages = [{"role": "system", "content": personality}] + messages

        self._log_request(messages, tools)

        # 工具调用缓冲（按 index 分组，流式 arguments 累加）
        tool_call_buffers: dict[int, dict] = {}

        msg_params = cast(Iterable[ChatCompletionMessageParam], messages)

        stream = await self._client.chat.completions.create(
            model=self._model_name,
            messages=msg_params,
            tools=cast(Iterable[ChatCompletionToolParam], tools),
            tool_choice="auto",
            max_tokens=self._max_tokens,
            temperature=self._temperature,
            stream=True,
        )

        # 使用 LLMTracker 追踪性能
        tracker = LLMTracker(model_name=self._model_name)

        async for chunk in stream:
            choices = chunk.choices
            if not choices:
                continue
            delta = choices[0].delta

            # 处理文本内容
            content = delta.content or ""
            if content:
                tracker.record_chars(len(content))
                yield {"type": "text", "content": content}

            # 处理工具调用
            if delta.tool_calls:
                for tc in delta.tool_calls:
                    tracker.record_tool_call()
                    idx = tc.index
                    if idx not in tool_call_buffers:
                        tool_call_buffers[idx] = {
                            "id": "",
                            "function": {"name": "", "arguments": ""},
                        }
                    buf = tool_call_buffers[idx]
                    if tc.id:
                        buf["id"] = tc.id
                    if tc.function:
                        if tc.function.name:
                            buf["function"]["name"] = tc.function.name
                        if tc.function.arguments:
                            buf["function"]["arguments"] += tc.function.arguments

        # 流结束，发送完整的 tool_call 结果（arguments 解析为 dict）
        tracker.log_done()
        tool_call_count = 0
        for buf in tool_call_buffers.values():
            if buf["id"] and buf["function"]["name"]:
                tool_call_count += 1
                raw_args = buf["function"]["arguments"]
                try:
                    buf["function"]["arguments"] = json.loads(raw_args)
                except (json.JSONDecodeError, TypeError):
                    buf["function"]["arguments"] = {}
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
        if personality and (not messages or messages[0].get("role") != "system"):
            messages = [{"role": "system", "content": personality}] + messages

        self._log_request(messages)

        resp = await self._client.chat.completions.create(
            model=self._model_name,
            messages=cast(Iterable[ChatCompletionMessageParam], messages),
            max_tokens=self._max_tokens,
            temperature=self._temperature if temperature is None else temperature,
            stream=False,
        )
        return resp.choices[0].message.content or ""
