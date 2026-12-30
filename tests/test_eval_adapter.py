"""eval_adapter 的离线单元测试。"""

from __future__ import annotations

import importlib.util
import sys
from typing import Any

import pytest

from medverify import eval_adapter

MEDEVAL_AVAILABLE = importlib.util.find_spec("medeval") is not None
requires_medeval = pytest.mark.skipif(
    not MEDEVAL_AVAILABLE, reason="medeval not installed"
)

ITEMS: list[dict[str, Any]] = [
    {"query": "q1", "retrieved": ["c1", "c2", "c3"], "relevant": ["c1", "c3"]},
    {"query": "q2", "retrieved": ["c4", "c5"], "relevant": ["c9"]},
    {"query": "q3", "retrieved": ["c1"], "relevant": ["c1"]},
]


def _verdicts() -> list[dict[str, Any]]:
    return [
        {"claim": "a", "verdict": "SUPPORTED", "evidence_chunk_ids": ["c1"], "reason": ""},
        {"claim": "b", "verdict": "SUPPORTED", "evidence_chunk_ids": ["c2"], "reason": ""},
        {"claim": "c", "verdict": "UNSUPPORTED", "evidence_chunk_ids": [], "reason": ""},
        {"claim": "d", "verdict": "CONTRADICTED", "evidence_chunk_ids": ["c1"], "reason": ""},
        {"claim": "e", "verdict": "UNVERIFIABLE", "evidence_chunk_ids": [], "reason": ""},
    ]


class TestVerdictStats:
    def test_counts_and_trust_score(self) -> None:
        stats = eval_adapter.verdict_stats(_verdicts())
        assert stats["SUPPORTED"] == 2
        assert stats["UNSUPPORTED"] == 1
        assert stats["CONTRADICTED"] == 1
        assert stats["UNVERIFIABLE"] == 1
        assert stats["total"] == 5
        assert stats["supported"] == 2
        assert stats["trust_score"] == pytest.approx(2 / 5)
        assert stats["counts"] == {
            "SUPPORTED": 2,
            "UNSUPPORTED": 1,
            "CONTRADICTED": 1,
            "UNVERIFIABLE": 1,
        }

    def test_empty_input(self) -> None:
        stats = eval_adapter.verdict_stats([])
        assert stats["total"] == 0
        assert stats["supported"] == 0
        assert stats["trust_score"] == 0.0
        assert stats["counts"] == {
            "SUPPORTED": 0,
            "UNSUPPORTED": 0,
            "CONTRADICTED": 0,
            "UNVERIFIABLE": 0,
        }
        assert "UNKNOWN" not in stats

    def test_plain_string_labels(self) -> None:
        stats = eval_adapter.verdict_stats(["supported", "UNVERIFIABLE", "CONTRADICTED"])
        assert stats["SUPPORTED"] == 1
        assert stats["UNVERIFIABLE"] == 1
        assert stats["CONTRADICTED"] == 1
        assert stats["trust_score"] == pytest.approx(1 / 3)

    def test_all_supported(self) -> None:
        stats = eval_adapter.verdict_stats([{"verdict": "SUPPORTED"}] * 3)
        assert stats["trust_score"] == 1.0

    def test_unknown_labels_counted_in_total(self) -> None:
        stats = eval_adapter.verdict_stats(["SUPPORTED", "BOGUS", {"verdict": ""}, 42])
        assert stats["total"] == 4
        assert stats["SUPPORTED"] == 1
        assert stats["UNKNOWN"] == 3
        assert stats["trust_score"] == pytest.approx(1 / 4)


@requires_medeval
class TestRetrievalEval:
    def test_ks_and_structure(self) -> None:
        result = eval_adapter.retrieval_eval(ITEMS)
        assert result["ks"] == [1, 3, 5]
        assert result["n_queries"] == 3
        assert len(result["per_query"]) == 3
        for key in ("recall@1", "recall@3", "recall@5", "precision@1", "hit@1", "ndcg@5", "mrr"):
            assert key in result["mean"], key
        assert 0.0 <= result["mean"]["recall@5"] <= 1.0

    def test_recall_at_5_matches_hand_computed(self) -> None:
        result = eval_adapter.retrieval_eval(ITEMS)
        # q1: 2/2 in top 5, q2: 0, q3: 1/1 -> mean 1.0
        assert result["mean"]["recall@5"] == pytest.approx((1.0 + 0.0 + 1.0) / 3)

    def test_relevance_dict_form(self) -> None:
        items = [{"query": "q", "retrieved": ["a", "b"], "relevance": {"b": 2, "a": 1}}]
        result = eval_adapter.retrieval_eval(items)
        assert result["n_queries"] == 1
        assert result["per_query"][0]["hit@1"] == 1.0

    def test_empty_items_raise_value_error(self) -> None:
        with pytest.raises(ValueError):
            eval_adapter.retrieval_eval([])


@requires_medeval
class TestGsbEval:
    def test_string_verdicts(self) -> None:
        result = eval_adapter.gsb_eval(["A", "A", "B", "tie", "A"])
        assert result["n"] == 5
        assert result["A"] == 3
        assert result["B"] == 1
        assert result["tie"] == 1
        assert result["win_rate_A"] == pytest.approx(3 / 5)

    def test_mapping_and_case_insensitive(self) -> None:
        result = eval_adapter.gsb_eval([{"verdict": "a"}, {"winner": "B"}, {"verdict": "Tie"}])
        assert result["A"] == 1
        assert result["B"] == 1
        assert result["tie"] == 1

    def test_empty_pairs_raise_value_error(self) -> None:
        with pytest.raises(ValueError):
            eval_adapter.gsb_eval([])


@pytest.mark.skipif(MEDEVAL_AVAILABLE, reason="medeval is installed")
class TestMedevalUnavailable:
    def test_retrieval_eval_raises(self) -> None:
        with pytest.raises(RuntimeError, match="medeval not installed"):
            eval_adapter.retrieval_eval(ITEMS)

    def test_gsb_eval_raises(self) -> None:
        with pytest.raises(RuntimeError, match="medeval not installed"):
            eval_adapter.gsb_eval(["A"])

    def test_verdict_stats_still_works(self) -> None:
        assert eval_adapter.verdict_stats(["SUPPORTED"]) ["trust_score"] == 1.0


def test_medeval_available_flag_consistent() -> None:
    if MEDEVAL_AVAILABLE:
        assert eval_adapter._MEDEVAL_AVAILABLE is True
        assert eval_adapter.medeval is not None
    else:
        assert eval_adapter._MEDEVAL_AVAILABLE is False


def test_sys_import_state_unchanged() -> None:
    # 适配层不应向 sys.modules 之外产生副作用；medeval 可导入时应已缓存
    if MEDEVAL_AVAILABLE:
        assert "medeval" in sys.modules
