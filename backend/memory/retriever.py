"""可插拔记忆检索接口

当前仅实现 KeywordRetriever（LIKE 子串，零依赖、中日文友好）。
未来要换语义检索，只需：
  1. 新增 EmbeddingRetriever 实现 BaseRetriever 同接口；
  2. 在 memory/__init__.py 的 create_retriever() 按 config.memory.retrieval 分派；
  3. 用 memories.embedding 列存向量。
其余代码（service / main.py / 前端）无需改动。
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from backend.memory.store import Memory, MemoryStore


class BaseRetriever(ABC):
    """记忆检索抽象接口"""

    @abstractmethod
    async def search(self, query: str, limit: int) -> list[Memory]:
        """返回与 query 相关的记忆，按相关度降序"""

    @abstractmethod
    async def top(self, limit: int) -> list[Memory]:
        """返回「核心记忆」（重要度×新鲜度最高者，不依赖 query）"""


class KeywordRetriever(BaseRetriever):
    """LIKE 子串匹配的关键词检索器

    中日文无空格分词，故对 query 做 n-gram 滑窗（2-gram + 3-gram）取检索词，
    使「咖啡」「面试」等双字词能被命中的同时保留更长词片段的精确性。
    """

    # 整词停用词（仅对空格分词后的独立 token 生效，n-gram 子串不受影响）
    _STOPWORDS: frozenset[str] = frozenset(
        {
            "的",
            "了",
            "是",
            "我",
            "你",
            "他",
            "她",
            "它",
            "们",
            "吗",
            "呢",
            "啊",
            "吧",
            "和",
            "与",
            "就",
            "都",
            "在",
            "不",
            "没",
            "很",
            "要",
        }
    )
    _MAX_TERMS = 12  # 限制 LIKE 子句规模，避免 query 过长

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    async def search(self, query: str, limit: int) -> list[Memory]:
        terms = self._tokenize(query)
        if not terms:
            return []
        return await self._store.search_like(terms, limit)

    async def top(self, limit: int) -> list[Memory]:
        return await self._store.top(limit)

    def _tokenize(self, query: str) -> list[str]:
        """把 query 切成检索词集合（CJK 用 n-gram，西文用空格分词）

        注意：这里刻意**保留空白**（字符类不含 \\s），使下方 re.split(r"\\s+")
        能切开英文多词查询；若把空白也删掉，英文整串会拼成一个词导致 LIKE 命中不了。
        """
        text = re.sub(r"[,.!?！？。，、；;：:（）()【】\[\]\"'“”‘’…~～]+", "", query)
        if not text:
            return []

        terms: set[str] = set()
        for token in re.split(r"\s+", text):
            token = token.strip()
            if not token:
                continue
            if self._is_cjk(token):
                if len(token) >= 2:
                    # n-gram 滑窗：2 字 + 3 字，覆盖双字词与更长词片段
                    for n in (2, 3):
                        if len(token) >= n:
                            for i in range(len(token) - n + 1):
                                terms.add(token[i : i + n])
                else:
                    # 单字 CJK（如「猫」「コ」）：直接保留单字，
                    # 否则 n-gram 产不出任何检索词，单字查询永远查不到
                    terms.add(token)
            else:
                terms.add(token)

        # 过滤停用词；保留长度 >= 2 的词与 CJK 单字（英文单字如 "a" 仍过滤）
        terms = {t for t in terms if t not in self._STOPWORDS and (len(t) >= 2 or (len(t) == 1 and self._is_cjk(t)))}
        return sorted(terms)[: self._MAX_TERMS]

    @staticmethod
    def _is_cjk(token: str) -> bool:
        return any("一" <= ch <= "鿿" or "぀" <= ch <= "ヿ" for ch in token)
