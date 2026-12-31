# ROADMAP

> 来源：2026-12-31 蜂群调研总编合并提案（`docs/proposals/2026-12-31-swan-innovation-proposal.md`，核验 4.0–4.8），按「先修地基 → 再加安全层 → 时效层 → 判定实验 → 数据与产品」五层重排。原始调研报告存于 `swarm-runs/2026-12-31/`（本机）。

## v0.1.0（已发布 2026-12-31）

- [x] 语料摄入与版本管理（chunk 切分、SHA-256 去重）
- [x] 纯 Python BM25 检索（中英文分词）
- [x] RAG 问答（引用强制、证据不足拒答）
- [x] 逐句幻觉质检（四态判定）
- [x] medeval 适配层（检索指标 / GSB / verdict 统计）
- [x] CLI：doctor / ingest / ask / verify / batch / serve / status
- [x] 89 个测试全过；真实 batch 报告 Recall@5 = 1.0

## v0.2.0（已发布 2026-12-31）

- [x] `daily_call_cap` 强制执行：CLI 层预算代理（`budget.py`），计数持久化于 SQLite cache 表、按本地日期；超限 ask/verify/batch 退出码 1、serve 返回 429；doctor 新增当日用量检查行（111 passed）

## v0.2 地基（下一轮起，夜班功能轮自动推进）

- [x] num_ctx / num_predict 分任务预算 + base_url 配置化（生成与验证分开设上下文/生成上限；Ollama 地址走 config.yaml 不硬编码）——所有后续实验的可比基线（已交付 `f025985`，129 passed，CI 绿）
- [ ] 增量索引（sha256 复用）：文档未变时跳过重切与重算
- [ ] 验证层评测：四态混淆矩阵 + 裁判校准集（golden 增人工四态金标；报告混淆矩阵、逐类 F1、证据顺序交换一致性；batch 从单一 Recall@5 升级为「检索指标 + 判定指标」双层）
- [ ] 忠实度三联指标：Context Precision / Faithfulness / Answer Relevance（纯聚合 golden 的 relevant_chunk_ids + verify 四态，无需新模型）
- [ ] `ask`/`verify` 结果缓存：以 SHA-256（问题 + 检索 chunk 集 + 模型名 + prompt 版本）为键，重复问题 0 次模型调用
- [ ] golden 集扩充：8 题 → 30 题（虚构/通用科普级），并给出人工金标准标注规范文档

## v0.3 临床安全层（规则优先、零模型成本）

- [ ] 风险分级核查（Risk-Tiered Verification）：P0（剂量数值 / 急症 / 禁忌 / 相互作用）→ P2（一般陈述），确定性规则分级，小模型只做 P1 模糊归级且不得降级 P0；仅 P0 多证据、二次复核与采样一致性
- [ ] 危险声明硬拦截 + 剂量数值硬校验（fail-closed）：剂量数值与单位换算后比对范围，越界即拦截；未知药或单位模糊时降级而非放行。原料：openFDA 结构化标签（构建期拉取、运行时零联网）；openFDA drug/event 仅作候选挖掘排序，不当禁忌事实
- [ ] 急症红旗前置门（Red-Flag Pre-Screen）：`answer_question` 检索之前扫描红旗症状，命中即短路返回转诊模板，不调用模型；紧急电话走 config，禁止硬编码。验收线：合成金标 200 条，红旗 recall ≥0.95、误报 ≤5%、κ ≥0.80
- [ ] 采样一致性自检 + 原子事实粒度规范：每条 claim 本地采样 3 次投票，不一致降级为 UNVERIFIABLE

## v0.4 知识时效层

