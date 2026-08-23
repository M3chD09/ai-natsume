"""MemoryExtractor — 用 LLM 从对话中提取长期记忆 + 生成滚动摘要

复用项目现有 LLM 适配器（BaseLLM.chat_complete，OpenAI 兼容与 Gemini 通用），
提示词文件遵循 prompts/llm/ 目录约定，经 read_file 回调读取（与 system_prompt 一致）。
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any

from backend.llm.base import BaseLLM

logger = logging.getLogger(__name__)

MEMORY_EXTRACT_PROMPT_FILE: str = "llm/memory/extract.md"
MEMORY_SUMMARIZE_PROMPT_FILE: str = "llm/memory/summarize.md"


class MemoryExtractor:
    """LLM 驱动的记忆提取与摘要"""

    def __init__(self, llm: BaseLLM | None, read_file: Callable[[str], str]) -> None:
        self._llm = llm
        self._read_file = read_file

    @property
    def available(self) -> bool:
        """是否可执行提取（LLM 已就绪）"""
        return self._llm is not None

    def set_llm(self, llm: BaseLLM | None) -> None:
        """更新运行时 LLM 引用，供服务热重载复用同一记忆服务。"""
        self._llm = llm

    async def extract(
        self,
        conversation: list[dict[str, str]],
        existing_memories: list[str] | None = None,
    ) -> list[dict]:
        """从一段对话中提取新记忆。

        Args:
            conversation: 待提取的对话消息列表
            existing_memories: 已存在的记忆内容列表，让 LLM 跳过已记住的信息（防重复提取）

        Returns:
            [{content, kind, importance}]，解析失败时返回空列表。
        """
        if self._llm is None or not conversation:
            return []
        llm = self._llm
        prompt = self._read_file(MEMORY_EXTRACT_PROMPT_FILE)
        if not prompt:
            logger.warning("记忆提取提示词文件未找到: %s", MEMORY_EXTRACT_PROMPT_FILE)
            return []
        prompt = prompt.replace("{{EXISTING_MEMORIES}}", self._render_existing_memories(existing_memories))
        transcript = self._format_transcript(conversation)
        raw = await llm.chat_complete(
            [{"role": "system", "content": prompt}, {"role": "user", "content": transcript}],
            temperature=0.2,
        )
        return self._parse_memories(raw)

    async def summarize(
        self,
        current_summary: str,
        old_messages: list[dict[str, str]],
        existing_memories: list[str] | None = None,
    ) -> str | None:
        """合并旧消息，返回新的滚动摘要文本。

        LLM 失败或返回空文本时返回 ``None``，让调用方保留覆盖游标，
        下次可以重试而不会静默丢失上下文。
        """
        if self._llm is None or not old_messages:
            return None
        llm = self._llm
        prompt = self._read_file(MEMORY_SUMMARIZE_PROMPT_FILE)
        if not prompt:
            logger.warning("会话摘要提示词文件未找到: %s", MEMORY_SUMMARIZE_PROMPT_FILE)
            return None
        prompt = prompt.replace("{{EXISTING_MEMORIES}}", self._render_existing_memories(existing_memories))
        transcript = self._format_transcript(old_messages)
        user_content = f"现有摘要：\n{current_summary or '（无）'}\n\n待合并的新对话：\n{transcript}"
        raw = await llm.chat_complete(
            [{"role": "system", "content": prompt}, {"role": "user", "content": user_content}],
            temperature=0.3,
        )
        summary = raw.strip()
        return summary or None

    # ========== 解析辅助 ==========

    @staticmethod
    def _format_transcript(conversation: list[dict[str, str]]) -> str:
        lines: list[str] = []
        for m in conversation:
            role = "用户" if m.get("role") == "user" else "角色"
            content = (m.get("content") or "").strip()
            if content:
                lines.append(f"{role}: {content}")
        return "\n".join(lines)

    @staticmethod
    def _render_existing_memories(memories: list[str] | None) -> str:
        """把已有记忆渲染成提示词中的列表块；空则显示（无）"""
        if not memories:
            return "（无）"
        return "\n".join(f"- {m}" for m in memories)

    @staticmethod
    def _parse_memories(raw: str) -> list[dict]:
        data = MemoryExtractor._extract_json(raw)
        if isinstance(data, dict):
            items = data.get("memories", [])
        elif isinstance(data, list):
            items = data
        else:
            items = []

        result: list[dict] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            content = str(it.get("content", "")).strip()
            if not content:
                continue
            kind = it.get("kind", "fact")
            if kind not in ("fact", "episode"):
                kind = "fact"
            try:
                importance = float(it.get("importance", 0.5))
            except (TypeError, ValueError):
                importance = 0.5
            result.append(
                {
                    "content": content,
                    "kind": kind,
                    "importance": max(0.0, min(1.0, importance)),
                }
            )
        return result

    @staticmethod
    def _extract_json(raw: str) -> Any:
        """从 LLM 输出中尽力提取 JSON（容忍 markdown 代码块围栏与前后缀噪声）"""
        text = raw.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # 截取首尾大括号 / 方括号再试
        for open_ch, close_ch in (("{", "}"), ("[", "]")):
            start = text.find(open_ch)
            end = text.rfind(close_ch)
            if start != -1 and end != -1 and end > start:
                try:
                    return json.loads(text[start : end + 1])
                except json.JSONDecodeError:
                    continue
        return None
