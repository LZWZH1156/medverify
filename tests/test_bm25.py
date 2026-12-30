"""bm25.py 单元测试（离线、标准库 + pytest）。"""

from medverify.bm25 import BM25Index, build_index, tokenize


def test_tokenize_chinese_bigram():
    assert tokenize("头痛发热") == ["头痛", "痛发", "发热"]
    assert tokenize("我") == ["我"]


def test_tokenize_english_lowercase():
    assert tokenize("Headache FEVER pain") == ["headache", "fever", "pain"]
    assert tokenize("HbA1c 12.5") == ["hba1c", "12", "5"]


def test_tokenize_punctuation_dropped():
    assert tokenize("头痛，fever！") == ["头痛", "fever"]
    assert tokenize("") == []
    assert tokenize("！？。") == []


def test_empty_index_returns_empty():
    assert BM25Index([]).search("头痛") == []
    assert build_index([]).search("fever") == []


def test_k_non_positive_returns_empty():
    index = BM25Index([{"chunk_id": "c1", "doc_id": 1, "text": "头痛发热"}])
    assert index.search("头痛", k=0) == []
    assert index.search("头痛", k=-3) == []


def test_relevant_chunk_ranked_first():
    chunks = [
        {"chunk_id": "c1", "doc_id": 1, "text": "头痛发热是感冒的常见症状"},
        {"chunk_id": "c2", "doc_id": 1, "text": "糖尿病患者需要监测血糖水平"},
        {"chunk_id": "c3", "doc_id": 2, "text": "高血压患者应低盐饮食并定期复查"},
    ]
    results = BM25Index(chunks).search("头痛发热", k=3)
    assert results, "应有检索结果"
    assert results[0]["chunk_id"] == "c1"
    assert all("text" in r and "score" in r and "doc_id" in r for r in results)


def test_scores_non_negative_and_sorted_desc():
    chunks = [
        {"chunk_id": "c1", "doc_id": 1, "text": "fever headache pain"},
        {"chunk_id": "c2", "doc_id": 1, "text": "fever fever fever"},
        {"chunk_id": "c3", "doc_id": 1, "text": "unrelated diabetes"},
    ]
    results = BM25Index(chunks).search("fever", k=3)
    assert results
    assert all(r["score"] >= 0 for r in results)
    assert [r["score"] for r in results] == sorted((r["score"] for r in results), reverse=True)


def test_build_index_returns_bm25_index():
    index = build_index([{"chunk_id": "c1", "doc_id": 1, "text": "头痛"}])
    assert isinstance(index, BM25Index)
    assert index.search("头痛", k=1)[0]["chunk_id"] == "c1"
