"""test_rag.py：用 fake client 离线验证 rag.answer_question / verify_answer。

覆盖：无证据/最高分<=0 拒答且不调用模型；有证据时组装 prompt 调用
generate 并返回 citations；verify 逐句核查、解析 verdict、解析失败回退
UNVERIFIABLE；claims 模块未就绪时回退实现的行为。

不依赖真实 Ollama、store、claims 或 eval_adapter；index 直接构造
BM25Index，client 为内存 fake。
"""

from __future__ import annotations

import json

import pytest

from medverify.bm25 import BM25Index, build_index
from medverify import rag

CHUNKS = [
    {
        "chunk_id": "c1",
        "doc_id": 1,
        "text": "阿司匹林是常用的解热镇痛药，用于缓解头痛和发热。",
    },
    {
        "chunk_id": "c2",
        "doc_id": 1,
        "text": "阿司匹林可能引起胃肠道出血，服用时应注意观察。",
    },
    {
        "chunk_id": "c3",
        "doc_id": 2,
        "text": "糖尿病患者应定期监测血糖并控制饮食。",
    },
]


class FakeClient:
    """记录调用、返回预置文本的 fake client。"""

    def __init__(self, answers: list[str] | None = None) -> None:
        self.answers = list(answers or [])
        self.calls: list[dict] = []

    def generate(self, prompt: str, num_predict: int = 512, temperature: float = 0.0, num_ctx: int = 4096) -> str:
        self.calls.append(
            {"prompt": prompt, "num_predict": num_predict, "temperature": temperature, "num_ctx": num_ctx}
        )
        if self.answers:
            return self.answers.pop(0)
        return "阿司匹林可用于缓解头痛 [c1]。"


@pytest.fixture()
def index() -> BM25Index:
    return build_index(CHUNKS)


class _ZeroScoreIndex:
    """返回最高分为 0 的假索引。"""

    def search(self, query: str, k: int = 5) -> list[dict]:
        return [{"chunk_id": "c0", "doc_id": 1, "text": "无关文本", "score": 0.0}]


class _EmptyIndex:
    def search(self, query: str, k: int = 5) -> list[dict]:
        return []


# ---------------------------------------------------------------------------
# answer_question
# ---------------------------------------------------------------------------
def test_answer_question_happy_path(index: BM25Index) -> None:
    client = FakeClient(["阿司匹林可用于缓解头痛 [c1]。"])
    result = rag.answer_question(client, index, "阿司匹林有什么用？")
    assert result["insufficient_evidence"] is False
    assert result["answer"] == "阿司匹林可用于缓解头痛 [c1]。"
    assert result["citations"] == ["c1", "c2"] or set(result["citations"]) <= {"c1", "c2", "c3"}
    assert len(client.calls) == 1
    prompt = client.calls[0]["prompt"]
    assert "阿司匹林有什么用？" in prompt
    assert "[c1]" in prompt or "[c2]" in prompt  # 证据以 [chunk_id] 标注


def test_answer_question_no_results_returns_insufficient() -> None:
    client = FakeClient()
    result = rag.answer_question(client, _EmptyIndex(), "完全无关的问题")
    assert result == {
        "answer": "证据不足，无法回答。",
        "citations": [],
        "insufficient_evidence": True,
    }
    assert client.calls == []  # 不调用模型


def test_answer_question_zero_score_returns_insufficient() -> None:
    client = FakeClient()
    result = rag.answer_question(client, _ZeroScoreIndex(), "问题")
    assert result["insufficient_evidence"] is True
    assert result["answer"] == "证据不足，无法回答。"
    assert result["citations"] == []
    assert client.calls == []


def test_answer_question_empty_index_returns_insufficient() -> None:
    client = FakeClient()
    result = rag.answer_question(client, build_index([]), "阿司匹林")
    assert result["insufficient_evidence"] is True
    assert client.calls == []


def test_rag_prompt_requires_evidence_only_and_citations() -> None:
    assert "仅依据" in rag.RAG_PROMPT or "证据" in rag.RAG_PROMPT
    assert "{evidence}" in rag.RAG_PROMPT
    assert "{question}" in rag.RAG_PROMPT
    assert "证据不足，无法回答" in rag.RAG_PROMPT


