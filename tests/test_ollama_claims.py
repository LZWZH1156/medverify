"""ollama_client 与 claims 的离线测试：mock requests，不联网。"""

from __future__ import annotations

import time
from unittest.mock import patch

import pytest
import requests

from medverify.claims import VERDICTS, build_verify_prompt, parse_verdict, split_claims
from medverify.ollama_client import OllamaClient, OllamaError


class FakeResponse:
    """最小的 requests.Response 替身。"""

    def __init__(self, status_code: int = 200, payload=None, json_error: bool = False) -> None:
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("no json")
        return self._payload


def make_client(**kwargs) -> OllamaClient:
    return OllamaClient(base_url="http://127.0.0.1:11434", model="neuro-qwen:latest", **kwargs)


# ---------------------------------------------------------------- generate

def test_generate_success_returns_response_field():
    client = make_client()
    with patch("medverify.ollama_client.requests.post", return_value=FakeResponse(200, {"response": "hello"})) as post:
        result = client.generate("hi", num_predict=128, temperature=0.1, num_ctx=2048)
    assert result == "hello"
    args, kwargs = post.call_args
    assert args[0] == "http://127.0.0.1:11434/api/generate"
    assert kwargs["json"]["model"] == "neuro-qwen:latest"
    assert kwargs["json"]["prompt"] == "hi"
    assert kwargs["json"]["stream"] is False
    assert kwargs["json"]["options"] == {"num_predict": 128, "temperature": 0.1, "num_ctx": 2048}


def test_generate_http_error_raises_ollama_error():
    client = make_client()
    with patch("medverify.ollama_client.requests.post", return_value=FakeResponse(500, {})):
        with pytest.raises(OllamaError):
            client.generate("hi")


def test_generate_connection_error_raises_ollama_error():
    client = make_client()
    with patch("medverify.ollama_client.requests.post", side_effect=requests.ConnectionError("down")):
        with pytest.raises(OllamaError):
            client.generate("hi")


def test_generate_missing_response_field_raises():
    client = make_client()
    with patch("medverify.ollama_client.requests.post", return_value=FakeResponse(200, {})):
        with pytest.raises(OllamaError):
            client.generate("hi")


def test_generate_invalid_json_raises():
    client = make_client()
    with patch("medverify.ollama_client.requests.post", return_value=FakeResponse(200, json_error=True)):
        with pytest.raises(OllamaError):
            client.generate("hi")


# ---------------------------------------------------------------- chat

def test_chat_success_returns_content():
    client = make_client()
    with patch(
        "medverify.ollama_client.requests.post",
        return_value=FakeResponse(200, {"message": {"role": "assistant", "content": "ok"}}),
    ) as post:
        assert client.chat([{"role": "user", "content": "hi"}]) == "ok"
    assert post.call_args.args[0].endswith("/api/chat")


def test_chat_missing_content_raises():
    client = make_client()
    with patch("medverify.ollama_client.requests.post", return_value=FakeResponse(200, {"message": {}})):
        with pytest.raises(OllamaError):
            client.chat([{"role": "user", "content": "hi"}])


# ---------------------------------------------------------------- health

def test_health_true_when_model_listed():
    client = make_client()
    payload = {"models": [{"name": "neuro-qwen:latest"}]}
    with patch("medverify.ollama_client.requests.get", return_value=FakeResponse(200, payload)):
        assert client.health() is True


def test_health_false_when_model_missing_or_bad_status():
    client = make_client()
    with patch("medverify.ollama_client.requests.get", return_value=FakeResponse(200, {"models": []})):
        assert client.health() is False
    with patch("medverify.ollama_client.requests.get", return_value=FakeResponse(503, {})):
        assert client.health() is False


def test_health_false_on_request_exception():
    client = make_client()
    with patch("medverify.ollama_client.requests.get", side_effect=requests.Timeout()):
        assert client.health() is False


# ---------------------------------------------------------------- 熔断

def test_circuit_opens_after_three_consecutive_failures():
    client = make_client()
    with patch("medverify.ollama_client.requests.post", return_value=FakeResponse(500, {})) as post:
        for _ in range(3):
            with pytest.raises(OllamaError):
                client.generate("hi")
        assert post.call_count == 3
        # 第四次直接熔断，不再发请求。
        with pytest.raises(OllamaError, match="circuit open"):
            client.generate("hi")
        assert post.call_count == 3


def test_circuit_resets_on_success():
    client = make_client()
    responses = [
        FakeResponse(500, {}),
        FakeResponse(500, {}),
        FakeResponse(200, {"response": "ok"}),
        FakeResponse(500, {}),
        FakeResponse(500, {}),
    ]
    with patch("medverify.ollama_client.requests.post", side_effect=responses):
        for _ in range(2):
            with pytest.raises(OllamaError):
                client.generate("hi")
        assert client.generate("hi") == "ok"
        for _ in range(2):
            with pytest.raises(OllamaError):
                client.generate("hi")
        # 失败计数已重置，尚未熔断：下一次仍会真正发请求。
        assert client._circuit_opened_at is None


