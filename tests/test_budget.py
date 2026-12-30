"""daily_call_cap 预算强制执行测试：CallBudget 单元测试与 CLI 接入测试。

覆盖：cap 禁用（<=0 永远放行）、未超限放行、达到上限拒绝、跨天 day_key 隔离、
重开 Store 后计数仍在（持久化）、CLI 层超限时 ask/verify 不调用模型且退出码非 0、
成功调用后计数、doctor 超限 WARN、serve 超限返回 HTTP 429。

全部离线运行：用假 client 注入，不依赖真实 Ollama。
"""

from __future__ import annotations

import json
import threading
import urllib.request
from datetime import date
from pathlib import Path

import pytest

from medverify import cli
from medverify.budget import CallBudget
from medverify.store import Store


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _today() -> str:
    return date.today().isoformat()


def _open_store(tmp_path: Path) -> Store:
    store = Store(str(tmp_path / "medverify.db"))
    store.init_schema()
    return store


def _seed_used(tmp_path: Path, day: str, used: int, cap: int | None = None) -> None:
    """直接往 cache 表写当日计数（模拟已用完的预算）。"""
    store = _open_store(tmp_path)
    try:
        store.cache_put(f"call_budget:{day}", str(used))
    finally:
        store.close()


def _read_used(tmp_path: Path, day: str) -> int | None:
    store = _open_store(tmp_path)
    try:
        raw = store.cache_get(f"call_budget:{day}")
    finally:
        store.close()
    return int(raw) if raw is not None else None


def _write_config(tmp_path: Path, cap: int) -> Path:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(f"daily_call_cap: {cap}\n", encoding="utf-8")
    return cfg


def _seed_chunk(tmp_path: Path) -> None:
    """给索引塞一条与问题相关的 chunk，让 ask 真正走到 generate。"""
    store = _open_store(tmp_path)
    try:
        doc_id = store.add_document("test", "v1", "hash-1")
        store.add_chunks(doc_id, [{"chunk_id": "c1", "text": "阿司匹林是常用的解热镇痛药，用于缓解头痛和发热。", "seq": 0}])
    finally:
        store.close()


class FakeClient:
    """记录调用的假 Ollama 客户端。"""

    def __init__(self, answers: list[str] | None = None, fail: bool = False) -> None:
        self.answers = list(answers or [])
        self.calls: list[dict] = []
        self.fail = fail

    def generate(self, prompt: str, **kwargs) -> str:
        self.calls.append({"method": "generate", "prompt": prompt, **kwargs})
        if self.fail:
            raise RuntimeError("boom")
        return self.answers.pop(0) if self.answers else "阿司匹林可用于缓解头痛 [c1]。"

    def chat(self, messages, **kwargs) -> str:
        self.calls.append({"method": "chat", "messages": messages, **kwargs})
        return "chat-ok"

    def health(self) -> bool:
        return True