# ---------------------------------------------------------------------------
# verify_answer
# ---------------------------------------------------------------------------
def test_verify_answer_supported_and_params(index: BM25Index) -> None:
    client = FakeClient(
        [
            json.dumps(
                {
                    "verdict": "SUPPORTED",
                    "evidence_chunk_ids": ["c1"],
                    "reason": "证据明确说明",
                }
            )
        ]
    )
    verdicts = rag.verify_answer(client, index, "阿司匹林可缓解头痛。")
    assert len(verdicts) == 1
    assert verdicts[0]["claim"] == "阿司匹林可缓解头痛"
    assert verdicts[0]["verdict"] == "SUPPORTED"
    assert verdicts[0]["evidence_chunk_ids"] == ["c1"]
    assert verdicts[0]["reason"] == "证据明确说明"
    assert len(client.calls) == 1
    assert client.calls[0]["num_predict"] == 256
    assert client.calls[0]["temperature"] == 0.0
    assert "[c1]" in client.calls[0]["prompt"] or "[c2]" in client.calls[0]["prompt"]


def test_verify_answer_multiple_claims(index: BM25Index) -> None:
    client = FakeClient(
        [
            json.dumps({"verdict": "SUPPORTED", "evidence_chunk_ids": ["c1"], "reason": "ok"}),
            json.dumps({"verdict": "CONTRADICTED", "evidence_chunk_ids": [], "reason": "与证据矛盾"}),
        ]
    )
    verdicts = rag.verify_answer(client, index, "阿司匹林可缓解头痛。糖尿病患者要控制饮食！")
    assert [v["claim"] for v in verdicts] == ["阿司匹林可缓解头痛", "糖尿病患者要控制饮食"]
    assert [v["verdict"] for v in verdicts] == ["SUPPORTED", "CONTRADICTED"]
    assert len(client.calls) == 2


def test_verify_answer_parse_failure_falls_back(index: BM25Index) -> None:
    client = FakeClient(["这不是 JSON"])
    verdicts = rag.verify_answer(client, index, "阿司匹林可缓解头痛。")
    assert len(verdicts) == 1
    assert verdicts[0]["verdict"] == "UNVERIFIABLE"
    assert verdicts[0]["evidence_chunk_ids"] == []
    assert verdicts[0]["reason"] == "parse failed"


def test_verify_answer_fenced_json(index: BM25Index) -> None:
    client = FakeClient(
        [
            '```json\n{"verdict": "UNSUPPORTED", "evidence_chunk_ids": [], "reason": "证据未提及"}\n```'
        ]
    )
    verdicts = rag.verify_answer(client, index, "阿司匹林可治疗癌症。")
    assert verdicts[0]["verdict"] == "UNSUPPORTED"
    assert verdicts[0]["reason"] == "证据未提及"


def test_verify_answer_empty_text(index: BM25Index) -> None:
    client = FakeClient()
    assert rag.verify_answer(client, index, "") == []
    assert client.calls == []


def test_verify_answer_bad_verdict_falls_back(index: BM25Index) -> None:
    client = FakeClient(
        [json.dumps({"verdict": "MAYBE", "evidence_chunk_ids": ["c1"], "reason": "x"})]
    )
    verdicts = rag.verify_answer(client, index, "阿司匹林可缓解头痛。")
    assert verdicts[0]["verdict"] == "UNVERIFIABLE"


# ---------------------------------------------------------------------------
# 回退 claims 行为（claims 模块未就绪时由 rag 内置实现提供）
# ---------------------------------------------------------------------------
def test_split_claims_fallback_filters_short() -> None:
    claims = rag.split_claims("第一句。第二句！短。\n第三句")
    assert claims == ["第一句", "第二句", "第三句"]


def test_parse_verdict_fallback_no_json() -> None:
    parsed = rag.parse_verdict("没有 JSON")
    assert parsed == {"verdict": "UNVERIFIABLE", "evidence_chunk_ids": [], "reason": "parse failed"}


def test_build_verify_prompt_marks_evidence() -> None:
    prompt = rag.build_verify_prompt("阿司匹林可缓解头痛。", CHUNKS[:1])
    assert "[c1]" in prompt
    assert "阿司匹林可缓解头痛" in prompt
