# MedVerify 创新提案（蜂群总编合并）

> 项目：https://github.com/LZWZH1156/medverify ｜ 本地离线医疗 AI 答案验证：RAG + 逐声明（claim）幻觉检测，Python CLI + Ollama 本地小模型（qwen2.5:7b / qwen3:8b）+ BM25 + SQLite，逐声明四态判定（SUPPORTED / UNSUPPORTED / CONTRADICTED / UNVERIFIABLE）。
> 调研方式：8 路全网检索（第一波）→ 独立核验长按 rubric 抽查约 60 个 URL（7 份报告总分 4.0–4.8 全部通过，无编造）→ 3 路深挖（第二波）→ 总编合并。所有创新点均约束在「离线 + 本地小模型 + BM25/SQLite 现有架构」内。
> 报告集：`swarm-runs/2026-12-31/wave1/`（8 份）+ `wave2/`（3 份深挖）+ `verification.md`（核验）。

---

## 一、总编结论：MedVerify 的真正短板只有三个

核验长与 11 份报告的共识：MedVerify 的架构本身（离线、逐声明、四态）已经成立，短板集中在三处——

1. **验证层从未被度量**：batch 只有 Recall@5，裁判（7–8B 小模型）本身的准确率、一致性、校准从未被评估；四态判定可能是「错得有信心」。
2. **四态不区分危害量级**：「剂量写错 10 倍」和「症状描述略有出入」在报告里同等严重；也没有任何规则层先于模型拦截危险声明。
3. **知识库没有时间与来源感知**：chunk 只有 sha256，没有发布日期、版本、来源等级、撤稿状态；指南过时（JAMA 实证：3.6 年跌破 90% 有效、5.8 年约半数过时）时系统毫无感知。

以下提案按「先修地基 → 再加安全层 → 最后做结构性升级」排序，每项标注难度（S/M/L）、证据与风险。

---

## 二、第一层：地基修复（S 级，1–2 周可完成，零风险）

### 1. num_ctx / num_predict 分任务预算 + base_url 配置化
- **做什么**：生成与逐声明验证分开设置上下文长度与最大生成 token；Ollama 地址走 `config.yaml` 而非硬编码。
- **为什么**：这是全网 8 路报告一致认定的已知短板；Ollama 官方 API 已支持 `options.num_ctx` / `num_predict`（核验逐字命中 https://docs.ollama.com/api/chat.md ）。验证任务上下文过短会截断证据，过长会浪费小模型算力——这是所有后续创新的前提。
- **难度 S**。先做这一项，后面所有实验才有可比基线。

### 2. 增量索引（sha256 复用）
- **做什么**：文档未变时跳过重切与重算；引入 embedding 后复用已算向量。
- **为什么**：现有 sha256 指纹机制已具备一半基础，纯工程收益，无算法风险。来源：工程推断（已在报告中标注，非外部文献）。

### 3. 验证层评测：四态混淆矩阵 + 裁判校准集
- **做什么**：给 golden batch 增加人工标注的四态金标，报告混淆矩阵、逐类 F1、证据顺序交换一致性；把 batch 从单一 Recall@5 升级为「检索指标 + 判定指标」双层。
- **证据**：FActScore 原子事实分解思路 https://arxiv.org/abs/2305.14251 ；MT-Bench 证明 LLM-as-judge 存在位置/啰嗦/自我偏好偏差 https://arxiv.org/abs/2306.05685 ；竞品路核验 4.4 分。
- **难度 M**，但这是后面所有「升级判定器」决策的度量前提——没有它，换任何判定器都是盲选。

### 4. 忠实度三联指标（纯聚合现有产物）
- **做什么**：用 golden 的 `relevant_chunk_ids` + verify 四态聚合出 Context Precision / Faithfulness / Answer Relevance 三个指标，不需要新模型。
- **证据**：ARES https://arxiv.org/abs/2311.09476 ；RAGAS https://arxiv.org/abs/2309.15217 。难度 S–M。

---

## 三、第二层：临床安全层（最高分方向，核验 4.8，规则优先、零模型成本）

### 5. 风险分级核查（Risk-Tiered Verification）
- **做什么**：声明先分级：P0（剂量数值 / 急症 / 禁忌 / 相互作用）→ P2（一般陈述）。分级由**确定性规则**判定，小模型只做 P1 模糊归级且**不得降级 P0**；仅 P0 做多证据、二次复核与采样一致性，把核查预算用在刀刃上。
- **证据**：DDI 评估显示 LLM 会幻觉、识别不一致且过度自信 https://doi.org/10.18553/jmcp.2026.32.9.1076 ；急症欠分诊率 51.6%（消费者级助手）vs 12.5%（检索增强专科平台） https://doi.org/10.1016/j.ijmedinf.2026.106687 ；第二波深挖已给出 `safety.py` 规则顺序与接入点（`rag` 层正交叠加，不改 `parse_verdict` 四态枚举）。
- **难度 M**。

