# 迭代日志（ITERATION_LOG）

## 2026-12-31 — v0.1.0 初始发布

- 做了什么：六路并行开发完成全部核心模块（store/ingest、bm25、ollama_client/claims、rag/cli、eval_adapter、文档骨架），独立核验 4.6/5 通过，补 test_cli.py 后 89 passed。
- 测试结果：89 passed, 3 skipped；doctor 5/5 PASS；真实 batch 跑通。
- 提交：`4c084af`（已推送 https://github.com/LZWZH1156/medverify）。
- 下一轮建议：v0.2 首选 `daily_call_cap` 强制执行（护栏优先），其次缓存层。