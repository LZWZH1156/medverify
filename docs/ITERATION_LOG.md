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

## 2026-12-31 — v0.2 地基第一项 + CI 修复（手动触发）

- 做了什么：num_ctx / num_predict 分任务预算（`config.yaml` 新增 generation / verification 段；OllamaClient 实例默认值 + 显式参数优先；rag 透传；doctor 打印生效预算）；base_url 全走配置。修复 CI 两次失败的根因：`cmd_doctor` 把可选依赖 medeval 当硬门槛，CI 环境未安装 medeval 时 doctor 退出码为 1 —— 改为 WARN 软提示、不影响退出码；顺带把 CI 的 checkout/setup-python 升到 v5/v6 消掉 Node 20 弃用警告。
- 测试结果：129 passed, 3 skipped（新增 18 个配置预算测试）；模拟无 medeval 环境 doctor exit 0；GitHub CI run 52892071259 success（26s）。
- 提交：`f025985`（已推送）。
- 下一轮建议：v0.2 地基第二项——增量索引（sha256 复用），或结果缓存。