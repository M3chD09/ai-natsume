"""MemoryStore — 长期记忆的 SQLite 存储层

复用 AppContext.db 的同一 aiosqlite 连接（避免双连接写冲突），
负责建表与 memories / conversation_summary 的 CRUD。

memories 表统一存储「事实记忆」与「事件记忆」，用 kind 区分：
- fact: 用户姓名、喜好/厌恶、长期偏好等
- episode: 重要对话事件/时刻的摘要
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import aiosqlite


@dataclass
class Memory:
    """一条长期记忆"""

    id: int
    content: str
    kind: str  # fact | episode
    importance: float  # 0~1，用于排序与核心记忆兜底
    embedding: str | None  # 预留：未来 embedding 检索（JSON 序列化的向量）
    created_at: str
    updated_at: str

    def to_dict(self) -> dict:
        """序列化为可 JSON 输出的 dict（供 API 返回）"""
        return {
            "id": self.id,
            "content": self.content,
            "kind": self.kind,
            "importance": self.importance,
            "embedding": self.embedding,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class MemoryStore:
    """记忆与滚动摘要的 SQLite 存取"""

    def __init__(self, db: Any) -> None:
        """db 为 backend.database.Database 实例（需已 init()）"""
        self._db = db

    async def init(self) -> None:
        """创建记忆相关表（幂等）"""
        conn = self._db.conn
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL DEFAULT 'fact',
                importance REAL NOT NULL DEFAULT 0.5,
                embedding TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS conversation_summary (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                summary TEXT NOT NULL DEFAULT '',
                covered_through_id INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
        """)
        await conn.commit()

    # ========== memories CRUD ==========

    @staticmethod
    def _row_to_memory(row: aiosqlite.Row) -> Memory:
        return Memory(
            id=row["id"],
            content=row["content"],
            kind=row["kind"],
            importance=row["importance"],
            embedding=row["embedding"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def get(self, memory_id: int) -> Memory | None:
        cursor = await self._db.conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,))
        row = await cursor.fetchone()
        return self._row_to_memory(row) if row else None

    async def upsert(
        self,
        content: str,
        kind: str = "fact",
        importance: float = 0.5,
        embedding: str | None = None,
    ) -> Memory:
        """按 content 去重写入：已存在则取较大重要度并刷新时间，否则插入"""
        content = content.strip()
        if not content:
            raise ValueError("记忆内容不能为空")
        if kind not in ("fact", "episode"):
            raise ValueError("记忆类型无效")
        try:
            importance = float(importance)
        except (TypeError, ValueError) as e:
            raise ValueError("记忆重要度无效") from e
        if not 0.0 <= importance <= 1.0:
            raise ValueError("记忆重要度必须在 0 到 1 之间")
        now = datetime.now().isoformat()
        conn = self._db.conn

        cursor = await conn.execute(
            "SELECT id, kind, importance, created_at, embedding FROM memories WHERE content = ?",
            (content,),
        )
        row = await cursor.fetchone()
        if row:
            new_importance = max(float(row["importance"]), float(importance))
            await conn.execute(
                "UPDATE memories SET importance = ?, updated_at = ? WHERE id = ?",
                (new_importance, now, row["id"]),
            )
            await conn.commit()
            # 直接用已取到的行构造，省掉一次 SELECT
            return Memory(
                id=row["id"],
                content=content,
                kind=row["kind"],
                importance=new_importance,
                embedding=row["embedding"],
                created_at=row["created_at"],
                updated_at=now,
            )

        cursor = await conn.execute(
            "INSERT INTO memories (content, kind, importance, embedding, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (content, kind, float(importance), embedding, now, now),
        )
        await conn.commit()
        # 用 lastrowid 直接构造，省掉一次 SELECT
        return Memory(
            id=cursor.lastrowid,
            content=content,
            kind=kind,
            importance=float(importance),
            embedding=embedding,
            created_at=now,
            updated_at=now,
        )

    async def list_all(self, limit: int = 100) -> list[Memory]:
        """按更新时间倒序返回记忆（面板列表用）"""
        cursor = await self._db.conn.execute(
            "SELECT * FROM memories ORDER BY updated_at DESC, id DESC LIMIT ?", (limit,)
        )
        rows = await cursor.fetchall()
        return [self._row_to_memory(r) for r in rows]

    @staticmethod
    def _escape_like(term: str) -> str:
        """转义用户检索词中的 LIKE 通配符，避免意外扫描全部记忆"""
        return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    async def search_like(self, terms: list[str], limit: int) -> list[Memory]:
        """LIKE 子串匹配（terms 之间 OR），按重要度降序"""
        if not terms:
            return []
        clause = " OR ".join(["content LIKE ? ESCAPE '\\'"] * len(terms))
        params: list[Any] = [f"%{self._escape_like(t)}%" for t in terms]
        params.append(limit)
        cursor = await self._db.conn.execute(
            f"SELECT * FROM memories WHERE {clause} ORDER BY importance DESC, id DESC LIMIT ?",
            params,
        )
        rows = await cursor.fetchall()
        return [self._row_to_memory(r) for r in rows]

    async def top(self, limit: int) -> list[Memory]:
        """按重要度、更新时间返回核心记忆，不依赖 query"""
        cursor = await self._db.conn.execute(
            "SELECT * FROM memories ORDER BY importance DESC, updated_at DESC, id DESC LIMIT ?", (limit,)
        )
        rows = await cursor.fetchall()
        return [self._row_to_memory(r) for r in rows]

    async def update(
        self,
        memory_id: int,
        content: str | None = None,
        kind: str | None = None,
        importance: float | None = None,
    ) -> bool:
        """按 id 更新；返回是否命中"""
        existing = await self.get(memory_id)
        if existing is None:
            return False
        new_content = content.strip() if content is not None else existing.content
        if not new_content:
            raise ValueError("记忆内容不能为空")
        new_kind = kind if kind is not None else existing.kind
        if new_kind not in ("fact", "episode"):
            raise ValueError("记忆类型无效")
        if importance is not None:
            try:
                new_importance = float(importance)
            except (TypeError, ValueError) as e:
                raise ValueError("记忆重要度无效") from e
            if not 0.0 <= new_importance <= 1.0:
                raise ValueError("记忆重要度必须在 0 到 1 之间")
        else:
            new_importance = existing.importance
        if new_content != existing.content:
            cursor = await self._db.conn.execute(
                "SELECT 1 FROM memories WHERE content = ? AND id != ? LIMIT 1",
                (new_content, memory_id),
            )
            if await cursor.fetchone():
                raise ValueError("已存在相同内容的记忆")
        await self._db.conn.execute(
            "UPDATE memories SET content = ?, kind = ?, importance = ?, updated_at = ? WHERE id = ?",
            (new_content, new_kind, new_importance, datetime.now().isoformat(), memory_id),
        )
        await self._db.conn.commit()
        return True

    async def delete(self, memory_id: int) -> bool:
        cursor = await self._db.conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        await self._db.conn.commit()
        return cursor.rowcount > 0

    async def clear(self) -> None:
        await self._db.conn.execute("DELETE FROM memories")
        await self._db.conn.commit()

    async def prune(self, max_count: int) -> int:
        """超过上限时按重要度降序（次按新鲜度）删除最旧的，返回删除条数。

        max_count <= 0 视为不限制。未超上限时该 DELETE 为 no-op，代价可忽略。
        """
        if max_count <= 0:
            return 0
        cursor = await self._db.conn.execute(
            "DELETE FROM memories WHERE id NOT IN ("
            "  SELECT id FROM memories "
            "  ORDER BY importance DESC, updated_at DESC, id DESC LIMIT ?)",
            (max_count,),
        )
        await self._db.conn.commit()
        return cursor.rowcount

    # ========== 滚动会话摘要 ==========

    async def get_summary(self) -> tuple[str, int]:
        """返回 (summary, covered_through_id)；无摘要时 ('', 0)"""
        cursor = await self._db.conn.execute(
            "SELECT summary, covered_through_id FROM conversation_summary WHERE id = 1"
        )
        row = await cursor.fetchone()
        if row is None:
            return "", 0
        return row["summary"], row["covered_through_id"]

    async def set_summary(self, summary: str, covered_through_id: int) -> None:
        """写入（或更新）单行摘要"""
        await self._db.conn.execute(
            "INSERT INTO conversation_summary (id, summary, covered_through_id, updated_at) "
            "VALUES (1, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET summary = excluded.summary, "
            "covered_through_id = excluded.covered_through_id, updated_at = excluded.updated_at",
            (summary, covered_through_id, datetime.now().isoformat()),
        )
        await self._db.conn.commit()

    async def clear_summary(self) -> None:
        await self._db.conn.execute("DELETE FROM conversation_summary")
        await self._db.conn.commit()