### 6. 危险声明硬拦截 + 剂量数值硬校验（fail-closed）
- **做什么**：规则层先于模型判定：剂量数值与单位换算后比对范围，越界即拦截；禁忌/相互作用配对表命中即拦截；未知药或单位模糊时**降级而非放行**（fail-closed）。
- **落地原料（已实证）**：openFDA 结构化标签（`warnings` / `dosage_and_administration`，构建期拉取、运行时零联网） https://api.fda.gov/drug/label.json ；RxNav 提供 RxCUI/别名归一化锚点 https://rxnav.nlm.nih.gov/REST/drugs.json 。
- **注意**：openFDA `drug/event` 仅可作候选挖掘排序，不能直接当禁忌事实；ISMP 高警示清单细节本轮未核实，落地前需资质人员审核词表。**难度 M。**

### 7. 急症红旗前置门（Red-Flag Pre-Screen）
- **做什么**：在 `answer_question` 检索**之前**扫描红旗症状（胸痛放射、呼吸困难、意识障碍等），命中即短路返回转诊模板，不调用模型、不耗预算；紧急电话走 config，禁止硬编码。
- **证据**：近确定性解码（temperature 0.0）下红旗欠分诊依然存在 https://doi.org/10.7759/cureus.105878 ；种子词典来源 NHS 心梗页 https://www.nhs.uk/conditions/heart-attack/ 。
- **验收线（深挖方案）**：合成金标 200 条，红旗 recall ≥0.95、误报 ≤5%、κ ≥0.80。**难度 M。**

---

## 四、第三层：知识时效层（核验 4.8，架构级缺口，深挖已纠正一处关键错误）

### 8. STALE 第五状态（正交叠加层，不是第五个模型输出）
- **做什么**：`effective_verdict = raw_verdict × freshness`，优先级：撤稿（P0）> 全部证据被取代（P1）> 部分取代（P2）> 超龄（P3）> 勘误（P4）> UNKNOWN。撤稿证据的 claim 强制降为 UNVERIFIABLE，勘误只警告不门控。
- **为什么必须这样设计**：本地代码核查发现 `claims.py` 的 `parse_verdict` 会把不在四态集合内的 verdict 一律降级为 UNVERIFIABLE——若把 STALE 做成模型输出，必被吞掉。深挖已给出 `chunk_occurrences` / `chunk_drift` 新表与优先级表。
- **证据**：SentryLine 时序验证 + 漂移检测先例 https://arxiv.org/abs/2609.08364 。**难度 M。**

### 9. 时效衰减加权 + 版本漂移检测
- **做什么**：BM25 打分后乘性衰减 `final = bm25 × exp(-age/τ)`（τ=3.0 年，`w_min=0.25` 防老证据消失，被取代权重 0.1，撤稿权重 0）；`freshness=None` 时排序逐位一致、零回归。新版入库时做两遍对齐（精确哈希 → 同 seq 配对 → 相似度贪心匹配）定位受影响 claim——因为固定 420 字符步长下，中部插入一句会让后续 chunk 全部错位，纯 sha256 精确匹配不够。
- **证据**：JAMA 2001（3.6 年跌破 90% 有效、5.8 年约半数过时，建议每 3 年复评） https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID:11572738&format=json&pageSize=1&resultType=core 。**难度 M。**

### 10. 撤稿/勘误离线快照
- **做什么**：只在显式 `refresh-metadata` 时联网拉取 Crossref / Europe PMC 元数据并缓存到 `source_health` 表，运行时只读；无快照记 UNKNOWN，**不默认 OK**。
- **纠正记录**：第一波称撤稿信号在 Crossref `relation` 字段——第二波深挖用 5 条实测记录证伪（`relation` 全部为 `{}`）；真实信号是 Crossref `updated-by`/`update-to` 的 `type:"retraction"|"erratum"` 与 Europe PMC `pubTypeList`（`Retracted Publication` 等）+ `commentCorrectionList`，且必须用 `resultType=core`。**难度 M。**

