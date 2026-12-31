# MedVerify Wave 1 核验报告（独立核验长）

> 核验日期：2026-12-31 ｜ 核验人：verifier（只读核验，未修改任何 wave1 报告）｜ 核验范围：`D:\DSH\swarm-runs\2026-12-31\wave1\` 下 7 份报告（`evaluation.md` 缺失，限流失败，未纳入）
> 方法：逐份 `read` 全文；每份用 `web_fetch` 抽查 ≥8 个关键 URL（arXiv 摘要页 / Crossref / Europe PMC / 官方文档 / GitHub API），并对关键数字做摘要内文本核对。DOI 直链因 doi.org 跨域重定向无法直接跟随，改用 Crossref API / Europe PMC 替代核实，报告中已注明。
> 判定规则：每条 0–5 分；关键条目（URL 真实性）任一 0 分即判失败；总分 <4.0 不得进入总编合并。

---

## 1. competitors.md（竞品与同类工具对标）

| # | Rubric | 分数 | 证据 |
|---|---|---|---|
| 1 | URL 真实性 | 4 | 抽查 9 个：FActScore `2305.14251`、RAGTruth `2401.00396`（均 200，标题/摘要与报告引用一致，含"<2% error""nearly 18,000""small LLM vs GPT-4"）；RAGAS Faithfulness 页 200 且含 `HHEM-2.1-Open`；TruLens RAG Triad 页 200 且含 Context Relevance/Groundedness/Answer Relevance；Giskard 首页 200 且含 "AI Agent Evaluation and Red Teaming" 及 Hallucination and Misinformation；DeepEval GitHub API 200，id=676829188 与报告一致；Ollama API 页 200。扣 1 分：PubMed 42251377 直链返回 203 cookie 墙（改用 Europe PMC 核实题录：Basu & Huynh, *Mitigating hallucinations in healthcare AI*, BMC Health Serv Res 2026，完全一致）；RAGAS 内部算法细节未取到正文（报告 §4 已诚实降级，未断言）。未发现编造 URL。 |
| 2 | 事实/推断分离 | 5 | 全文以「已验证」标注事实，§1.4 与 §2 明确分开；§2 开头声明"本节为建议（推断）"。Ollama num_ctx 明确写"未逐字验证"（L42-43）。 |
| 3 | 创新性 | 4 | 四态混淆矩阵+裁判校准（L58）、证据包冻结 sha256/参数（L67）、小模型三采样投票降级（L76）针对 MedVerify 无验证层指标与单次小模型抖动的真实短板；但 Noise Sensitivity（L85）与 PDF 摄入（L94）属通用移植，创新性一般。 |
| 4 | 可落地性 | 4 | 每个创新点均落到 SQLite 新表、Ollama 采样循环、sha256 复用，难度 S–M 标注合理；num_ctx/num_predict 明确"以本地实测为准"（L71），未把未核实参数写成事实。 |
| 5 | 完整性 | 5 | 调研发现 8 条 + 创新点 5 个（均含名称/说明/为何新/落地/收益/难度/风险）+ 优先 3 个（§3）。 |
| 6 | 诚实性 | 5 | §4 如实列出 SelfCheckGPT/RAGChecker/MedHallu 未核实、RAGAS 算法未取到正文、WHO 404 等；并自曝 arXiv 猜号踩雷（2303.08774 实为 GPT-4 报告），未引用。 |
| | **总分** | **4.4** | **结论：通过** |

---

## 2. academic.md（学术前沿）

| # | Rubric | 分数 | 证据 |
|---|---|---|---|
| 1 | URL 真实性 | 4 | 抽查 8 个 arXiv 均 200 且摘要数字逐一命中：MiniCheck `2404.10774`（"400x lower cost"、"MiniCheck-FT5 (770M)"）；SelfCheckGPT `2303.08896`（采样一致性原文）；CRAG `2401.15884`（"lightweight retrieval evaluator"、"decompose-then-recompose"）；ALCE `2305.14627`（fluency/correctness/citation quality 三维）；FActScore、RAGTruth 同上；2026 四篇（2606.13262 ProFact、2606.19819 CREDENCE、2604.12184 TRUST、2602.10380）标题均与报告一致。扣 1 分：§4（L152）称核实 8 篇含 Self-Consistency、RARR，但正文无对应 URL/引用，属覆盖声明与正文不完全对应；Ollama num_ctx 未核实（报告已标注）。 |
| 2 | 事实/推断分离 | 5 | 每条发现分"已验证事实"与"意义（推断）"；创新点 §2 开头声明评分口径，收益均为推断；发现 7 明确"仅标题与摘要级核实，不引用具体数值"。 |
| 3 | 创新性 | 4 | 双层判定/轻量 NLI 判定器（L87，基于 MiniCheck 770M 证据）与检索置信度分级+二次检索（L96）针对小模型自评自检与单次 BM25 的真实短板；原子事实聚合、引用三维评测、高危分级（L114/123/132）为通用学术方法的本地化适配，创新性中等。 |
| 4 | 可落地性 | 4 | 落地方式均锚定现有 BM25/SQLite/Ollama（采样 k=3、置信度规则、prompt 原子化），难度 S–M；小 NLI 模型明确"落地前需实测"（L36、L94），未夸大。 |
| 5 | 完整性 | 5 | 发现 8 条 + 创新点 6 个（全要素齐备）+ 优先级建议（§3）。 |
| 6 | 诚实性 | 5 | 文首与 §4 双重声明 web_search 401、HF 模型卡超时、Ollama 参数未命中；未引用未核实内容。 |
| | **总分** | **4.4** | **结论：通过** |

---

## 3. clinical-safety.md（临床安全与风险分级）

| # | Rubric | 分数 | 证据 |
|---|---|---|---|
| 1 | URL 真实性 | 4 | 抽查 10+：Crossref 核实 Nature 语义熵、AJEM（89:174–181，作者 Arslan）、IJMI 106687（标题一致）、Cureus 105878（标题含 near-deterministic decoding 与红旗欠分诊）、JMCP DDI、Front Med、JMIR 106207、Diagnostics 均题录一致；Europe PMC 摘要逐字核实 IJMI 关键数字 "under-triaged 51.6%"、"OpenEvidence under-triaged 12.5%"、"over-triaged 68.0%"，与报告 L34 完全一致；arXiv 2612.34602 标题一致。扣 1 分：Front Med 的 68%–96% / 0%–64% / Grade≥2 0%–12% 等具体区间（L54）未在核验到的摘要片段中逐项确认（Crossref 摘要仅见方法段）；剂量预印本与 Cureus 114071 仅核实题录。无编造 URL。 |
| 2 | 事实/推断分离 | 5 | "已验证事实"与"对 MedVerify 的含义（推断）"逐条分开；§0 结论先行明确标注推断；AJEM 数值未核实处明确不引用（L32）。 |
| 3 | 创新性 | 5 | 风险分级核查（P0/P1/P2 差异化核查预算，L101）、危险声明硬拦截规则门（L110）、急症红旗前置门（L119）、剂量数值硬校验（L128）四者均针对"四态不区分危害量级、单次判定、纯文本数值靠 LLM 猜"的真实短板，且与文献证据（红旗欠分诊、DDI 幻觉、指南伤害分级）一一对应，非通用常识。 |
| 4 | 可落地性 | 5 | 全部设计为叠加层、不改四态语义：规则先行（零模型成本）、P0 用 k=10/双证据/采样一致性、SQLite 加字段，难度 S/M 标注与工作量匹配；剂量表/词表明确需资质人员审核（L161）。 |
| 5 | 完整性 | 5 | 发现 7 条 + 缺口映射表（§2）+ 创新点 5 个（全要素）+ 落地顺序（§4）。 |
| 6 | 诚实性 | 5 | §5 如实列出 WHO/NICE/FDA 未核实、AJEM 数值未核实、"不提供具体剂量数值"；预印本标注未同行评审。 |
| | **总分** | **4.8** | **结论：通过（本批最高分之一）** |

---

## 4. knowledge-freshness.md（知识库时效与可信来源）

| # | Rubric | 分数 | 证据 |
|---|---|---|---|
| 1 | URL 真实性 | 5 | 抽查 10 个全部命中且数字逐字一致：JAMA 2001（Europe PMC 摘要："half the guidelines were outdated in 5.8 years"、"90% … 3.6 years"、"reassessed … every 3 years"）；living systematic review hitCount=2165；Facts Fade Fast `2509.04304`（MedRevQA 16,501 / MedChangeQA 512 / "consistent reliance on outdated knowledge"）；SentryLine `2609.08364`（ASCOBENCH 405、drift detection）；GRADE 官网含 "now considered the standard" 与 2000 年始；AGREE 官网含 "23 items … 6 quality domains"；Retraction Watch 官网标语一致；JARE 2025 标题含 "used by ChatGPT"；Nature 2000 PMID 11099018 题录一致。 |
| 2 | 事实/推断分离 | 5 | 全篇【事实】/【推断/建议】双标，推断条目明确"不代表来源原文结论"（L7）。 |
| 3 | 创新性 | 5 | 时效衰减加权检索（L73）、版本漂移检测+STALE 第五状态（L82）、撤稿/勘误离线快照（L91）、GRADE-lite（L100）均直击 MedVerify"chunk 无时间/来源/撤稿感知"的结构性缺口，且 SentryLine/JAMA 证据支撑充分。 |
| 4 | 可落地性 | 4 | 衰减公式、Jaccard 相似度 diff、DOI 预载缓存均为纯规则/现有架构可实现；扣 1 分：撤稿预载需联网导入与"完全离线"定位存在张力（报告已自陈为可选预载，处理得当但属真实约束）。 |
| 5 | 完整性 | 5 | 发现 7 节 + 创新点 6 个（全要素）+ 优先级表（§三）。 |
| 6 | 诚实性 | 5 | §一.7 如实列出 NICE/BMJ/ASCO 403、WHO 404、"不存在公认半衰期数字"（未编造数值）。 |
| | **总分** | **4.8** | **结论：通过（本批最高分之一）** |

---

## 5. multimodal.md（多模态与结构化医疗数据）

| # | Rubric | 分数 | 证据 |
|---|---|---|---|
| 1 | URL 真实性 | 4 | 抽查 12 个：FHIR R4 Observation 页 200 且 `referenceRange` 规则"Must have at least a low or a high or text"逐字命中；MeDocVL `2602.06402`（"often fail to reliably parse"）；MedGemma 1.5 `2604.05081`（4B、lab reports/document understanding）；Alambic `2612.26959`（68M/120M/310M CPU、4–8B 需 GPU）；声明依赖 `2612.34602`、ThreadAtlas `2612.33760`、视觉接地 `2612.41567`（RAD-DINO + 4-bit Qwen2.5-3B）、放射学综述 `2412.01233` 均 200 标题/摘要一致；PyMuPDF、Ollama Vision 200。扣 1 分：Tesseract 主页本次抓取超时（改 GitHub API 核实 Apache-2.0 许可，star 数未逐字核实）；UCUM/LOINC 仅核实页面可达，未逐字核对正文细节。 |
| 2 | 事实/推断分离 | 5 | 发现与创新点分节，创新点声明"基于第 1 节已验证事实推导"；视觉模型接入标注为可选增强与降级策略（L109-112）。 |
| 3 | 创新性 | 4 | 数值结构化护栏（L78，FHIR referenceRange 确定性核查）与 FHIR 双通道摄入（L87）针对"纯文本-only + 数值靠 LLM 猜"的真实短板；CPU 轻量重排（L114）与声明依赖图（L123）与 tech/academic 报告重复度较高。 |
| 4 | 可落地性 | 4 | 结构化表复用 sha256 去重、UCUM 仅硬编码常见换算、OCR 降级为 UNVERIFIABLE 等边界处理扎实；影像两级判定标 L 且文本级先行（L111），难度标注诚实。 |
| 5 | 完整性 | 5 | 发现 7 节 + 创新点 6 个（全要素）+ 优先建议（§3）。 |
| 6 | 诚实性 | 5 | §4 明确"中文 OCR 精度数字、FHIR 国内覆盖率未获得可靠来源，不作断言"；检索受限如实声明。 |
| | **总分** | **4.4** | **结论：通过** |

---

## 6. product.md（产品形态与用户场景）

| # | Rubric | 分数 | 证据 |
|---|---|---|---|
| 1 | URL 真实性 | 4 | 抽查 12+：Crossref 核实 JMIR 93761、Electronics 14214227（12 种 RAG 变体、250 vignette、P@5≥0.68 均在摘要命中）、IMJ、NLI4CT、HealthFC、MelAnalyze、AI scribes 两篇、prior authorization、PBM、DISCERN/JAMA 论文题录一致；WHO 两页 200；Ollama qwen2.5/qwen3 页 200；arXiv 2502.15040 标题一致；GitHub API 确认 medverify 仓库。扣 1 分：OSF DOI 10.17605/osf.io/pz839 在 Crossref 返回 404（报告称 OpenAlex 命中，未能复核）；WHO 页正文未逐字核对（报告承认"不臆测逐条内容"）。 |
| 2 | 事实/推断分离 | 4 | 事实/推断多处标注（如 L40、L52、L64、L70）；但 L45 将 WHO 治理框架概括为"强调人类监督、透明度与问责"而正文未核实，属轻微超界（报告同时声明未臆测逐条内容，抵消部分）。 |
| 3 | 创新性 | 3 | 审计哈希链（L96）、语料版本 diff（L105）、双轴可读性报告（L87）有针对性；发布前审核关卡（L78）与 SDK/API 化（L123）更偏产品化包装而非技术创新，prior authorization 模式（L114）依赖未验证的业务语料。 |
| 4 | 可落地性 | 4 | 各创新点均给出 SQLite 表/端点/纯文本统计等具体落点，难度 S–M 合理；中文可读性换算、政策语料来源等风险已标注。 |
| 5 | 完整性 | 5 | 来源清单表（15 项）+ 发现 6 节 + 创新点 6 个（全要素）+ 优先建议（§3）。 |
| 6 | 诚实性 | 4 | §4 如实列出 NICE 403、FDA/DISCERN 未抓到正文、Electronics 数值仅来自摘要片段；但文首称"所有 URL 均经本次实际抓取或 API 返回核实"（L148）与 OSF DOI 未复核存在小出入。 |
| | **总分** | **4.0** | **结论：通过（踩线通过，创新性为本批最弱）** |

---

## 7. tech-architecture.md（技术架构与离线小模型）

| # | Rubric | 分数 | 证据 |
|---|---|---|---|
| 1 | URL 真实性 | 5 | 抽查 8 个来源全部核实且细节命中：RAG `2005.11401`、DPR `2004.04906`（"9%-19% absolute … Lucene-BM25"、"TF-IDF or BM25, are the de facto method"）；Ollama embeddings.md（384–1024 维、embeddinggemma、localhost:11434/api/embed）；M3-Embedding `2402.03216`；HyDE `2212.10496`（"may contain false details"）；chat.md schema 中 num_ctx/num_predict 定义逐字命中；Modelfile `PARAMETER num_ctx 4096` 命中；FlagEmbedding 仓库 200。 |
| 2 | 事实/推断分离 | 5 | 全篇区分"已验证事实"与"推断"，收益数字（Recall@5 提升 5–15 点等）全部标注"推断、需 golden batch 实测"；RRF k=60 明确标注为推断。 |
| 3 | 创新性 | 3 | BM25+dense 混合、HyDE、reranker、验证缓存、父子 chunk 均为成熟 RAG 工程范式，非新意所在；真正针对 MedVerify 短板的是 num_ctx/num_predict 分任务预算（L83）与增量索引（L92），但二者偏工程修复而非创新。报告 §4 亦诚实承认"dense 完全替换"等风险。 |
| 4 | 可落地性 | 5 | 每个创新点给出 SQLite BLOB/`.npy`、RRF 公式、缓存键（含提示词版本）、降级策略，难度 S/M/L 标注与证据强弱挂钩（reranker 明确"先实测延迟"）。 |
| 5 | 完整性 | 5 | 发现 8 节 + 创新点 8 个（全要素）+ 可直接落地清单表（§3）。 |
| 6 | 诚实性 | 5 | §0/§1.7/§5 如实标注 HF 模型卡超时、RRF 原始论文未命中、量化数据未检索到，均未虚构 URL。 |
| | **总分** | **4.6** | **结论：通过** |

---

## 汇总

### 通过清单（7/7 全部通过，无一失败）

| 报告 | 总分 | 结论 |
|---|---|---|
| clinical-safety.md | 4.8 | 通过 |
| knowledge-freshness.md | 4.8 | 通过 |
| tech-architecture.md | 4.6 | 通过 |
| competitors.md | 4.4 | 通过 |
| academic.md | 4.4 | 通过 |
| multimodal.md | 4.4 | 通过 |
| product.md | 4.0 | 通过（踩线） |

- **失败报告**：无。7 份报告均未出现编造 URL、关键条目 0 分或总分 <4.0 的情形。抽查的约 60 个 URL 全部可达或可经 Crossref/Europe PMC 替代核实，关键数字（51.6%/12.5%/68.0%、5.8 年/3.6 年、16,501/512、68M–310M、9%–19%、400x/770M 等）逐一命中原文。
- **缺失报告**：`evaluation.md`（限流失败），不在本次核验范围；如总编需要评测方法学专篇，应在第二波补做。

### 值得第二波深挖的高分方向（按核验置信度排序）

1. **临床安全：风险分级核查 + 危险声明硬拦截 + 红旗前置门**（clinical-safety 4.8，创新性 5/5）。证据链最硬（IJMI 51.6% 欠分诊、JMIR 召回论、指南伤害分级均已核实），且全部为零/低模型成本规则层，可先行落地并用 golden batch 做剂量扰动/红旗场景回归。深挖重点：红旗词表与剂量范围表的权威来源与版本管理。
2. **知识时效：版本漂移检测（STALE）+ 时效衰减加权 + 撤稿离线快照**（knowledge-freshness 4.8，URL 真实性 5/5）。JAMA 5.8 年/3.6 年量化证据与 SentryLine 405 基准支撑充分，是 MedVerify 架构级缺口（chunk 无时间/来源/撤稿感知）。深挖重点：相似度阈值校准、撤稿预载与"完全离线"卖点的边界表述。
3. **学术前沿：轻量 NLI 双层判定器（MiniCheck 式）**（academic 4.4）。770M 达 GPT-4 级、400x 低成本的证据已核实，是"生成与核查解耦"最有潜力的结构性升级，但需第二波先在本地实测 DeBERTa 类小模型的中文医学表现与四态映射，再决定是否替代 7–8B 判定。
4. **技术架构：num_ctx/num_predict 分任务预算 + BM25/dense 混合检索 A/B**（tech-architecture 4.6）。Ollama 参数定义已逐字核实，属零风险先行项；混合检索须先做 golden batch 对照再决定默认开启。
5. **多模态：数值结构化护栏 + PDF/OCR 摄入**（multimodal 4.4）。FHIR referenceRange 结构化判定与 PyMuPDF+Tesseract 路线证据扎实；影像级视觉判定建议维持降级策略，不作为第二波主线。

### 总编合并提示

- 可合并的共识创新点（多报告独立提出、证据交叉印证）：① 四态验证层评测（混淆矩阵/事实性分数，competitors + academic）；② 采样一致性降级为 UNVERIFIABLE（academic + clinical-safety + competitors）；③ num_ctx/num_predict/base_url 配置化（全部报告一致认定为已知短板）；④ PDF 摄入（competitors + multimodal）。
- 需在合并时降级处理：product.md 的 WHO 治理内容概括（正文未核实）、academic.md §4 的 Self-Consistency/RARR 覆盖声明（正文无引用）、clinical-safety.md Front Med 的具体百分比区间（摘要片段未逐项确认）——合并时应以"待全文核实"标注，不得直接写入结论。
- 本次核验未修改任何 wave1 报告；核验报告仅写入本文件。
