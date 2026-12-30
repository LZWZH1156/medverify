"""CLI 层测试：doctor 退出码、status、serve 绑定地址。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from medverify import cli


def _run_cli(argv, monkeypatch, tmp_path):
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["medverify", *argv])
    return cli.main()


def test_status_no_runs(monkeypatch, tmp_path, capsys):
    code = _run_cli(["status"], monkeypatch, tmp_path)
    out = capsys.readouterr().out
    assert code == 0
    assert "no unfinished runs" in out


def test_doctor_returns_int(monkeypatch, tmp_path, capsys):
    # doctor 依赖本机 Ollama；只断言返回 0/1 且打印了全部检查行
    code = _run_cli(["doctor"], monkeypatch, tmp_path)
    out = capsys.readouterr().out
    assert code in (0, 1)
    for label in ("ollama health", "model", "disk space", "medeval import", "sqlite writable"):
        assert label in out, label


def test_help_lists_subcommands(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for cmd in ("doctor", "ingest", "ask", "verify", "batch", "serve", "status"):
        assert cmd in out


def test_serve_binds_loopback_only():
    src = Path(cli.__file__).read_text(encoding="utf-8")
    assert '"127.0.0.1"' in src
    assert "0.0.0.0" not in src


def test_ingest_then_status(monkeypatch, tmp_path, capsys):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.txt").write_text("高血压患者应低盐饮食，规律运动。", encoding="utf-8")
    code = _run_cli(["ingest", str(corpus), "--source", "test", "--version", "v1"], monkeypatch, tmp_path)
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["doc_ids"], payload


def test_ask_exceeds_daily_call_cap(monkeypatch, tmp_path, capsys):
    """超限时 ask 退出码非 0 且不调用模型（fake client 注入）。"""
    from datetime import date

    from medverify.store import Store

    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    cfg = tmp_path / "config.yaml"
    cfg.write_text("daily_call_cap: 1\n", encoding="utf-8")
    store = Store(str(tmp_path / "medverify.db"))
    store.init_schema()
    doc_id = store.add_document("test", "v1", "hash-1")
    store.add_chunks(doc_id, [{"chunk_id": "c1", "text": "阿司匹林是常用的解热镇痛药，用于缓解头痛和发热。", "seq": 0}])
    store.cache_put(f"call_budget:{date.today().isoformat()}", "1")
    store.close()

    class FakeClient:
        def __init__(self):
            self.calls = []

        def generate(self, prompt, **kwargs):
            self.calls.append(prompt)
            return "阿司匹林可缓解头痛 [c1]。"

    fake = FakeClient()
    monkeypatch.setattr(cli, "_make_client", lambda config: fake)
    code = _run_cli(["--config", str(cfg), "ask", "阿司匹林有什么用？"], monkeypatch, tmp_path)
    assert code != 0
    assert fake.calls == []
    assert "daily_call_cap=1" in capsys.readouterr().err
