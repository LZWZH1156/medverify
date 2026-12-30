# ROADMAP

## v0.1.0（已发布 2026-12-31）

- [x] 语料摄入与版本管理（chunk 切分、SHA-256 去重）
- [x] 纯 Python BM25 检索（中英文分词）
- [x] RAG 问答（引用强制、证据不足拒答）
- [x] 逐句幻觉质检（四分类判定）
- [x] medeval 适配层（检索指标 / GSB / verdict 统计）
- [x] CLI：doctor / ingest / ask / verify / batch / serve / status
- [x] 89 个测试全过；真实 batch 报告 Recall@5 = 1.0

## v0.2（已发布 2026-12-31）

- [x] `daily_call_cap` 强制执行：CLI 层按 config.yaml 上限计数，超限排队而非丢弃，审计日志可按日统计
- [ ] `ask`/`verify` 结果缓存：以 SHA-256（问题 + 检索 chunk 集 + 模型名 + prompt 版本）为键，重复问题 0 次模型调用
- [ ] golden 集扩充：8 题 → 30 题（虚构/通用科普级），并给出人工金标准标注规范文档

## v0.3

- [ ] `batch` 断点续跑：中断后 `status` 可续跑未完成 run，SQLite runs 状态机幂等
- [ ] `verify` 支持批量 JSONL 输入与可信度分汇总报告（复用 medeval Wilson CI）
- [ ] 语料版本 diff：重新摄入后 `status` 报告 chunk 增删变化

## v0.4

- [ ] 判定结果双人标注一致性报告（接入 medeval Cohen κ / Krippendorff α）
- [ ] PyPI 发布准备：打包检查、元数据完善、发布说明
- [ ] 文档站（GitHub Pages）

## 长期

- [ ] 多模型横向对照（同一 golden 集，GSB + Wilson CI）
- [ ] 归档格式 v1 冻结与弃用策略