# ---------------------------------------------------------------------------
# CallBudget 单元测试
# ---------------------------------------------------------------------------
def test_cap_disabled_always_allows(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        for cap in (0, -1, -100):
            budget = CallBudget(store, cap, day_key="2026-01-01")
            assert budget.disabled
            assert budget.check()
            assert budget.remaining() == -1
            for _ in range(5):
                budget.record()
                assert budget.check()
    finally:
        store.close()


def test_under_cap_allows_and_counts(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        budget = CallBudget(store, 3, day_key="2026-01-01")
        assert budget.used() == 0
        assert budget.remaining() == 3
        assert budget.check()
        budget.record()
        assert budget.used() == 1
        assert budget.remaining() == 2
        assert budget.check()
        budget.record()
        budget.record()
        assert budget.used() == 3
        assert budget.remaining() == 0
        assert not budget.check()
    finally:
        store.close()


def test_reaching_cap_rejects(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        budget = CallBudget(store, 2, day_key="2026-01-01")
        budget.record()
        assert budget.check()
        budget.record()
        assert budget.used() == 2
        assert not budget.check()
        assert budget.remaining() == 0
    finally:
        store.close()


def test_day_key_isolation(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        day_a = CallBudget(store, 1, day_key="2026-01-01")
        day_b = CallBudget(store, 1, day_key="2026-01-02")
        day_a.record()
        assert not day_a.check()
        assert day_b.check()
        assert day_b.used() == 0
        day_b.record()
        assert not day_b.check()
        assert day_a.used() == 1
    finally:
        store.close()


def test_default_day_key_is_local_today(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        budget = CallBudget(store, 5)
        assert budget.day_key == _today()
        assert budget.key == f"call_budget:{_today()}"
    finally:
        store.close()


def test_persistence_across_store_reopen(tmp_path) -> None:
    store = _open_store(tmp_path)
    budget = CallBudget(store, 5, day_key="2026-01-01")
    budget.record()
    budget.record()
    store.close()
    # 重开 Store 后计数仍在
    store2 = _open_store(tmp_path)
    try:
        budget2 = CallBudget(store2, 5, day_key="2026-01-01")
        assert budget2.used() == 2
        assert budget2.remaining() == 3
        assert store2.cache_get("call_budget:2026-01-01") == "2"
    finally:
        store2.close()


def test_dirty_cached_value_treated_as_zero(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        store.cache_put("call_budget:2026-01-01", "not-a-number")
        budget = CallBudget(store, 1, day_key="2026-01-01")
        assert budget.used() == 0
        assert budget.check()
    finally:
        store.close()


def test_exceeded_message(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        budget = CallBudget(store, 7, day_key="2026-01-01")
        msg = budget.exceeded_message()
        assert "daily_call_cap=7" in msg
        assert "2026-01-01" in msg
        assert "明日自动重置" in msg
    finally:
        store.close()


# ---------------------------------------------------------------------------
# 守卫代理 _BudgetedClient
# ---------------------------------------------------------------------------
def test_budgeted_client_counts_generate_and_chat_not_health(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        fake = FakeClient()
        budget = CallBudget(store, 3, day_key="2026-01-01")
        wrapped = cli._BudgetedClient(fake, budget)
        assert wrapped.health() is True
        assert budget.used() == 0  # health 不计数
        wrapped.generate("p")
        wrapped.chat([{"role": "user", "content": "hi"}])
        assert budget.used() == 2
        assert len(fake.calls) == 2
    finally:
        store.close()


def test_budgeted_client_blocks_when_exceeded(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        fake = FakeClient()
        budget = CallBudget(store, 1, day_key="2026-01-01")
        wrapped = cli._BudgetedClient(fake, budget)
        wrapped.generate("p")
        with pytest.raises(cli.BudgetExceededError):
            wrapped.generate("p")
        assert len(fake.calls) == 1  # 超限不调用模型
        assert budget.used() == 1  # 超限不 record
    finally:
        store.close()


def test_budgeted_client_failed_generate_not_counted(tmp_path) -> None:
    store = _open_store(tmp_path)
    try:
        fake = FakeClient(fail=True)
        budget = CallBudget(store, 5, day_key="2026-01-01")
        wrapped = cli._BudgetedClient(fake, budget)
        with pytest.raises(RuntimeError):
            wrapped.generate("p")
        assert budget.used() == 0
    finally:
        store.close()


def test_cap_from_config() -> None:
    assert cli._cap_from_config({}) == 1000
    assert cli._cap_from_config({"daily_call_cap": 42}) == 42
    assert cli._cap_from_config({"daily_call_cap": "7"}) == 7
    assert cli._cap_from_config({"daily_call_cap": 0}) == 0
    assert cli._cap_from_config({"daily_call_cap": "abc"}) == 1000


# ---------------------------------------------------------------------------
# CLI 层：ask / verify 超限与计数
# ---------------------------------------------------------------------------
def test_cli_ask_over_cap_exits_nonzero_without_model_call(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    fake = FakeClient()
    monkeypatch.setattr(cli, "_make_client", lambda config: fake)
    cfg = _write_config(tmp_path, 1)
    _seed_chunk(tmp_path)
    _seed_used(tmp_path, _today(), 1)
    code = cli.main(["--config", str(cfg), "ask", "阿司匹林有什么用？"])
    assert code != 0
    assert fake.calls == []
    err = capsys.readouterr().err
    assert "daily_call_cap=1" in err
    assert _today() in err
    assert "明日自动重置" in err
    assert _read_used(tmp_path, _today()) == 1  # 超限不 record


def test_cli_ask_under_cap_calls_and_records(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    fake = FakeClient(["阿司匹林可用于缓解头痛 [c1]。"])
    monkeypatch.setattr(cli, "_make_client", lambda config: fake)
    cfg = _write_config(tmp_path, 5)
    _seed_chunk(tmp_path)
    code = cli.main(["--config", str(cfg), "ask", "阿司匹林有什么用？"])
    assert code == 0
    assert len(fake.calls) == 1
    assert _read_used(tmp_path, _today()) == 1


def test_cli_verify_over_cap_exits_nonzero_without_model_call(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    fake = FakeClient()
    monkeypatch.setattr(cli, "_make_client", lambda config: fake)
    cfg = _write_config(tmp_path, 1)
    inp = tmp_path / "in.jsonl"
    inp.write_text(json.dumps({"question": "q", "answer": "阿司匹林可缓解头痛。"}, ensure_ascii=False) + "\n", encoding="utf-8")
    _seed_used(tmp_path, _today(), 1)
    code = cli.main(["--config", str(cfg), "verify", "--input", str(inp)])
    assert code != 0
    assert fake.calls == []
    assert "daily_call_cap=1" in capsys.readouterr().err


def test_cli_verify_under_cap_records_per_claim(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    fake = FakeClient([
        json.dumps({"verdict": "SUPPORTED", "evidence_chunk_ids": ["c1"], "reason": "ok"}),
        json.dumps({"verdict": "UNSUPPORTED", "evidence_chunk_ids": [], "reason": "未提及"}),
    ])
    monkeypatch.setattr(cli, "_make_client", lambda config: fake)
    cfg = _write_config(tmp_path, 5)
    inp = tmp_path / "in.jsonl"
    inp.write_text(json.dumps({"question": "q", "answer": "阿司匹林可缓解头痛。糖尿病患者要控制饮食。"}, ensure_ascii=False) + "\n", encoding="utf-8")
    code = cli.main(["--config", str(cfg), "verify", "--input", str(inp)])
    assert code == 0
    assert len(fake.calls) == 2
    assert _read_used(tmp_path, _today()) == 2


def test_cli_verify_stops_midway_when_cap_hit(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    fake = FakeClient([json.dumps({"verdict": "SUPPORTED", "evidence_chunk_ids": ["c1"], "reason": "ok"})])
    monkeypatch.setattr(cli, "_make_client", lambda config: fake)
    cfg = _write_config(tmp_path, 1)
    inp = tmp_path / "in.jsonl"
    inp.write_text(json.dumps({"question": "q", "answer": "阿司匹林可缓解头痛。糖尿病患者要控制饮食。"}, ensure_ascii=False) + "\n", encoding="utf-8")
    code = cli.main(["--config", str(cfg), "verify", "--input", str(inp)])
    assert code != 0
    assert len(fake.calls) == 1  # 只完成第一句，第二句被拦
    assert _read_used(tmp_path, _today()) == 1


# ---------------------------------------------------------------------------
# doctor 与 serve
# ---------------------------------------------------------------------------
def test_doctor_warns_when_cap_exceeded(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    cfg = _write_config(tmp_path, 1)
    _seed_used(tmp_path, _today(), 1)

    class _Resp:
        status_code = 200

        def json(self):
            return {"models": [{"name": "neuro-qwen:latest"}]}

    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp())
    code = cli.main(["--config", str(cfg), "doctor"])
    out = capsys.readouterr().out
    assert "[WARN] daily_call_cap" in out
    assert code == 0  # 超限仅 WARN，不影响退出码


def test_doctor_passes_when_under_cap(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    cfg = _write_config(tmp_path, 5)

    class _Resp:
        status_code = 200

        def json(self):
            return {"models": [{"name": "neuro-qwen:latest"}]}

    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp())
    code = cli.main(["--config", str(cfg), "doctor"])
    out = capsys.readouterr().out
    assert "[PASS] daily_call_cap" in out
    assert code == 0


def test_serve_ask_returns_429_when_over_cap(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    fake = FakeClient()
    monkeypatch.setattr(cli, "_make_client", lambda config: fake)
    config = dict(cli.DEFAULT_CONFIG)
    config["daily_call_cap"] = 1
    _seed_chunk(tmp_path)
    _seed_used(tmp_path, _today(), 1)
    server = cli.run_server(0, config)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/ask"
        req = urllib.request.Request(
            url,
            data=json.dumps({"question": "阿司匹林有什么用？"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                status, body = resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            status, body = exc.code, exc.read().decode("utf-8")
        assert status == 429
        assert "daily_call_cap=1" in body
        assert fake.calls == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_serve_ask_under_cap_returns_200_and_records(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("MEDVERIFY_DATA", str(tmp_path))
    fake = FakeClient(["阿司匹林可用于缓解头痛 [c1]。"])
    monkeypatch.setattr(cli, "_make_client", lambda config: fake)
    config = dict(cli.DEFAULT_CONFIG)
    config["daily_call_cap"] = 5
    _seed_chunk(tmp_path)
    server = cli.run_server(0, config)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/ask"
        req = urllib.request.Request(
            url,
            data=json.dumps({"question": "阿司匹林有什么用？"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            status, body = resp.status, resp.read().decode("utf-8")
        assert status == 200
        assert "阿司匹林" in body
        assert len(fake.calls) == 1
        assert _read_used(tmp_path, _today()) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
