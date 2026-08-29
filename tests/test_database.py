"""database 模块测试 — 会话持久化 / 批量提交"""

import os
import tempfile

import pytest

from backend.database import Database


@pytest.fixture
async def db():
    tmp = tempfile.mkdtemp()
    db_path = os.path.join(tmp, "test_chat.db")
    database = Database(db_path=db_path)
    await database.init()
    yield database
    await database.close()


class TestConversations:
    async def test_save_and_get_history(self, db):
        await db.save_message("user", "你好")
        await db.save_message("assistant", "你好呀")
        history = await db.get_history()
        assert len(history) == 2
        assert history[0]["role"] == "user"
        assert history[1]["role"] == "assistant"
        assert history[0]["content"] == "你好"

    async def test_history_limit_and_order(self, db):
        for i in range(10):
            await db.save_message("user", f"msg-{i}")
        history = await db.get_history(limit=3)
        # 返回最近的 3 条，正序
        assert [h["content"] for h in history] == ["msg-7", "msg-8", "msg-9"]

    async def test_image_path(self, db):
        await db.save_message("assistant", "看照片", image_path="data/images/abc.png")
        history = await db.get_history()
        assert history[0]["image_path"] == "data/images/abc.png"

    async def test_batch_commit(self, db):
        """commit=False 时延迟提交，commit=True 时一并写入"""
        await db.save_message("user", "a", commit=False)
        await db.save_message("user", "b", commit=False)
        # 未提交前不可见（新连接读取不到）
        import aiosqlite

        conn = await aiosqlite.connect(db._db_path)
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT COUNT(*) AS c FROM conversations")
        row = await cur.fetchone()
        await conn.close()
        assert row["c"] == 0
        # 提交后可见
        await db.save_message("assistant", "c", commit=True)
        history = await db.get_history()
        assert len(history) == 3

    async def test_clear_history(self, db):
        await db.save_message("user", "x")
        await db.clear_history()
        assert await db.get_history() == []

    async def test_recall_last_user_message(self, db):
        """撤回：删除最后一条 user 消息；最后一条是 assistant 时不删"""
        await db.save_message("user", "旧消息")
        await db.save_message("assistant", "旧回复")
        # 最后一条是 assistant → 不删除
        assert await db.delete_last_message_if_user() is False
        assert len(await db.get_history()) == 2
        # 追加一条 user → 删除它
        await db.save_message("user", "撤回我")
        assert await db.delete_last_message_if_user() is True
        history = await db.get_history()
        assert len(history) == 2
        assert history[-1]["content"] == "旧回复"
        # 空表 → 不删除、不报错
        await db.clear_history()
        assert await db.delete_last_message_if_user() is False

    async def test_delete_messages_after(self, db):
        """客户端中止回滚：只删除 mark 之后落库的消息（user + 已保存的 assistant）"""
        await db.save_message("user", "上一轮")
        await db.save_message("assistant", "上一轮回复")
        mark_id = await db.max_message_id()
        # 本轮落库 user，且 reply 已在客户端中止前保存
        await db.save_message("user", "本轮")
        await db.save_message("assistant", "孤儿回复")
        rolled = await db.delete_messages_after(mark_id)
        assert rolled == 2
        history = await db.get_history()
        assert len(history) == 2
        assert history[-1]["content"] == "上一轮回复"
        # mark 之后无消息 → 删除 0 条不报错
        assert await db.delete_messages_after(mark_id) == 0


class TestSettingsTable:
    async def test_set_and_get(self, db):
        await db.set_setting("system_prompt_mode", "zh")
        assert await db.get_setting("system_prompt_mode") == "zh"
        # 覆盖已有键
        await db.set_setting("system_prompt_mode", "ja")
        assert await db.get_setting("system_prompt_mode") == "ja"

    async def test_get_default(self, db):
        assert await db.get_setting("nonexistent", "default-val") == "default-val"
