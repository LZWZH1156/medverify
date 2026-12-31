"""分任务预算（generation / verification）与 base_url 配置化测试。"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from medverify import cli, rag
from medverify.bm25 import build_index
from medverify.ollama_client import OllamaClient


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class RecordingClient:
    """记录 generate 调用 kwargs 的 fake client。"""

    def __init__(self, answers: list[str] | None = None):
        self.answers = list(answers or [])
        self.calls: list[dict] = []

    def generate(self, prompt, num_predict=None, temperature=0.0, num_ctx=None):
        self.calls.append(
            {
                "prompt": prompt,
                "num_predict": num_predict,
                "temperature": temperature,
                "num_ctx": num_ctx,
            }
        )
        return self.answers.pop(0) if self.answers else "阿司匹林可缓解头痛 [c1]。"


CHUNKS = [
    {"chunk_id": "c1", "doc_id": 1, "text": "阿司匹林是常用的解热镇痛药，用于缓解头痛和发热。"},
]


def _write_config(tmp_path, text: str):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(text, encoding="utf-8")
    return cfg


# ---------------------------------------------------------------------------
# config 段解析 / 回退
# ---------------------------------------------------------------------------
def test_budget_section_missing_section_falls_back_to_defaults():
    config = dict(cli.DEFAULT_CONFIG)
    assert cli._budget_section(config, "generation") == {"num_ctx": 4096, "num_predict": 512, "temperature": 0.0}
    assert cli._budget_section(config, "verification") == {"num_ctx": 4096, "num_predict": 256, "temperature": 0.0}
    # 完全无段的空配置同样回退
    assert cli._budget_section({}, "generation")["num_predict"] == 512
    assert cli._budget_section({}, "verification")["num_predict"] == 256


def test_budget_section_missing_keys_fall_back_individually():
    config = {"generation": {"num_ctx": 2048}, "verification": {"num_predict": 128}}
    gen = cli._budget_section(config, "generation")
    assert gen == {"num_ctx": 2048, "num_predict": 512, "temperature": 0.0}
    ver = cli._budget_section(config, "verification")
    assert ver == {"num_ctx": 4096, "num_predict": 128, "temperature": 0.0}
    # 段非 dict / 键非法也不崩
    assert cli._budget_section({"generation": "oops"}, "generation")["num_ctx"] == 4096
    assert cli._budget_section({"generation": {"num_ctx": "abc"}}, "generation")["num_ctx"] == 4096


def test_budget_section_parses_custom_values():
    config = {
        "generation": {"num_ctx": 8192, "num_predict": 1024, "temperature": 0.3},
        "verification": {"num_ctx": 2048, "num_predict": 128, "temperature": 0.1},
    }
    assert cli._budget_section(config, "generation") == {"num_ctx": 8192, "num_predict": 1024, "temperature": 0.3}
    assert cli._budget_section(config, "verification") == {"num_ctx": 2048, "num_predict": 128, "temperature": 0.1}


def test_load_config_missing_file_uses_defaults_with_sections(tmp_path):
    loaded = cli.load_config(tmp_path / "nope.yaml")
    assert loaded["generation"]["num_predict"] == 512
    assert loaded["verification"]["num_predict"] == 256
    assert loaded["base_url"] == "http://127.0.0.1:11434"


def test_load_config_parses_yaml_sections_and_keeps_top_level(tmp_path):
    cfg = _write_config(
        tmp_path,
        "model: neuro-qwen:latest\nbase_url: http://127.0.0.1:11434\nport: 8765\n"
        "daily_call_cap: 1000\ndata_dir: ./data\ndb_path: medverify.db\n"
        "generation:\n  num_ctx: 8192\n  num_predict: 1024\n  temperature: 0.3\n"
        "verification:\n  num_ctx: 2048\n  num_predict: 128\n  temperature: 0.0\n",
    )
    loaded = cli.load_config(cfg)
    assert loaded["generation"] == {"num_ctx": 8192, "num_predict": 1024, "temperature": 0.3}
    assert loaded["verification"] == {"num_ctx": 2048, "num_predict": 128, "temperature": 0.0}
    assert loaded["base_url"] == "http://127.0.0.1:11434"
    assert loaded["port"] == 8765


def test_load_config_missing_section_still_loads(tmp_path):
    cfg = _write_config(tmp_path, "model: neuro-qwen:latest\nbase_url: http://127.0.0.1:11434\n")
    loaded = cli.load_config(cfg)
    assert cli._budget_section(loaded, "generation")["num_predict"] == 512
    assert cli._budget_section(loaded, "verification")["num_predict"] == 256


# ---------------------------------------------------------------------------
# OllamaClient 实例级默认值
# ---------------------------------------------------------------------------
def test_client_generate_uses_instance_defaults():
    client = OllamaClient(num_ctx=2048, num_predict=128)
    with patch(
        "medverify.ollama_client.requests.post",
        return_value=FakeResponse(200, {"response": "ok"}),
    ) as post:
        assert client.generate("hi") == "ok"
    assert post.call_args.kwargs["json"]["options"] == {
        "num_predict": 128, "temperature": 0.0, "num_ctx": 2048,
    }


def test_client_chat_uses_instance_defaults():
    client = OllamaClient(num_ctx=8192, num_predict=1024)
    with patch(
        "medverify.ollama_client.requests.post",
        return_value=FakeResponse(200, {"message": {"content": "ok"}}),
    ) as post:
        assert client.chat([{"role": "user", "content": "hi"}]) == "ok"
    assert post.call_args.kwargs["json"]["options"]["num_ctx"] == 8192
    assert post.call_args.kwargs["json"]["options"]["num_predict"] == 1024


def test_client_generate_explicit_args_override_instance_defaults():
    client = OllamaClient(num_ctx=2048, num_predict=128)
    with patch(
        "medverify.ollama_client.requests.post",
        return_value=FakeResponse(200, {"response": "ok"}),
    ) as post:
        client.generate("hi", num_predict=64, num_ctx=1024)
    assert post.call_args.kwargs["json"]["options"] == {
        "num_predict": 64, "temperature": 0.0, "num_ctx": 1024,
    }


def test_client_generate_legacy_defaults_without_instance_settings():
    client = OllamaClient()
    with patch(
        "medverify.ollama_client.requests.post",
        return_value=FakeResponse(200, {"response": "ok"}),
    ) as post:
        client.generate("hi")
    assert post.call_args.kwargs["json"]["options"] == {
        "num_predict": 512, "temperature": 0.0, "num_ctx": 4096,
    }


# ---------------------------------------------------------------------------
# rag 透传
# ---------------------------------------------------------------------------
def test_answer_question_passes_budget_to_generate():
    index = build_index(CHUNKS)
    fake = RecordingClient(["阿司匹林可缓解头痛 [c1]。"])
    rag.answer_question(
        fake, index, "阿司匹林有什么用？", num_ctx=8192, num_predict=1024, temperature=0.2
    )
    assert len(fake.calls) == 1
    assert fake.calls[0]["num_ctx"] == 8192
    assert fake.calls[0]["num_predict"] == 1024
    assert fake.calls[0]["temperature"] == 0.2


def test_answer_question_default_budget():
    index = build_index(CHUNKS)
    fake = RecordingClient(["阿司匹林可缓解头痛 [c1]。"])
    rag.answer_question(fake, index, "阿司匹林有什么用？")
    assert fake.calls[0]["num_ctx"] == 4096
    assert fake.calls[0]["num_predict"] == 512
    assert fake.calls[0]["temperature"] == 0.0


def test_verify_answer_passes_budget_to_generate():
    index = build_index(CHUNKS)
    verdict = json.dumps({"verdict": "SUPPORTED", "evidence_chunk_ids": ["c1"], "reason": "ok"})
    fake = RecordingClient([verdict])
    rag.verify_answer(
        fake, index, "阿司匹林可缓解头痛。", num_ctx=2048, num_predict=128, temperature=0.1
    )
    assert len(fake.calls) == 1
    assert fake.calls[0]["num_ctx"] == 2048
    assert fake.calls[0]["num_predict"] == 128
    assert fake.calls[0]["temperature"] == 0.1


def test_verify_answer_default_budget_is_256():
    index = build_index(CHUNKS)
    verdict = json.dumps({"verdict": "SUPPORTED", "evidence_chunk_ids": ["c1"], "reason": "ok"})
    fake = RecordingClient([verdict])
    rag.verify_answer(fake, index, "阿司匹林可缓解头痛。")
    assert fake.calls[0]["num_ctx"] == 4096
    assert fake.calls[0]["num_predict"] == 256
    assert fake.calls[0]["temperature"] == 0.0


# ---------------------------------------------------------------------------
# cli 层：_make_client 预算、doctor 打印预算行
# ---------------------------------------------------------------------------
def test_make_client_applies_base_url_and_generation_budget():
    config = dict(cli.DEFAULT_CONFIG)
    config["base_url"] = "http://127.0.0.1:9999"
    config["generation"] = {"num_ctx": 8192, "num_predict": 1024, "temperature": 0.3}
    client = cli._make_client(config)
    assert client.base_url == "http://127.0.0.1:9999"
    assert client.num_ctx == 8192
    assert client.num_predict == 1024


def test_make_client_for_verification_overrides_instance_budget():
    config = dict(cli.DEFAULT_CONFIG)
    config["verification"] = {"num_ctx": 2048, "num_predict": 128, "temperature": 0.0}
    client = cli._make_client_for(config, "verification")
    assert client.num_ctx == 2048
    assert client.num_predict == 128


def test_doctor_prints_budget_line_with_defaults(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))

    class _Resp:
        status_code = 200

        def json(self):
            return {"models": [{"name": "neuro-qwen:latest"}]}

    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp())
    code = cli.main(["--config", str(tmp_path / "nope.yaml"), "doctor"])
    out = capsys.readouterr().out
    assert code == 0
    assert "[PASS] budgets - generation num_ctx=4096/num_predict=512 verification num_ctx=4096/num_predict=256" in out


def test_doctor_prints_budget_line_from_config(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    cfg = _write_config(
        tmp_path,
        "generation:\n  num_ctx: 8192\n  num_predict: 1024\n  temperature: 0.0\n"
        "verification:\n  num_ctx: 2048\n  num_predict: 128\n  temperature: 0.0\n",
    )

    class _Resp:
        status_code = 200

        def json(self):
            return {"models": [{"name": "neuro-qwen:latest"}]}

    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp())
    code = cli.main(["--config", str(cfg), "doctor"])
    out = capsys.readouterr().out
    assert code == 0
    assert "[PASS] budgets - generation num_ctx=8192/num_predict=1024 verification num_ctx=2048/num_predict=128" in out