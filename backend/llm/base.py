"""LLM 抽象基类，目前支持 OpenAI / Google Gemini"""

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any, Literal, TypedDict

logger = logging.getLogger(__name__)


class TextChunk(TypedDict):
    """流式对话中的一段文本"""

    type: Literal["text"]
    content: str


class ToolCallChunk(TypedDict):
    """流式对话中的一个工具调用"""

    type: Literal["tool_call"]
    tool_call: dict[str, Any]


# LLM 流式事件：一段文本 或 一个工具调用
LLMStreamEvent = TextChunk | ToolCallChunk


class BaseLLM(ABC):
    """LLM 抽象基类
    后续添加本地模型 (如 Ollama) 时，继承此类并实现 chat_stream 即可。
    """

    # 子类在 __init__ 中赋值；基类声明仅用于让 _log_request 等公共方法通过类型检查
    _model_name: str
    _max_tokens: int
    _temperature: float

    @abstractmethod
    def chat_stream(
        self,
        messages: list[dict[str, str]],
        personality: str = "",
        tools: list[dict] | None = None,
    ) -> AsyncIterator[str]:
        """流式对话

        Args:
            messages: OpenAI 格式的消息列表 [{"role": "...", "content": "..."}]
            personality: 个性设定文本
            tools: 可选工具定义。Google 适配器在含 tool 消息的历史轮次使用
                   （让 FunctionResponse 有对应函数声明，否则 API 拒绝）；
                   OpenAI 适配器忽略该参数。

        Yields:
            逐块生成的文本
        """
        pass

    @abstractmethod
    def chat_stream_with_tools(
        self,
        messages: list[dict[str, str]],
        tools: list[dict],
        personality: str = "",
    ) -> AsyncIterator[LLMStreamEvent]:
        """流式对话（支持工具调用）

        Args:
            messages: OpenAI 格式的消息列表
            tools: OpenAI 格式的工具定义列表
            personality: 个性设定文本

        Yields:
            TextChunk | ToolCallChunk
        """
        pass

    @abstractmethod
    async def chat_complete(
        self,
        messages: list[dict[str, str]],
        personality: str = "",
        temperature: float | None = None,
    ) -> str:
        """非流式对话，返回完整文本。

        供后台任务（记忆提取 / 会话摘要）使用：一次请求取回全文，无 SSE 开销。

        Args:
            messages: OpenAI 格式的消息列表
            personality: 个性设定文本
            temperature: 覆盖实例默认温度（如提取/摘要用低值）；None 则用实例默认

        Returns:
            完整回复文本
        """
        pass

    def _log_request(self, messages: list, tools: list | None = None) -> None:
        """记录 LLM 请求统计日志（不记录 API Key 或消息正文）

        可由 logging.llm_request 配置关闭。
        """
        from backend.config import config

        if not config.logging.llm_request:
            return
        msg_count = len(messages)
        msg_chars = sum(len(m.get("content") or "") for m in messages)
        extra = ""
        if tools:
            extra = f" | tools={len(tools)}"
        logger.info(
            "[LLM REQ] model=%s | messages=%d | chars=%d%s | max_tokens=%d | temp=%.2f",
            self._model_name,
            msg_count,
            msg_chars,
            extra,
            self._max_tokens,
            self._temperature,
        )
