"""BM25 检索：中文 bigram + 英文小写分词，倒排索引与 BM25 排序。"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

_LATIN_RE = re.compile(r"[a-z0-9]+")


def _is_cjk(ch: str) -> bool:
    """判断字符是否为中日韩统一表意文字（中文范围）。"""
    return "\u4e00" <= ch <= "\u9fff"


def tokenize(text: str) -> list[str]:
    """分词：小写化；英文/数字按单词切；中文按相邻二元组切，单字中文保留；标点丢弃。"""
    if not text:
        return []
    lowered = text.lower()
    tokens: list[str] = []
    i = 0
    n = len(lowered)
    while i < n:
        ch = lowered[i]
        if _is_cjk(ch):
            # 收集连续中文段
            j = i
            while j < n and _is_cjk(lowered[j]):
                j += 1
            segment = lowered[i:j]
            if len(segment) == 1:
                tokens.append(segment)
            else:
                for k in range(len(segment) - 1):
                    tokens.append(segment[k : k + 2])
            i = j
        elif ch.isascii() and (ch.isalnum() or ch == "_") and ch.isalnum():
            # 英文/数字单词（纯 ASCII 字母数字）
            j = i
            while j < n and lowered[j].isascii() and lowered[j].isalnum():
                j += 1
            tokens.append(lowered[i:j])
            i = j
        else:
            i += 1  # 标点、空白、其他符号丢弃
    return tokens


class BM25Index:
    """BM25 倒排索引（k1=1.5, b=0.75）。"""

    def __init__(self, chunks: list[dict[str, Any]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._chunks: list[dict[str, Any]] = list(chunks) if chunks else []
        self._doc_len: list[int] = []
        self._tf: list[Counter[str]] = []
        self._df: Counter[str] = Counter()
        for chunk in self._chunks:
            toks = tokenize(str(chunk.get("text", "")))
            counts = Counter(toks)
            self._doc_len.append(len(toks))
            self._tf.append(counts)
            for term in counts:
                self._df[term] += 1
        self._n = len(self._chunks)
        self._avgdl = (sum(self._doc_len) / self._n) if self._n else 0.0

    def __len__(self) -> int:
        return self._n

    def _idf(self, term: str) -> float:
        df = self._df.get(term, 0)
        # BM25+ 风格：保证 idf 非负，避免 df > N/2 时出现负分
        return math.log(1.0 + (self._n - df + 0.5) / (df + 0.5))

    def search(self, query: str, k: int = 5) -> list[dict[str, Any]]:
        """按 BM25 分数降序返回 top-k；空索引或 k<=0 返回 []。"""
        if k <= 0 or self._n == 0:
            return []
        q_terms = tokenize(query)
        if not q_terms:
            return []
        scores: list[float] = [0.0] * self._n
        for term in set(q_terms):
            if term not in self._df:
                continue
            idf = self._idf(term)
            for idx, counts in enumerate(self._tf):
                f = counts.get(term, 0)
                if f == 0:
                    continue
                denom = f + self.k1 * (1.0 - self.b + self.b * (self._doc_len[idx] / self._avgdl if self._avgdl else 1.0))
                scores[idx] += idf * (f * (self.k1 + 1.0) / denom)
        ranked = sorted(range(self._n), key=lambda idx: (-scores[idx], idx))
        results: list[dict[str, Any]] = []
        for idx in ranked[:k]:
            if scores[idx] <= 0.0:
                continue
            chunk = self._chunks[idx]
            results.append(
                {
                    "chunk_id": chunk.get("chunk_id"),
                    "doc_id": chunk.get("doc_id"),
                    "text": chunk.get("text", ""),
                    "score": float(scores[idx]),
                }
            )
        return results


def build_index(chunks: list[dict[str, Any]]) -> BM25Index:
    """模块函数：由 chunks 构建 BM25Index。"""
    return BM25Index(chunks)
