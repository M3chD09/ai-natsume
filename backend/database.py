"""SQLite 数据库 — 对话历史持久化"""

import os
from datetime import datetime
from typing import Any

import aiosqlite


class Database:
    """异步 SQLite 数据库管理器"""

    def __init__(self, db_path: str | None = None):
        if db_path is None:
            from backend.config import get_data_dir

            db_path = os.path.join(get_data_dir(), "chat.db")
        self._db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        """暴露底层连接，供 MemoryStore 等复用同一连接建表/查询（避免双连接写冲突）。

        仅在 init() 之后可用；未初始化时抛出 RuntimeError。
        """
        if self._conn is None:
            raise RuntimeError("数据库尚未初始化，请先调用 init()")
        return self._conn

    async def init(self) -> None:
        """初始化数据库，创建表"""
        os.makedirs(os.path.dirname(self._db_path), exist_ok=True)
        self._conn = await aiosqlite.connect(self._db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                image_path TEXT DEFAULT '',
                timestamp TEXT NOT NULL
            )
        """)
        await self._conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        await self._conn.commit()

    async def save_message(self, role: str, content: str, image_path: str = "", commit: bool = True) -> None:
        """保存一条对话消息

        Args:
            role: 消息角色（user / assistant）
            content: 消息内容
            image_path: 图片相对路径（可选）
            commit: 是否立即提交。批量写入时传 False，随后统一 commit。
        """
        await self.conn.execute(
            "INSERT INTO conversations (role, content, image_path, timestamp) VALUES (?, ?, ?, ?)",
            (role, content, image_path, datetime.now().isoformat()),
        )
        if commit:
            await self.conn.commit()

    async def get_history(self, limit: int = 50) -> list[dict[str, Any]]:
        """获取最近 N 条对话历史"""
        cursor = await self.conn.execute(
            "SELECT role, content, image_path, timestamp FROM conversations ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cursor.fetchall()
        # fetchall 返回 {id DESC} 序，此处反转回正序；list() 将 aiosqlite Row 收窄为精确 List 以便反转
        return [dict(r) for r in reversed(list(rows))]  # 反转回正序

    async def clear_history(self) -> None:
        """清空对话历史"""
        await self.conn.execute("DELETE FROM conversations")
        await self.conn.commit()

    async def delete_last_message_if_user(self) -> bool:
        """删除最后一条消息，仅当其角色为 user 时（撤回场景）。

        聊天请求被 chat_request_lock 串行化且前端 isProcessing 期间禁止再发，
        因此流式中止时表中最后一条必为本轮的用户消息（助手回复在流结束才入库）。

        Returns:
            是否实际删除了消息。
        """
        cursor = await self.conn.execute(
            "DELETE FROM conversations WHERE id = (SELECT MAX(id) FROM conversations) AND role = 'user'"
        )
        await self.conn.commit()
        return cursor.rowcount > 0

    async def delete_messages_after(self, after_id: int) -> int:
        """删除 id 大于 after_id 的所有消息，返回删除条数。

        供聊天流被客户端中止时回滚本轮已落库的消息（user + 可能已保存的 assistant）。
        """
        cursor = await self.conn.execute("DELETE FROM conversations WHERE id > ?", (after_id,))
        await self.conn.commit()
        return cursor.rowcount

    async def get_messages_after(self, after_id: int, limit: int = 500) -> list[dict[str, Any]]:
        """获取 id > after_id 的消息（含 id），按 id 升序。

        供记忆批量提取游标使用。
        """
        cursor = await self.conn.execute(
            "SELECT id, role, content, image_path, timestamp FROM conversations WHERE id > ? ORDER BY id ASC LIMIT ?",
            (after_id, limit),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def get_messages_between(self, lo_id: int, hi_id: int) -> list[dict[str, Any]]:
        """获取 id 在 (lo_id, hi_id] 区间内的消息（含 id），按 id 升序。

        供滚动会话摘要折叠旧消息使用。
        """
        cursor = await self.conn.execute(
            "SELECT id, role, content, image_path, timestamp FROM conversations "
            "WHERE id > ? AND id <= ? ORDER BY id ASC",
            (lo_id, hi_id),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def count_messages(self) -> int:
        """返回对话消息总数"""
        cursor = await self.conn.execute("SELECT COUNT(*) FROM conversations")
        row = await cursor.fetchone()
        return int(row[0]) if row else 0

    async def max_message_id(self) -> int:
        """返回最大消息 id；无消息时返回 0"""
        cursor = await self.conn.execute("SELECT MAX(id) FROM conversations")
        row = await cursor.fetchone()
        return int(row[0]) if row and row[0] is not None else 0

    async def get_setting(self, key: str, default: str = "") -> str:
        """获取设置值"""
        cursor = await self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cursor.fetchone()
        return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        """保存设置值"""
        await self.conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, value),
        )
        await self.conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
