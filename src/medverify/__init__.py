"""medverify：本地离线医学 AI 回答逐句质检台（RAG 生成 + 幻觉判定）。"""

from __future__ import annotations

__version__ = "0.1.0"

# 惰性导入：避免包导入时触发 sqlite/ollama 等重依赖或未就绪模块的失败。

def __getattr__(name: str):  # PEP 562
    """按需导出 Store / BM25Index / OllamaClient / answer_question / verify_answer。"""
    if name == "Store":
        from .store import Store
        return Store
    if name == "BM25Index":
        from .bm25 import BM25Index
        return BM25Index
    if name == "OllamaClient":
        from .ollama_client import OllamaClient
        return OllamaClient
    if name in {"answer_question", "verify_answer"}:
        from . import rag
        return getattr(rag, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "__version__",
    "Store",
    "BM25Index",
    "OllamaClient",
    "answer_question",
    "verify_answer",
]
