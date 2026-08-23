"""记忆系统工厂 — 组装 MemoryStore / Retriever / Extractor / Service"""

from backend.memory.extractor import MemoryExtractor
from backend.memory.protocol import MemoryServiceProtocol
from backend.memory.retriever import BaseRetriever, KeywordRetriever
from backend.memory.service import MemoryService
from backend.memory.store import MemoryStore


def create_retriever(cfg, store: MemoryStore) -> BaseRetriever:
    """按 config.memory.retrieval 分派检索实现。

    当前仅 keyword（LIKE 子串）；未来加 "embedding" 时在此分派，
    其余代码无需改动。
    """
    if cfg.retrieval == "keyword":
        return KeywordRetriever(store)
    raise ValueError(f"不支持的记忆检索方式: {cfg.retrieval}")


def create_memory_service(ctx, read_file) -> MemoryServiceProtocol:
    """创建记忆服务并挂载到 AppContext 的 db / llm 上。

    Args:
        ctx: AppContext（需已初始化 db / llm）
        read_file: 读取 prompts/ 下文件的回调（与 system_prompt 一致）
    """
    from backend.config import config

    store = MemoryStore(ctx.db)
    retriever = create_retriever(config.memory, store)
    extractor = MemoryExtractor(ctx.llm, read_file)
    return MemoryService(config.memory, store, retriever, extractor, ctx.db)
