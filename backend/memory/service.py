"""MemoryService — 记忆系统的编排层，供 main.py 调用

职责：
- 读路径：build_context() 把「核心记忆 + query 相关记忆」拼进人格文本
- 写路径：remember()（工具触发）、maybe_extract()（周期批量 + 滚动摘要，后台运行）
- 管理：list/update/delete/clear（设置页记忆面板）
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from backend.memory.extractor import MemoryExtractor
from backend.memory.retriever import BaseRetriever
from backend.memory.store import Memory, MemoryStore

logger = logging.getLogger(__name__)

# 批量提取游标（复用 settings 表，记录已提取到的最大消息 id）
SETTING_KEY_LAST_EXTRACT_ID: str = "memory_last_extracted_id"
# 节流计数器：累计到 extract_every_n_turns 时才真正发起一次 LLM 提取
SETTING_KEY_TURN_COUNT: str = "memory_turn_count"
# 提取/摘要时附带已有记忆的条数上限（防重复，同时控制 token 开销）
_EXISTING_MEMORIES_CAP: int = 100


class MemoryService:
    def __init__(
        self,
        cfg: Any,
        store: MemoryStore,
        retriever: BaseRetriever,
        extractor: MemoryExtractor,
        db: Any,
    ) -> None:
        self._cfg = cfg
        self._store = store
        self._retriever = retriever
        self._extractor = extractor
        self._db = db
        self._extract_lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self._cfg.enabled)

    def set_llm(self, llm: Any | None) -> None:
        """更新记忆提取器使用的 LLM，避免热更新后继续引用旧客户端。"""
        self._extractor.set_llm(llm)

    async def init(self) -> None:
        """建表（幂等），由 lifespan 调用"""
        await self._store.init()

    # ========== 读路径：记忆注入 ==========

    async def build_context(self, personality: str, query: str) -> str:
        """把记忆拼进人格文本返回；无记忆时原样返回 personality"""
        if not self.enabled:
            return personality
        memories = await self._collect_for_query(query)
        if not memories:
            return personality
        block = self._format_memory_block(memories)
        return f"{personality}\n\n{block}" if personality else block

    async def get_summary_text(self) -> str:
        """返回滚动会话摘要（带引导语）；无摘要时返回 ''"""
        if not self.enabled:
            return ""
        summary, _ = await self._store.get_summary()
        summary = summary.strip()
        if not summary:
            return ""
        return "以下是你们之前对话的简要回顾（用于延续上下文，不要逐字复述）：\n" + summary

    async def get_summary(self) -> tuple[str, int]:
        """返回 (summary, covered_through_id) 原文，供记忆面板查看"""
        return await self._store.get_summary()

    async def _collect_for_query(self, query: str) -> list[Memory]:
        """核心记忆 + query 相关记忆，合计不超过配置的注入上限"""
        max_total = max(0, int(self._cfg.max_context_memories))
        if max_total == 0:
            return []
        core_limit = min(max_total, max(0, int(self._cfg.core_memories)))
        core = await self._retriever.top(core_limit)
        seen = {m.id for m in core}
        merged = list(core)
        related = await self._retriever.search(query, max_total)
        for m in related:
            if m.id not in seen:
                merged.append(m)
                seen.add(m.id)
                if len(merged) >= max_total:
                    break
        return merged

    @staticmethod
    def _format_memory_block(memories: list[Memory]) -> str:
        lines = ["# 你对用户的长期记忆（自然延续对话，不要主动逐条复述）"]
        for m in memories:
            tag = "事实" if m.kind == "fact" else "事件"
            lines.append(f"- [{tag}] {m.content}")
        return "\n".join(lines)

    # ========== 写路径：工具触发 + 周期批量 ==========

    async def remember(
        self, content: str, kind: str = "fact", importance: float = 0.5, *, prune: bool = True
    ) -> Memory:
        """工具触发写入（remember 工具 / 手动添加共用入口）

        批量写入（如导入备份）传 prune=False，结束后统一调用 self.prune()，
        避免每条都跑一次整表扫描。
        """
        if kind not in ("fact", "episode"):
            kind = "fact"
        try:
            importance = max(0.0, min(1.0, float(importance)))
        except (TypeError, ValueError):
            importance = 0.5
        saved = await self._store.upsert(content, kind, importance)
        if prune:
            await self._store.prune(self._cfg.max_memories)
        return saved

    async def prune(self) -> int:
        """按配置上限清理超量记忆（批量写入后统一调用）"""
        return await self._store.prune(self._cfg.max_memories)

    async def maybe_extract(self) -> None:
        """周期批量提取 + 滚动摘要（后台任务，幂等、吞异常）

        由 chat_stream 在回复落库后以 create_task 调度，不阻塞 SSE。
        节流：累计 `extract_every_n_turns` 轮后才真正发起一次 LLM 提取，
        其余轮次只递增计数后返回，避免每轮都花提取 token。
        """
        if not self.enabled or not self._extractor.available:
            return
        # 防止上一轮后台提取未结束就再次触发（幂等仍加锁，避免浪费 token）
        if self._extract_lock.locked():
            return
        async with self._extract_lock:
            # 轮次节流：未到 N 轮则只累计计数
            threshold = max(1, int(self._cfg.extract_every_n_turns))
            turn = await self._read_int_setting(SETTING_KEY_TURN_COUNT) + 1
            if turn < threshold:
                await self._db.set_setting(SETTING_KEY_TURN_COUNT, str(turn))
                return
            # 到达阈值，归零计数并执行提取 + 摘要
            await self._db.set_setting(SETTING_KEY_TURN_COUNT, "0")
            try:
                await self._extract_recent()
                await self._maybe_summarize()
            except Exception as e:
                logger.warning("[MEMORY] 后台记忆提取失败: %s", type(e).__name__)

    async def _extract_recent(self) -> None:
        """提取上次游标之后的新消息中的记忆"""
        last_id = await self._read_int_setting(SETTING_KEY_LAST_EXTRACT_ID)
        recent = await self._db.get_messages_after(last_id)
        if not recent:
            return
        existing = [m.content for m in await self._store.list_all(_EXISTING_MEMORIES_CAP)]
        memories = await self._extractor.extract(recent, existing_memories=existing)
        for m in memories:
            await self._store.upsert(m["content"], m["kind"], m["importance"])
        await self._store.prune(self._cfg.max_memories)
        new_last_id = recent[-1]["id"]
        await self._db.set_setting(SETTING_KEY_LAST_EXTRACT_ID, str(new_last_id))
        if memories:
            logger.info("[MEMORY] 提取 %d 条记忆 (id>%d → %d)", len(memories), last_id, new_last_id)

    async def _maybe_summarize(self) -> None:
        """历史超阈值时，把旧消息折叠进滚动摘要（保留最近 N 条原始）"""
        total = await self._db.count_messages()
        if total <= self._cfg.summary_trigger_messages:
            return
        summary, covered_through_id = await self._store.get_summary()
        max_id = await self._db.max_message_id()
        fold_upto_id = max_id - self._cfg.summary_keep_recent
        if fold_upto_id <= covered_through_id:
            return
        old_messages = await self._db.get_messages_between(covered_through_id, fold_upto_id)
        if not old_messages:
            return
        existing = [m.content for m in await self._store.list_all(_EXISTING_MEMORIES_CAP)]
        new_summary = await self._extractor.summarize(summary, old_messages, existing_memories=existing)
        if new_summary is None:
            logger.warning("[MEMORY] 会话摘要为空，保留覆盖游标以便重试")
            return
        await self._store.set_summary(new_summary, fold_upto_id)
        logger.info("[MEMORY] 会话摘要已更新: 覆盖到消息 %d / 共 %d 条", fold_upto_id, total)

    async def _read_int_setting(self, key: str) -> int:
        """读取 settings 表中的整数值；缺失或非法时返回 0"""
        raw = await self._db.get_setting(key, "0")
        try:
            return int(raw or 0)
        except ValueError:
            return 0

    # ========== 管理（设置页记忆面板） ==========

    async def list_memories(self, limit: int = 100) -> list[Memory]:
        return await self._store.list_all(limit)

    async def update_memory(
        self,
        memory_id: int,
        content: str | None = None,
        kind: str | None = None,
        importance: float | None = None,
    ) -> bool:
        return await self._store.update(memory_id, content, kind, importance)

    async def delete_memory(self, memory_id: int) -> bool:
        return await self._store.delete(memory_id)

    async def clear_memories(self) -> None:
        await self._store.clear()
        await self._store.clear_summary()
        await self._db.set_setting(SETTING_KEY_LAST_EXTRACT_ID, "0")
        await self._db.set_setting(SETTING_KEY_TURN_COUNT, "0")

    async def reset_summary(self) -> None:
        await self._store.clear_summary()
