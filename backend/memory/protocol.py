"""记忆服务契约 — 供 AppContext / main.py 类型标注使用

MemoryServiceProtocol 定义 main.py 与工具执行实际依赖的记忆服务接口。
未来若替换 MemoryService（如改向量存储 / 换检索实现），只要满足该契约
即可，类型检查工具（mypy/pyright）能发现契约不满足之处。
"""

from __future__ import annotations

from typing import Protocol

from backend.memory.store import Memory


class MemoryServiceProtocol(Protocol):
    """记忆服务的最小可用接口"""

    @property
    def enabled(self) -> bool:
        """记忆系统总开关（关闭时不注入、不提取）"""
        ...

    async def init(self) -> None:
        """建表（幂等），由 lifespan 调用"""
        ...

    async def build_context(self, personality: str, query: str) -> str:
        """把相关记忆拼进人格文本返回；无记忆时原样返回 personality"""
        ...

    async def get_summary_text(self) -> str:
        """返回滚动会话摘要（带引导语）；无摘要时返回 ''"""
        ...

    async def get_summary(self) -> tuple[str, int]:
        """返回 (summary, covered_through_id) 原文，供记忆面板查看"""
        ...

    async def remember(
        self,
        content: str,
        kind: str = "fact",
        importance: float = 0.5,
    ) -> Memory:
        """写入一条长期记忆（工具触发 / 手动添加 / 批量提取共用入口）"""
        ...

    async def maybe_extract(self) -> None:
        """周期批量提取 + 滚动摘要（后台任务，幂等、吞异常）"""
        ...

    async def list_memories(self, limit: int = 100) -> list[Memory]:
        """按更新时间倒序返回记忆（面板列表用）"""
        ...

    async def update_memory(
        self,
        memory_id: int,
        content: str | None = None,
        kind: str | None = None,
        importance: float | None = None,
    ) -> bool:
        """按 id 更新；返回是否命中"""
        ...

    async def delete_memory(self, memory_id: int) -> bool:
        """按 id 删除；返回是否命中"""
        ...

    async def clear_memories(self) -> None:
        """清空所有记忆（含会话摘要与提取游标）"""
        ...

    async def reset_summary(self) -> None:
        """重置会话摘要"""
        ...