- [ ] STALE 第五状态（正交叠加层，不是模型输出）：`effective_verdict = raw_verdict × freshness`，撤稿证据的 claim 强制降为 UNVERIFIABLE，勘误只警告不门控（注意：`parse_verdict` 会吞掉非四态标签，不得做成模型输出）
- [ ] 时效衰减加权 + 版本漂移检测：`final = bm25 × exp(-age/τ)`（τ=3.0 年，w_min=0.25）；`freshness=None` 时排序逐位一致、零回归
- [ ] 撤稿/勘误离线快照：只在显式 `refresh-metadata` 时联网拉取 Crossref / Europe PMC 元数据并缓存，运行时只读；无快照记 UNKNOWN，不默认 OK。撤稿信号是 Crossref `updated-by`/`update-to` 的 `type` 与 Europe PMC `pubTypeList`（非 `relation` 字段）
- [ ] GRADE-lite + 知识库健康度仪表盘：chunk 来源等级 high/moderate/low/very_low；`doctor` 扩展年龄分布、超 3 年复评周期文档数、superseded 与撤稿标记数，输出「优先更新清单」
- [ ] 语料版本 diff：重新摄入后 `status` 报告 chunk 增删变化
- [ ] `batch` 断点续跑：中断后 `status` 可续跑未完成 run，SQLite runs 状态机幂等

## v0.5 判定实验（先实测、后集成）

- [ ] 双层判定最小验证实验：轻量 NLI 第一层 + 7–8B 第二层。先在 MedFact train + golden 300–500 条分层抽样上做三组对照（单层 Ollama / L1-only / 双层），通过线：macro-F1 非劣效 ≤2 个百分点、升级率 ≤40%、CONTRADICTED 召回不降、SUPPORTED 精确率不降；任一不满足即不集成。**不许先承诺 400 倍优势**
- [ ] 检索置信度分级 + 低置信二次检索（离线版 CRAG）

## v1.0 数据与产品

- [ ] 数值结构化护栏 + FHIR Observation 双通道摄入：四态判定前先做确定性数值核查（数值 vs 参考范围、单位换算）；FHIR `valueQuantity` / `referenceRange` / `code` 结构化通道优先判定
- [ ] PDF/扫描件摄入（PyMuPDF 文本层优先 + Tesseract OCR 兜底）；OCR 失败降级为 UNVERIFIABLE 而非编造
- [ ] 发布前审核关卡 + 本地审计日志（哈希链）：SQLite WAL 上加 sha256 哈希链审计表，记录模型/语料版本与判定，可离线导出
- [ ] 双轴报告（证据支持度 × 患者可读性）：四态判定旁并列 Flesch-Kincaid/SMOG 可读性评分，零模型成本
- [ ] 评测进阶：拒答校准矩阵 + 难例幻觉注入自测集 + 错误 Taxonomy（数值/剂量、实体混淆、时态/范围、编造来源）
- [ ] `verify` 支持批量 JSONL 输入与可信度分汇总报告（复用 medeval Wilson CI）
- [ ] 判定结果双人标注一致性报告（接入 medeval Cohen κ / Krippendorff α）
- [ ] PyPI 发布准备：打包检查、元数据完善、发布说明
- [ ] 文档站（GitHub Pages）

## 长期

- [ ] 多模型横向对照（同一 golden 集，GSB + Wilson CI）
- [ ] 归档格式 v1 冻结与弃用策略

## 明确不建议（来自调研第八节，夜班轮次不得采纳）

1. dense 检索完全替换 BM25（应做 BM25 + dense 混合 A/B，RRF 融合，先 golden 对照再定默认）
2. HyDE 假设文档进入生成与验证链路（只可用作检索侧扩召回）
3. 先承诺轻量 NLI 的 400 倍优势（中文医学评测缺失是决定性缺口）
4. 把 STALE 做成模型输出（`parse_verdict` 会吞掉非四态标签）
5. 把 openFDA `drug/event` 当禁忌事实（仅作候选挖掘排序）
6. reranker 未先实测 CPU 延迟前定默认
7. 影像级视觉判定（文本级先行，影像证据缺失时降级 UNVERIFIABLE）