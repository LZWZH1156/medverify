"""medverify CLI：doctor / ingest / ask / verify / batch / serve / status。

全部子命令可 import；import 本模块不依赖真实 Ollama，也不要求 store /
ingest / bm25 / ollama_client / claims / eval_adapter 已就绪——这些模块均在
子命令执行时惰性导入。serve 仅绑定 127.0.0.1。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
DEFAULT_CONFIG: dict[str, Any] = {
    "model": "neuro-qwen:latest",
    "base_url": "http://127.0.0.1:11434",
    "port": 8765,
    "num_ctx": 4096,
    "daily_call_cap": 1000,
    "data_dir": "./data",
    "db_path": "medverify.db",
    # 分任务预算：generation（生成回答）与 verification（逐句核查）分开设上限。
    "generation": {"num_ctx": 4096, "num_predict": 512, "temperature": 0.0},
    "verification": {"num_ctx": 4096, "num_predict": 256, "temperature": 0.0},
}

# 分任务预算默认值（缺段 / 缺键时回退；与 OllamaClient 原默认值一致）。
_BUDGET_DEFAULTS: dict[str, dict[str, Any]] = {
    "generation": {"num_ctx": 4096, "num_predict": 512, "temperature": 0.0},
    "verification": {"num_ctx": 4096, "num_predict": 256, "temperature": 0.0},
}


def _budget_section(config: dict[str, Any], name: str) -> dict[str, Any]:
    """解析 generation / verification 预算段：缺段或缺键回退默认值，永不抛异常。"""
    defaults = _BUDGET_DEFAULTS[name]
    section = config.get(name) if isinstance(config, dict) else None
    if not isinstance(section, dict):
        return dict(defaults)
    merged = dict(defaults)
    for key in ("num_ctx", "num_predict"):
        try:
            merged[key] = int(section.get(key, defaults[key]))
        except (TypeError, ValueError):
            merged[key] = defaults[key]
    try:
        merged["temperature"] = float(section.get("temperature", defaults["temperature"]))
    except (TypeError, ValueError):
        merged["temperature"] = defaults["temperature"]
    return merged


def default_data_dir() -> Path:
    """默认数据目录：环境变量 MEDVERIFY_DATA 或 ./data。"""
    return Path(os.environ.get("MEDVERIFY_DATA", "./data"))


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """加载 config.yaml（PyYAML 可选，缺失用默认值），与 DEFAULT_CONFIG 合并。"""
    config = dict(DEFAULT_CONFIG)
    config_path = Path(path) if path else Path(__file__).resolve().parents[2] / "config.yaml"
    if not config_path.exists():
        return config
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        return config
    try:
        with config_path.open("r", encoding="utf-8") as fh:
            loaded = yaml.safe_load(fh)
    except Exception:
        return config
    if isinstance(loaded, dict):
        config.update(loaded)
    return config


def _db_path(config: dict[str, Any], data_dir: Path | None = None) -> Path:
    """数据目录下的数据库路径（config.db_path 可为绝对路径）。"""
    base = data_dir or default_data_dir()
    db = Path(str(config.get("db_path", "medverify.db")))
    return db if db.is_absolute() else base / db


def _make_store(config: dict[str, Any], data_dir: Path | None = None):
    """惰性创建 Store（store 模块未就绪时由调用方处理异常）。"""
    from .store import Store  # 惰性导入，避免 import 时强依赖

    db = _db_path(config, data_dir)
    db.parent.mkdir(parents=True, exist_ok=True)
    return Store(str(db))


def _make_client(config: dict[str, Any]):
    """惰性创建 OllamaClient：base_url/model 取配置，实例级默认预算取 generation 段。"""
    from .ollama_client import OllamaClient  # 惰性导入

    budget = _budget_section(config, "generation")
    return OllamaClient(
        base_url=str(config.get("base_url", DEFAULT_CONFIG["base_url"])),
        model=str(config.get("model", DEFAULT_CONFIG["model"])),
        timeout=60,
        num_ctx=budget["num_ctx"],
        num_predict=budget["num_predict"],
    )


def _make_client_for(config: dict[str, Any], section: str = "generation"):
    """按任务段构造客户端：verification 段把实例级默认预算覆写为验证预算。"""
    client = _make_client(config)
    if section == "generation":
        return client
    budget = _budget_section(config, section)
    # 仅真实 OllamaClient 暴露 num_ctx/num_predict；fake/替身无此属性时忽略。
    if hasattr(client, "num_ctx") and hasattr(client, "num_predict"):
        client.num_ctx = budget["num_ctx"]
        client.num_predict = budget["num_predict"]
    return client


def _make_index(store: Any):
    """从 store 读取 chunks 并构建 BM25 索引。"""
    from .bm25 import build_index  # 惰性导入

    return build_index(store.get_chunks())


# ---------------------------------------------------------------------------
# daily_call_cap 预算守卫
# ---------------------------------------------------------------------------
class BudgetExceededError(RuntimeError):
    """当日 Ollama 调用已达 daily_call_cap 上限（超限时不执行 record）。"""


def _cap_from_config(config: dict[str, Any]) -> int:
    """从配置读取 daily_call_cap（非法值回退默认值；<= 0 表示禁用）。"""
    try:
        return int(config.get("daily_call_cap", DEFAULT_CONFIG["daily_call_cap"]))
    except (TypeError, ValueError):
        return int(DEFAULT_CONFIG["daily_call_cap"])


class _BudgetedClient:
    """包住真实 Ollama 客户端的预算守卫代理。"""

    def __init__(self, client: Any, budget: Any) -> None:
        self._client = client
        self.budget = budget

    def _gate(self) -> None:
        if not self.budget.check():
            raise BudgetExceededError(self.budget.exceeded_message())

    def generate(self, *args: Any, **kwargs: Any) -> Any:
        self._gate()
        result = self._client.generate(*args, **kwargs)
        self.budget.record()
        return result

    def chat(self, *args: Any, **kwargs: Any) -> Any:
        self._gate()
        result = self._client.chat(*args, **kwargs)
        self.budget.record()
        return result

    def __getattr__(self, name: str) -> Any:
        # health 等其余方法直接透传，不计入预算
        return getattr(self._client, name)


def _budgeted_client(config: dict[str, Any], store: Any, client: Any) -> _BudgetedClient:
    """用当日 CallBudget 包住 client：每次 generate/chat 前 check、成功后 record。"""
    from .budget import CallBudget  # 惰性导入

    return _BudgetedClient(client, CallBudget(store, _cap_from_config(config)))


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------
def _check(name: str, ok: bool, detail: str = "") -> tuple[bool, str]:
    line = f"[{'PASS' if ok else 'FAIL'}] {name}"
    if detail:
        line += f" - {detail}"
    print(line)
    return ok, line


def cmd_doctor(args: argparse.Namespace) -> int:
    """检查 Ollama health、模型、磁盘剩余、medeval 可导入、SQLite 可写与 daily_call_cap。"""
    config = load_config(getattr(args, "config", None))
    all_ok = True

    # Ollama health（原始 HTTP 探测，不强依赖 ollama_client 是否就绪）
    base_url = str(config.get("base_url", DEFAULT_CONFIG["base_url"]))
    model = str(config.get("model", DEFAULT_CONFIG["model"]))
    try:
        import requests

        resp = requests.get(f"{base_url}/api/tags", timeout=5)
        ok = resp.status_code == 200
        model_ok = False
        if ok:
            try:
                names = [m.get("name", "") for m in (resp.json().get("models") or [])]
                model_ok = model in names
            except Exception:
                model_ok = False
        all_ok &= _check("ollama health", ok, f"GET {base_url}/api/tags")[0]
        all_ok &= _check("model", model_ok, f"model={model}")[0]
    except Exception as exc:  # noqa: BLE001 - doctor 只报告不抛
        all_ok &= _check("ollama health", False, f"{type(exc).__name__}: {exc}")[0]
        all_ok &= _check("model", False, "ollama unreachable")[0]

    # 磁盘剩余（目录不存在时先建，再测；测不到时回退到系统盘根）
    try:
        _dd = default_data_dir()
        try:
            _dd.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        _target = _dd if _dd.exists() else _dd.drive or str(_dd.anchor) or "."
        usage = shutil.disk_usage(str(_target))
        free_gb = usage.free / (1024**3)
        all_ok &= _check("disk space", free_gb > 0.1, f"free={free_gb:.2f} GB")[0]
    except Exception as exc:  # noqa: BLE001
        all_ok &= _check("disk space", False, f"{type(exc).__name__}: {exc}")[0]

    # medeval 可导入（可选依赖：缺失仅提示，不影响退出码；CI 环境通常未安装）
    try:
        import medeval  # noqa: F401

        _check("medeval import", True)[0]
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] medeval import - optional dependency not installed ({type(exc).__name__}: {exc})")

    # SQLite 可写：优先 Store，失败回退 sqlite3 探测
    db_path = _db_path(config)
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            from .store import Store  # 惰性导入

            store = Store(str(db_path))
            store.init_schema()
            store.close()
            all_ok &= _check("sqlite writable", True, str(db_path))[0]
        except Exception:
            import sqlite3

            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("CREATE TABLE IF NOT EXISTS _doctor_probe (id INTEGER)")
                conn.commit()
                conn.execute("DROP TABLE IF EXISTS _doctor_probe")
                conn.commit()
                all_ok &= _check("sqlite writable", True, str(db_path))[0]
            finally:
                conn.close()
    except Exception as exc:  # noqa: BLE001
        all_ok &= _check("sqlite writable", False, f"{type(exc).__name__}: {exc}")[0]

    # daily_call_cap 当日用量：已达上限仅 WARN，仍 exit 0
    try:
        store = _make_store(config)
        try:
            store.init_schema()
            from .budget import CallBudget  # 惰性导入

            budget = CallBudget(store, _cap_from_config(config))
            if budget.disabled:
                print(f"[PASS] daily_call_cap - disabled (cap={budget.cap})")
            elif not budget.check():
                print(f"[WARN] daily_call_cap - {budget.exceeded_message()} (used={budget.used()}/{budget.cap})")
            else:
                print(f"[PASS] daily_call_cap - used={budget.used()}/{budget.cap} (day={budget.day_key})")
        finally:
            store.close()
    except Exception as exc:  # noqa: BLE001
        all_ok &= _check("daily_call_cap", False, f"{type(exc).__name__}: {exc}")[0]

    # 分任务预算：打印生效的 generation / verification 预算（始终 PASS，仅报告）
    gen = _budget_section(config, "generation")
    ver = _budget_section(config, "verification")
    print(
        f"[PASS] budgets - generation num_ctx={gen['num_ctx']}/num_predict={gen['num_predict']} "
        f"verification num_ctx={ver['num_ctx']}/num_predict={ver['num_predict']}"
    )
    return 0 if all_ok else 1


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------
def cmd_ingest(args: argparse.Namespace) -> int:
    """把文件或目录摄入 Store（sha256 去重）。"""
    from .ingest import ingest_directory, ingest_file  # 惰性导入

    config = load_config(getattr(args, "config", None))
    path = Path(args.path)
    source = args.source or (path.parent.name if path.parent.name else path.name)
    version = args.version or "v1"
    store = _make_store(config)
    try:
        store.init_schema()
        if path.is_dir():
            doc_ids = ingest_directory(store, str(path), source, version)
        elif path.is_file():
            doc_ids = [ingest_file(store, str(path), source, version)]
        else:
            print(f"error: path not found: {path}", file=sys.stderr)
            return 1
        print(json.dumps({"source": source, "version": version, "doc_ids": doc_ids}))
        return 0
    finally:
        store.close()


# ---------------------------------------------------------------------------
# ask
# ---------------------------------------------------------------------------
def _ask_once(config: dict[str, Any], question: str, k: int = 5) -> dict[str, Any]:
    """建 Store + 索引，调用 rag.answer_question（透传 generation 预算）。"""
    from . import rag  # 惰性导入

    store = _make_store(config)
    try:
        store.init_schema()
        index = _make_index(store)
        client = _budgeted_client(config, store, _make_client(config))
        budget = _budget_section(config, "generation")
        return rag.answer_question(
            client,
            index,
            question,
            k=k,
            num_ctx=budget["num_ctx"],
            num_predict=budget["num_predict"],
            temperature=budget["temperature"],
        )
    finally:
        store.close()


def cmd_ask(args: argparse.Namespace) -> int:
    """检索回答并打印回答与引用。"""
    config = load_config(getattr(args, "config", None))
    try:
        result = _ask_once(config, args.question, k=getattr(args, "k", 5) or 5)
    except BudgetExceededError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(result.get("answer", ""))
    for cid in result.get("citations", []):
        print(f"[{cid}]")
    return 0


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------
def _verify_once(
    config: dict[str, Any], answer: str, k: int = 5
) -> list[dict[str, Any]]:
    from . import rag  # 惰性导入

    store = _make_store(config)
    try:
        store.init_schema()
        index = _make_index(store)
        client = _budgeted_client(
            config, store, _make_client_for(config, "verification")
        )
        budget = _budget_section(config, "verification")
        return rag.verify_answer(
            client,
            index,
            answer,
            k=k,
            num_ctx=budget["num_ctx"],
            num_predict=budget["num_predict"],
            temperature=budget["temperature"],
        )
    finally:
        store.close()


def cmd_verify(args: argparse.Namespace) -> int:
    """逐行读取 {question, answer} JSONL，逐条 verify 并写出 verdicts JSONL。"""
    config = load_config(getattr(args, "config", None))
    try:
        with open(args.input, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                record = json.loads(line)
                verdicts = _verify_once(config, str(record.get("answer", "")), k=5)
                for verdict in verdicts:
                    print(json.dumps(verdict, ensure_ascii=False))
    except BudgetExceededError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


# ---------------------------------------------------------------------------
# batch
# ---------------------------------------------------------------------------
def _recall_at_k(
    retrieved: list[dict[str, Any]], relevant: list[str], k: int = 5
) -> float:
    """Recall@k：被检索命中的相关 chunk 占比。"""
    if not relevant:
        return 0.0
    hits = {str(r.get("chunk_id")) for r in retrieved[:k]}
    return len(hits & {str(x) for x in relevant}) / len(relevant)


def _verdict_stats_local(verdicts: list[dict[str, Any]]) -> dict[str, Any]:
    """四类计数与可信度分 supported/total（eval_adapter 未就绪时的回退）。"""
    counts = {"SUPPORTED": 0, "UNSUPPORTED": 0, "CONTRADICTED": 0, "UNVERIFIABLE": 0}
    for item in verdicts:
        key = str(item.get("verdict", "UNVERIFIABLE"))
        if key in counts:
            counts[key] += 1
        else:
            counts["UNVERIFIABLE"] += 1
    total = sum(counts.values())
    return {**counts, "total": total, "trust_score": counts["SUPPORTED"] / total if total else 0.0}


def cmd_batch(args: argparse.Namespace) -> int:
    """golden 评测：ask + verify，汇总 Recall@5 与 verdict 统计，写 Markdown 报告并落库。"""
    from . import rag  # 惰性导入

    config = load_config(getattr(args, "config", None))
    store = _make_store(config)
    try:
        store.init_schema()
        index = _make_index(store)
        client = _budgeted_client(config, store, _make_client(config))
        gen_budget = _budget_section(config, "generation")
        ver_budget = _budget_section(config, "verification")
        all_verdicts: list[dict[str, Any]] = []
        recalls: list[float] = []
        rows: list[str] = []
        with open(args.golden, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                record = json.loads(line)
                question = str(record.get("question", ""))
                relevant = record.get("relevant_chunk_ids") or []
                retrieved = index.search(question, k=5)
                recalls.append(_recall_at_k(retrieved, relevant, k=5))
                generated = rag.answer_question(
                    client,
                    index,
                    question,
                    k=5,
                    num_ctx=gen_budget["num_ctx"],
                    num_predict=gen_budget["num_predict"],
                    temperature=gen_budget["temperature"],
                )
                verdicts = rag.verify_answer(
                    client,
                    index,
                    str(generated.get("answer", "")),
                    k=5,
                    num_ctx=ver_budget["num_ctx"],
                    num_predict=ver_budget["num_predict"],
                    temperature=ver_budget["temperature"],
                )
                all_verdicts.extend(verdicts)
                rows.append(f"- {question} -> {len(verdicts)} verdict(s), recall@5={recalls[-1]:.3f}")
        try:
            from .eval_adapter import verdict_stats  # 惰性导入

            stats = verdict_stats(all_verdicts)
        except Exception:
            stats = _verdict_stats_local(all_verdicts)
        mean_recall = sum(recalls) / len(recalls) if recalls else 0.0
        report = [
            "# medverify batch 报告",
            "",
            f"- Recall@5（均值）: {mean_recall:.4f}",
            f"- verdict 统计: {json.dumps(stats, ensure_ascii=False)}",
            "",
            "## 明细",
            "",
            *rows,
        ]
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text("\n".join(report) + "\n", encoding="utf-8")
        try:
            run_id = store.record_run(
                "batch",
                {"golden": str(args.golden), "report": str(args.report)},
            )
            store.update_run_status(
                run_id,
                "completed",
                {"recall_at_5": mean_recall, "verdict_stats": stats},
            )
        except Exception as exc:  # noqa: BLE001 - 落库失败不影响报告
            print(f"warning: record_run failed: {exc}", file=sys.stderr)
        print(f"report written: {report_path}")
        return 0
    except BudgetExceededError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        store.close()


# ---------------------------------------------------------------------------
# serve
# ---------------------------------------------------------------------------
def _serve_payload(config: dict[str, Any], store_factory: Callable[[], Any]) -> dict[str, Any]:
    """serve 内部：按需建 store/index/client 的闭包（测试可注入）。

    ask 走 generation 预算，verify 走 verification 预算：
    build() 返回两个预算包住的客户端供 Handler 分别调用。
    """
    gen_budget = _budget_section(config, "generation")
    ver_budget = _budget_section(config, "verification")

    def _build():
        store = store_factory()
        gen_client = _budgeted_client(config, store, _make_client(config))
        ver_client = _budgeted_client(
            config, store, _make_client_for(config, "verification")
        )
        return {
            "store": store,
            "index": _make_index(store),
            "gen_client": gen_client,
            "ver_client": ver_client,
            "gen_budget": gen_budget,
            "ver_budget": ver_budget,
        }

    return {"build": _build}


def _make_handler(payload: dict[str, Any]):
    """构造 HTTP 处理器：GET /health，POST /ask，POST /verify。"""
    from . import rag  # 惰性导入

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, status: int, obj: Any) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            parsed = json.loads(raw) if raw.strip() else {}
            return parsed if isinstance(parsed, dict) else {}

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send_json(200, {"ok": True})
            else:
                self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            try:
                data = self._read_json()
            except Exception as exc:  # noqa: BLE001
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            try:
                built = payload["build"]()
                store = built["store"]
                index = built["index"]
                try:
                    if self.path == "/ask":
                        result = rag.answer_question(
                            built["gen_client"],
                            index,
                            str(data.get("question", "")),
                            k=5,
                            num_ctx=built["gen_budget"]["num_ctx"],
                            num_predict=built["gen_budget"]["num_predict"],
                            temperature=built["gen_budget"]["temperature"],
                        )
                        self._send_json(200, result)
                    elif self.path == "/verify":
                        verdicts = rag.verify_answer(
                            built["ver_client"],
                            index,
                            str(data.get("answer", "")),
                            k=5,
                            num_ctx=built["ver_budget"]["num_ctx"],
                            num_predict=built["ver_budget"]["num_predict"],
                            temperature=built["ver_budget"]["temperature"],
                        )
                        self._send_json(200, {"verdicts": verdicts})
                    else:
                        self._send_json(404, {"ok": False, "error": "not found"})
                finally:
                    close = getattr(store, "close", None)
                    if callable(close):
                        close()
            except BudgetExceededError as exc:
                self._send_json(429, {"ok": False, "error": str(exc)})
            except Exception as exc:  # noqa: BLE001 - HTTP 层只回 500
                self._send_json(500, {"ok": False, "error": str(exc)})

        def log_message(self, *args: Any, **kwargs: Any) -> None:  # 静默访问日志
            return

    return Handler


def run_server(port: int, config: dict[str, Any] | None = None) -> ThreadingHTTPServer:
    """仅绑定 127.0.0.1，返回 ThreadingHTTPServer。"""
    config = config or load_config()
    payload = _serve_payload(
        config, lambda: _make_store(config, data_dir=default_data_dir())
    )
    return ThreadingHTTPServer(("127.0.0.1", int(port)), _make_handler(payload))


def cmd_serve(args: argparse.Namespace) -> int:
    """启动 HTTP 服务（仅 127.0.0.1）。"""
    config = load_config(getattr(args, "config", None))
    port = int(args.port or config.get("port") or 8765)
    server = run_server(port, config)
    print(f"medverify serving on http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------
def cmd_status(args: argparse.Namespace) -> int:
    """列出未完成 runs（status 非 completed/failed）。"""
    config = load_config(getattr(args, "config", None))
    store = _make_store(config)
    try:
        store.init_schema()
        runs = store.get_runs()
        pending = [r for r in runs if r.get("status") not in {"completed", "failed"}]
        if not pending:
            print("no unfinished runs")
        for run in pending:
            print(f"{run.get('id')} {run.get('kind')} {run.get('status')} {run.get('created_at', '')}")
        return 0
    finally:
        store.close()


# ---------------------------------------------------------------------------
# 参数解析与入口
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """构造 CLI 参数解析器（全部子命令）。"""
    parser = argparse.ArgumentParser(prog="medverify")
    parser.add_argument("--config", default=None, help="config.yaml 路径")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("doctor", help="健康检查")

    ingest = sub.add_parser("ingest", help="摄入文件/目录")
    ingest.add_argument("path")
    ingest.add_argument("--source", default=None)
    ingest.add_argument("--version", default="v1")

    ask = sub.add_parser("ask", help="回答问题")
    ask.add_argument("question")
    ask.add_argument("-k", "--k", type=int, default=5)

    verify = sub.add_parser("verify", help="核查回答 JSONL")
    verify.add_argument("--input", required=True)

    batch = sub.add_parser("batch", help="golden 评测并写 Markdown 报告")
    batch.add_argument("--golden", required=True)
    batch.add_argument("--report", required=True)

    serve = sub.add_parser("serve", help="HTTP 服务（仅 127.0.0.1）")
    serve.add_argument("--port", type=int, default=None)

    sub.add_parser("status", help="列出未完成 runs")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 入口：解析参数并分发到各子命令。"""
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    handlers: dict[str, Callable[[argparse.Namespace], int]] = {
        "doctor": cmd_doctor,
        "ingest": cmd_ingest,
        "ask": cmd_ask,
        "verify": cmd_verify,
        "batch": cmd_batch,
        "serve": cmd_serve,
        "status": cmd_status,
    }
    handler = handlers.get(args.command)
    if handler is None:  # pragma: no cover - argparse 已拦截未知命令
        parser.print_help()
        return 2
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