### 11. GRADE-lite + 知识库健康度仪表盘
- **做什么**：chunk 元数据引入 high/moderate/low/very_low 确定性分级（显式声明或按来源类型推断）；`doctor` 扩展统计各来源年龄分布、超 3 年复评周期文档数、superseded 与撤稿标记数，输出「优先更新清单」。
- **证据**：GRADE 是指南制定事实标准 https://www.gradeworkinggroup.org/ 。**难度 S–M。**

---

## 五、第四层：判定升级（先实测、后集成——证据缺口是决定性约束）

### 12. 双层判定：轻量 NLI 第一层 + 7–8B 第二层
- **做什么**：第一层用轻量 cross-encoder 做高置信三态判定（SUPPORT/CONTRADICT/NEUTRAL）；中置信、证据分歧、高风险（数字/剂量/否定）升级 7–8B；**UNSUPPORTED 只由第二层给出**以抑制过度批判；无证据 → UNVERIFIABLE 而非 UNSUPPORTED。
- **关键证据缺口（深挖结论）**：MiniCheck（770M、约 400 倍成本优势 https://arxiv.org/abs/2404.10774 ）只有**英文通用**事实核查证据，官方模型无中文/医学版本；中文医学已有基准（MedFact，1,321 问题 / 7,409 claim https://arxiv.org/abs/2509.17436 ）但**轻量 NLI 在中文医学上的评测为零**（arXiv 检索 0 条）。因此先做最小验证实验：MedFact train + golden 300–500 条分层抽样，三组对照（单层 Ollama / L1-only / 双层），通过线：macro-F1 非劣效 ≤2 个百分点、升级率 ≤40%、CONTRADICTED 召回不降、SUPPORTED 精确率不降；任一不满足即不集成。
- **难度 L（实验 S、集成 M–L）**。这是唯一可能成为「结构性差异化」的方向，但绝不能先承诺 400 倍优势。

### 13. 采样一致性自检 + 原子事实粒度规范
- **做什么**：每条 claim 本地采样 3 次投票，不一致降级为 UNVERIFIABLE，分流「模型不稳定」与「证据缺失」；claim 拆分按原子事实粒度规范（一个 claim 一个可判定事实），用事实性分数替代单一 Recall@5。
- **证据**：SelfCheckGPT https://arxiv.org/abs/2303.08896 ；FActScore https://arxiv.org/abs/2305.14251 ；RAGTruth（词级标注 + 强度分级） https://arxiv.org/abs/2401.00396 。**难度 S–M。**

### 14. 检索置信度分级 + 低置信二次检索（离线版 CRAG）
- **做什么**：先评估 BM25 检索质量（top-k 分数分布、证据覆盖），低置信时二次检索（改写查询/扩 k），减少假 UNSUPPORTED。
- **证据**：CRAG https://arxiv.org/abs/2401.15884 。**难度 M。**

---

## 六、第五层：数据与产品扩展（中期，证据扎实但收益靠场景）

### 15. 数值结构化护栏 + FHIR Observation 双通道摄入
- **做什么**：四态判定前先做确定性数值核查（数值 vs 参考范围、单位换算）；FHIR `Observation`（`valueQuantity` / `referenceRange` / `code`）结构化通道优先判定，自由文本通道兜底。
- **证据**：FHIR R4 Observation 规范 https://www.hl7.org/fhir/R4/observation.html ；UCUM 单位标准 https://ucum.org/ucum.html ；LOINC 检验编码 https://loinc.org/ 。**难度 M。**

### 16. PDF/扫描件摄入（PyMuPDF 文本层优先 + Tesseract OCR 兜底）
- **做什么**：复用现有 sha256 切 chunk 流程；OCR 失败降级为 UNVERIFIABLE 而非编造。
- **证据**：PyMuPDF 官方文档 https://pymupdf.readthedocs.io/en/latest/ ；Tesseract（Apache-2.0 离线） https://github.com/tesseract-ocr/tesseract 。**难度 M。**

### 17. 发布前审核关卡 + 本地审计日志（哈希链）
- **做什么**：从问答工具升级为「AI 答案发布前一键核查 + 医生签名留痕」的工作流关卡；SQLite WAL 上加 sha256 哈希链审计表，记录模型/语料版本与判定，可离线导出。
- **证据**：AI scribe 研究显示人工复核是采用门槛 https://doi.org/10.3390/healthcare13121447 ；WHO 治理框架方向 https://www.who.int/publications/i/item/9789240029200 （注：WHO 页正文未逐字核实，合并时降级标注）。**难度 M。**

