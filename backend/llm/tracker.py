"""LLM 性能追踪工具 — 记录 TTFT（首Token延迟）、字符数、总耗时"""

import logging
import time

logger = logging.getLogger(__name__)


def _response_logging_enabled() -> bool:
    """是否开启 LLM 响应日志（由 logging.llm_response 配置控制）"""
    try:
        from backend.config import config

        return bool(config.logging.llm_response)
    except Exception:
        return True


class LLMTracker:
    """LLM 流式响应性能追踪器

    用法:
        tracker = LLMTracker(model_name="gpt-4o")
        async for chunk in stream:
            if content:
                tracker.record_chars(len(content))
                yield content
        tracker.log_done()  # 手动调用
    """

    def __init__(self, model_name: str = ""):
        self._model_name = model_name
        self._start_time = time.monotonic()
        self._first_token = True
        self._total_chars = 0
        self._tool_call_count = 0
        self._ttft: float = 0.0
        self._done = False

    def log_done(self) -> None:
        """手动触发 DONE 日志（在生成器循环结束时调用）"""
        if self._done:
            return
        self._done = True
        if not _response_logging_enabled():
            return
        elapsed = time.monotonic() - self._start_time
        extra = ""
        if self._tool_call_count:
            extra = f" | tool_calls={self._tool_call_count}"
        logger.info(
            "[LLM DONE] total_chars=%d%s | elapsed=%.2fs | first_token=%.3fs",
            self._total_chars,
            extra,
            elapsed,
            self._ttft,
        )

    def record_chars(self, char_count: int) -> None:
        """记录一批流式字符，如果是第一个则记录 TTFT"""
        if self._first_token:
            self._ttft = time.monotonic() - self._start_time
            if _response_logging_enabled():
                logger.info(
                    "[LLM TTFT] %.3fs | first_chunk_len=%d",
                    self._ttft,
                    char_count,
                )
            self._first_token = False
        self._total_chars += char_count

    def record_tool_call(self) -> None:
        """记录一次工具调用"""
        self._tool_call_count += 1
