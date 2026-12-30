# Changelog

## 0.2.0 — 2026-12-31

- `daily_call_cap` 强制执行：CLI 层预算代理（`budget.py`），计数持久化于 SQLite cache 表（按本地日期），超限时 `ask`/`verify`/`batch` 退出码 1、`serve` 返回 HTTP 429；`doctor` 新增当日用量检查行。
- 测试：89 → 111 passed（新增 22 个，含预算边界、跨天隔离、持久化、serve 429）。

## 0.1.0 — 2026-12-31

- 初始版本：语料摄入、BM25 检索、RAG 问答、逐句幻觉质检、medeval 适配层、完整 CLI（doctor / ingest / ask / verify / batch / serve / status）
- 89 个 pytest 用例；真实 batch 报告 Recall@5 = 1.0000，可信度分 0.81