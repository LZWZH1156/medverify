# 迭代日志（ITERATION_LOG）

## 2026-12-31 — v0.1.0 初始发布

- 做了什么：六路并行开发完成全部核心模块（store/ingest、bm25、ollama_client/claims、rag/cli、eval_adapter、文档骨架），独立核验 4.6/5 通过，补 test_cli.py 后 89 passed。
- 测试结果：89 passed, 3 skipped；doctor 5/5 PASS；真实 batch 跑通。
- 提交：`4c084af`（已推送 https://github.com/LZWZH1156/medverify）。
- 下一轮建议：v0.2 首选 `daily_call_cap` 强制执行（护栏优先），其次缓存层。

## 2026-12-31 — v0.2.0（手动触发首轮，验证夜班节奏）

- 做了什么：实现 `daily_call_cap` 强制执行（`budget.py` + CLI 预算代理，计数持久化于 SQLite cache 表、按本地日期；超限 ask/verify/batch 退出码 1、serve 返回 429；doctor 新增用量检查行）。
- 测试结果：111 passed, 3 skipped（新增 22 个用例）；doctor 6/6 PASS（含 daily_call_cap used=0/1000）。
- 提交：待本轮提交后填写 hash（见 git log）。
- 下一轮建议：v0.2 其余两项——`ask`/`verify` 结果缓存，其次 golden 集扩充到 30 题。