### 18. 双轴报告（证据支持度 × 患者可读性）
- **做什么**：四态判定旁并列输出 Flesch-Kincaid/SMOG 可读性评分，零模型成本。
- **证据**：AI 改善患者教育材料可读性的系统综述 https://doi.org/10.1111/imj.16607 。**难度 S。**

### 19. 评测进阶：拒答校准矩阵 + 难例幻觉注入自测集 + 错误 Taxonomy
- **做什么**：golden 增加不可答题型，度量「该拒答时拒答/误拒率」；用模板扰动 golden 答案生成 hard 幻觉测判定器检出率；四态之上加二级错误标签（数值/剂量、实体混淆、时态/范围、编造来源）。
- **证据**：AbstentionBench https://arxiv.org/abs/2506.09038 ；MedHallu（10,000 对，hard 类最佳 F1 仅 0.625） https://arxiv.org/abs/2502.14302 ；幻觉分类综述 https://arxiv.org/abs/2311.05232 。**难度 M。**

---

## 七、建议路线图

| 阶段 | 内容 | 验收标准 |
|---|---|---|
| **v0.2 地基**（先做） | 1 num_ctx/num_predict/base_url 配置化；2 增量索引；3 四态混淆矩阵 + 裁判校准集；4 忠实度三联指标 | golden batch 报告同时给出检索指标与判定指标；现有测试零回归 |
| **v0.3 安全层** | 5 风险分级；6 危险声明硬拦截 + 剂量校验；7 红旗前置门；13 采样一致性 | 合成金标 200 条：红旗 recall ≥0.95、误报 ≤5%、κ ≥0.80 |
| **v0.4 时效层** | 8 STALE 叠加层；9 时效衰减 + 版本漂移；10 撤稿快照；11 GRADE-lite + 健康度仪表盘 | `freshness=None` 排序逐位一致；撤稿证据 claim 强制降级；Exp A–D 夹具实验通过 |
| **v0.5 判定实验** | 12 双层 NLI 最小验证实验（先实验、后集成） | 四项通过线全满足才集成，否则维持单层 |
| **v1.0 数据与产品** | 15 FHIR 双通道；16 PDF/OCR；17 审核关卡 + 审计日志；18 双轴报告；19 评测进阶；14 CRAG 二次检索 | 按场景分批上线，每项带 golden 回归 |

## 八、明确不建议 / 需谨慎

1. **不要用 dense 检索完全替换 BM25**：DPR 的 9%–19% 提升来自开放域 QA，医疗术语场景未验证；应做 BM25 + dense 混合 A/B（RRF 融合），先 golden 对照再定默认。证据：DPR https://arxiv.org/abs/2004.04906 。
2. **HyDE 假设文档绝不进入生成与验证链路**：论文自述假设文档「可能含虚假细节」 https://arxiv.org/abs/2212.10496 ，只可用作检索侧扩召回。
3. **不要先承诺轻量 NLI 的 400 倍优势**：中文医学评测缺失是决定性缺口（见 12）。
4. **不要把 STALE 做成模型输出**：`parse_verdict` 会吞掉非四态标签（见 8）。
5. **不要把 openFDA `drug/event` 当禁忌事实**：仅作候选挖掘排序（见 6）。
6. **reranker 须先实测 CPU 延迟再决定**：BGE-reranker 规格与延迟本轮未核实。
7. **影像级视觉判定维持降级策略**：文本级先行，影像证据缺失时降级 UNVERIFIABLE，不误报 SUPPORTED。

## 九、诚实声明与核验留痕

- 第一波 7 份报告经独立核验长抽查约 60 个 URL 全部通过（总分 4.0–4.8）；评测路因限流两次失败，第三次补派完成，lead 亲自抽查其 3 条关键证据（AbstentionBench / MedHallu / ARES 标题一致）。
- 全程 `web_search` 因 DeepSeek 搜索端点 401 不可用，各路改用 web_fetch 直连 arXiv / Crossref / Europe PMC / 官方文档核实；未核实项（NICE 403、HF 模型卡超时、ISMP 清单、部分 2026 论文仅摘要级）已在各报告如实标注，本提案未将其写成事实。
- 合并时降级处理：product.md 的 WHO 治理概括（正文未核实）、academic.md §4 的 Self-Consistency/RARR 覆盖声明（正文无引用）、clinical-safety.md 的 Front Med 百分比区间（摘要片段未逐项确认）——本提案未直接引用这些内容。
- 第二波深挖纠正了第一波一处关键错误：撤稿信号不在 Crossref `relation` 字段（见 10），以深挖实测为准。
- 本提案为调研结论，未修改仓库任何代码；全部中间报告见 `swarm-runs/2026-12-31/`。
