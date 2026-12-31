"""RAG 编排：检索增强回答与逐句幻觉判定。

answer_question 先用 BM25 检索 top-k 证据，证据不足（无结果或最高分 <= 0）
直接返回固定拒答句，不调用模型；否则组装 RAG_PROMPT 调用 client.generate。
verify_answer 把回答切成 claim，逐条检索证据、构造判定提示并解析 verdict。

claims 模块（split_claims / build_verify_prompt / parse_verdict）与本模块同属
SPEC 契约，正常情况直接导入；若 claims 尚未就绪则使用内置等价实现作为回退，
保证 rag 可独立 import 与测试。
"""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

try:  # 优先使用同包 claims 模块
    from .claims import build_verify_prompt as _claims_build_verify_prompt
    from .claims import parse_verdict as _claims_parse_verdict
    from .claims import split_claims as _claims_split_claims
    from .claims import VERDICTS
except Exception:  # pragma: no cover - claims 未就绪时的回退
    _claims_split_claims = None  # type: ignore[assignment]
    _claims_build_verify_prompt = None  # type: ignore[assignment]
    _claims_parse_verdict = None  # type: ignore[assignment]
    VERDICTS = {"SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "UNVERIFIABLE"}


class GenerateClient(Protocol):
    """rag 编排所需的最小客户端协议（OllamaClient 的 generate 子集）。"""

    def generate(
        self,
        prompt: str,
        num_predict: int | None = None,
        temperature: float = 0.0,
        num_ctx: int | None = None,
    ) -> str: ...


class SearchIndex(Protocol):
    """rag 编排所需的最小索引协议（BM25Index.search 子集）。"""

    def search(self, query: str, k: int = 5) -> list[dict[str, Any]]: ...


RAG_PROMPT = """你是一名医学问答助手。请仅依据下面提供的证据回答问题，不要使用证据之外的知识。
回答的每一句话末尾必须用方括号标注所依据的证据 chunk_id，例如 [abc123]。
若证据不足以回答问题，只输出：证据不足，无法回答。

证据：
{evidence}

问题：{question}

回答："""

INSUFFICIENT_ANSWER = "证据不足，无法回答。"


# ---------------------------------------------------------------------------
# claims 回退实现（仅当 .claims 不可用时启用）
# ---------------------------------------------------------------------------
_SENTENCE_SPLIT_RE = re.compile(r"[。！？.!?；;\n]+")


def _fallback_split_claims(answer: str) -> list[str]:
    """按句末标点切分，过滤长度 < 2 的片段（与 SPEC 契约一致）。"""
    if not answer:
        return []
    claims: list[str] = []
    for part in _SENTENCE_SPLIT_RE.split(answer):
        claim = part.strip()
        if len(claim) >= 2:
            claims.append(claim)
    return claims


def _fallback_build_verify_prompt(
    claim: str, evidence_chunks: list[dict[str, Any]]
) -> str:
    """构造判定提示，要求只输出 JSON，证据用 [chunk_id] 标注。"""
    evidence_lines = []
    for chunk in evidence_chunks:
        evidence_lines.append(f"[{chunk.get('chunk_id', '')}] {chunk.get('text', '')}")
    evidence_text = "\n".join(evidence_lines) if evidence_lines else "(无证据)"
    return (
        "你是一名医学事实核查员。请仅依据以下证据判断句子是否成立，"
        "只输出一个 JSON 对象，不要输出任何其他文字。\n"
        'JSON 格式：{"verdict": "SUPPORTED|UNSUPPORTED|CONTRADICTED|UNVERIFIABLE", '
        '"evidence_chunk_ids": ["chunk_id"], "reason": "简要理由"}。\n'
        f"句子：{claim}\n证据：\n{evidence_text}"
    )


def _fallback_parse_verdict(raw: str) -> dict[str, Any]:
    """提取第一个 JSON 对象并校验 verdict（与 SPEC 契约一致）。"""
    fallback: dict[str, Any] = {
        "verdict": "UNVERIFIABLE",
        "evidence_chunk_ids": [],
        "reason": "parse failed",
    }
    if not isinstance(raw, str) or not raw.strip():
        return dict(fallback)
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```\s*$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return dict(fallback)
    try:
        data = json.loads(text[start : end + 1])
    except (ValueError, TypeError):
        return dict(fallback)
    if not isinstance(data, dict):
        return dict(fallback)
    verdict = data.get("verdict")
    if verdict not in VERDICTS:
        return dict(fallback)
    evidence = data.get("evidence_chunk_ids")
    if not isinstance(evidence, list):
        evidence = []
    evidence = [str(item) for item in evidence]
    reason = data.get("reason")
    return {
        "verdict": verdict,
        "evidence_chunk_ids": evidence,
        "reason": str(reason) if reason is not None else "",
    }


def split_claims(answer: str) -> list[str]:
    """回答切句：优先 claims.split_claims，否则内置实现。"""
    if _claims_split_claims is not None:
        return _claims_split_claims(answer)
    return _fallback_split_claims(answer)


def build_verify_prompt(
    claim: str, evidence_chunks: list[dict[str, Any]]
) -> str:
    """构造判定提示：优先 claims.build_verify_prompt，否则内置实现。"""
    if _claims_build_verify_prompt is not None:
        return _claims_build_verify_prompt(claim, evidence_chunks)
    return _fallback_build_verify_prompt(claim, evidence_chunks)


def parse_verdict(raw: str) -> dict[str, Any]:
    """解析判定 JSON：优先 claims.parse_verdict，否则内置实现。"""
    if _claims_parse_verdict is not None:
        return _claims_parse_verdict(raw)
    return _fallback_parse_verdict(raw)


# ---------------------------------------------------------------------------
# RAG 编排
# ---------------------------------------------------------------------------
def _format_evidence(results: list[dict[str, Any]]) -> str:
    """把检索结果格式化为带 [chunk_id] 标注的证据文本。"""
    return "\n".join(f"[{r.get('chunk_id', '')}] {r.get('text', '')}" for r in results)


def answer_question(
    client: GenerateClient,
    index: SearchIndex,
    question: str,
    k: int = 5,
    num_ctx: int = 4096,
    num_predict: int = 512,
    temperature: float = 0.0,
) -> dict[str, Any]:
    """检索 top-k 证据并生成回答；无证据或最高分 <= 0 时直接拒答。

    num_ctx / num_predict / temperature 透传给 client.generate，
    默认与原硬编码行为一致（4096 / 512 / 0.0）。
    """
    results = index.search(question, k=k)
    if not results or results[0].get("score", 0.0) <= 0:
        return {
            "answer": INSUFFICIENT_ANSWER,
            "citations": [],
            "insufficient_evidence": True,
        }
    prompt = RAG_PROMPT.format(
        evidence=_format_evidence(results), question=question
    )
    answer = client.generate(
        prompt, num_predict=num_predict, temperature=temperature, num_ctx=num_ctx
    )
    citations = [
        str(r["chunk_id"]) for r in results if r.get("chunk_id") is not None
    ]
    return {
        "answer": answer,
        "citations": citations,
        "insufficient_evidence": False,
    }


def verify_answer(
    client: GenerateClient,
    index: SearchIndex,
    answer: str,
    k: int = 5,
    num_ctx: int = 4096,
    num_predict: int = 256,
    temperature: float = 0.0,
) -> list[dict[str, Any]]:
    """逐句核查回答：检索证据、判定、解析 verdict，返回每条 claim 的判定。

    num_ctx / num_predict / temperature 透传给 client.generate，
    默认与原硬编码行为一致（4096 / 256 / 0.0）。
    """
    verdicts: list[dict[str, Any]] = []
    for claim in split_claims(answer):
        evidence = index.search(claim, k=k)
        prompt = build_verify_prompt(claim, evidence)
        raw = client.generate(
            prompt, num_predict=num_predict, temperature=temperature, num_ctx=num_ctx
        )
        parsed = parse_verdict(raw)
        verdicts.append({
            "claim": claim,
            "verdict": parsed.get("verdict", "UNVERIFIABLE"),
            "evidence_chunk_ids": parsed.get("evidence_chunk_ids", []),
            "reason": parsed.get("reason", ""),
        })
    return verdicts


__all__ = [
    "RAG_PROMPT",
    "INSUFFICIENT_ANSWER",
    "VERDICTS",
    "answer_question",
    "verify_answer",
    "split_claims",
    "build_verify_prompt",
    "parse_verdict",
]