def test_circuit_half_open_after_cooldown():
    client = make_client()
    with patch("medverify.ollama_client.requests.post", return_value=FakeResponse(500, {})):
        for _ in range(3):
            with pytest.raises(OllamaError):
                client.generate("hi")
    # 模拟冷却期已过。
    client._circuit_opened_at = time.monotonic() - 31
    with patch("medverify.ollama_client.requests.post", return_value=FakeResponse(200, {"response": "recovered"})):
        assert client.generate("hi") == "recovered"


# ---------------------------------------------------------------- split_claims

def test_split_claims_chinese_punctuation():
    assert split_claims("发烧是感染的常见症状。咳嗽也可能出现！") == ["发烧是感染的常见症状", "咳嗽也可能出现"]
    assert split_claims("血压升高？需要就医；不要自行停药。") == ["血压升高", "需要就医", "不要自行停药"]


def test_split_claims_english_punctuation_and_newlines():
    assert split_claims("Fever is common. Cough may appear!\nRest is advised?") == [
        "Fever is common", "Cough may appear", "Rest is advised",
    ]
    assert split_claims("one; two: three") == ["one", "two: three"]


def test_split_claims_filters_short_fragments():
    assert split_claims("好。ab。x。") == ["ab"]
    assert split_claims("") == []
    assert split_claims("。。。。") == []


# ---------------------------------------------------------------- parse_verdict

def test_parse_verdict_plain_json():
    raw = '{"verdict": "SUPPORTED", "evidence_chunk_ids": ["c1"], "reason": "ok"}'
    assert parse_verdict(raw) == {"verdict": "SUPPORTED", "evidence_chunk_ids": ["c1"], "reason": "ok"}


def test_parse_verdict_tolerates_json_fence_and_noise():
    raw = ("判定结果如下：\n```json\n"
           '{"verdict": "CONTRADICTED", "evidence_chunk_ids": ["c2", "c3"], "reason": "与证据矛盾"}'
           "\n```\n以上为最终结论。")
    assert parse_verdict(raw) == {"verdict": "CONTRADICTED", "evidence_chunk_ids": ["c2", "c3"], "reason": "与证据矛盾"}


def test_parse_verdict_tolerates_plain_fence_and_trailing_noise():
    raw = 'prefix ```{ "verdict": "UNSUPPORTED", "reason": "未提及" }``` suffix'
    assert parse_verdict(raw) == {"verdict": "UNSUPPORTED", "evidence_chunk_ids": [], "reason": "未提及"}


def test_parse_verdict_handles_braces_inside_reason_string():
    raw = 'noise {"verdict": "SUPPORTED", "evidence_chunk_ids": [], "reason": "含 {括号} 的理由"} tail'
    assert parse_verdict(raw)["reason"] == "含 {括号} 的理由"


def test_parse_verdict_invalid_verdict_degrades_to_unverifiable():
    raw = '{"verdict": "MAYBE", "evidence_chunk_ids": ["c1"], "reason": "x"}'
    assert parse_verdict(raw) == {"verdict": "UNVERIFIABLE", "evidence_chunk_ids": [], "reason": "parse failed"}
    # 小写 verdict 也不在枚举内。
    assert parse_verdict('{"verdict": "supported"}')["verdict"] == "UNVERIFIABLE"


def test_parse_verdict_unparseable_degrades_to_unverifiable():
    fallback = {"verdict": "UNVERIFIABLE", "evidence_chunk_ids": [], "reason": "parse failed"}
    assert parse_verdict("not json at all") == fallback
    assert parse_verdict("") == fallback
    assert parse_verdict("```json\n{broken\n```") == fallback


def test_parse_verdict_defaults_for_missing_optional_fields():
    assert parse_verdict('{"verdict": "UNVERIFIABLE"}') == {"verdict": "UNVERIFIABLE", "evidence_chunk_ids": [], "reason": ""}
    assert parse_verdict('{"verdict": "SUPPORTED", "evidence_chunk_ids": "c1"}')["evidence_chunk_ids"] == []
    assert set(VERDICTS) == {"SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "UNVERIFIABLE"}


# ---------------------------------------------------------------- build_verify_prompt

def test_build_verify_prompt_marks_evidence_with_chunk_ids():
    prompt = build_verify_prompt(
        "阿司匹林可缓解头痛。",
        [{"chunk_id": "abc123", "text": "阿司匹林是一种解热镇痛药。"}],
    )
    assert "阿司匹林可缓解头痛。" in prompt
    assert "[abc123] 阿司匹林是一种解热镇痛药。" in prompt
    assert "evidence_chunk_ids" in prompt
    assert "只输出" in prompt
    assert "JSON" in prompt


def test_build_verify_prompt_without_evidence():
    prompt = build_verify_prompt("某主张", [])
    assert "某主张" in prompt
    assert "无" in prompt
