# medverify

本地离线医学 AI 回答逐句质检台：RAG 生成 + 幻觉判定 + medeval 评测。

## 使命

medverify 的使命，是在本地、离线的前提下，对医学 AI 生成的回答做逐句、可追溯的质检：

- 先从本地文档库检索证据，再基于证据生成回答；证据不足时明确拒答，而不是编造。
- 对回答的每一个句子（claim）单独判定：`SUPPORTED` / `UNSUPPORTED` / `CONTRADICTED` / `UNVERIFIABLE`，并给出证据 chunk 引用与判定理由。
- 把检索质量与判定结果落库并汇总为可复现的报告，为医学 AI 的可靠性评估提供可审计的中间产物。

medverify 不做诊断、不替代临床判断；它是质检与评估工具，而非医疗服务。

## 快速开始

要求：Python 3.11+；本地 Ollama 服务（默认 `http://127.0.0.1:11434`，模型 `neuro-qwen:latest`）。

```bash
# 安装（src 布局，零新增依赖：仅标准库 + pydantic / PyYAML / requests）
pip install -e .

# 检查环境：Ollama 健康、模型、磁盘剩余、medeval 可导入、SQLite 可写
medverify doctor

# 导入本地文档（.txt / .md），按 sha256 去重、切 chunk 入库
medverify ingest ./data/docs --source local-docs --version v1

# 基于证据回答问题
medverify ask "胰岛素的储存条件是什么？"

# 校验已有回答的每一句
medverify verify --input answers.jsonl

# 启动本地服务（仅监听 127.0.0.1:8765）
medverify serve --port 8765
```

数据目录默认为 `./data`，可用环境变量 `MEDVERIFY_DATA` 覆盖；配置见 `config.yaml`（PyYAML 可选，缺失时使用默认值）。

## CLI 用法

| 命令 | 作用 |
| --- | --- |
| `medverify doctor` | 环境自检：Ollama health、模型、磁盘剩余、medeval 可导入、SQLite 可写；全部通过 exit 0，否则 exit 1。 |
| `medverify ingest <path> --source <name> --version <v>` | 导入文件或目录，sha256 去重后切 chunk 入库。默认 `source` 为路径父目录名，`version` 为 `v1`。 |
| `medverify ask <question>` | 建 Store 与索引，检索 top-k 证据并生成带 `[chunk_id]` 引用的回答。 |
| `medverify verify --input <jsonl>` | 逐行读取 `{question, answer}`，逐句判定并将 verdicts 以 JSONL 写到 stdout。 |
| `medverify batch --golden <jsonl> --report <md>` | 对 golden 集逐条先问再验，汇总 Recall@5 与 verdict 统计，写 Markdown 报告并落库 runs。 |
| `medverify serve --port 8765` | 本地 HTTP 服务：`GET /health`、`POST /ask`、`POST /verify`，仅绑定 127.0.0.1。 |
| `medverify status` | 列出未完成（未结束）的 runs。 |

示例 `verify` 输入（JSONL，每行一个对象）：

```json
{"question": "胰岛素如何储存？", "answer": "胰岛素应冷藏于 2-8°C。"}
```

示例 `batch` golden 输入（JSONL）：

```json
{"question": "胰岛素如何储存？", "gold_answer": "冷藏于 2-8°C。", "relevant_chunk_ids": ["abc123"]}
```

判定结果字段：`claim`、`verdict`（四类之一）、`evidence_chunk_ids`、`reason`。

## 架构

```mermaid
flowchart TD
    Docs[本地文档 .txt / .md] --> Ingest[ingest.py<br/>sha256 去重 · 切 chunk]
    Ingest --> Store[store.py<br/>SQLite WAL: documents / chunks / runs / cache / verdicts]
    Store --> BM25[bm25.py<br/>BM25Index 倒排索引]
    Q[问题 question] --> RAG[rag.py answer_question]
    BM25 --> RAG
    RAG --> Ollama[ollama_client.py<br/>本地 Ollama · 熔断 · 仅回环]
    Ollama --> Ans[带 chunk 引用的回答]
    Ans --> Verify[rag.py verify_answer<br/>claims.py 逐句拆分与判定]
    BM25 --> Verify
    Verify --> Verdicts[verdicts: SUPPORTED / UNSUPPORTED<br/>CONTRADICTED / UNVERIFIABLE]
    Verdicts --> Eval[eval_adapter.py<br/>medeval 检索评测 + verdict 统计]
    CLI[cli.py: doctor / ingest / ask / verify / batch / serve / status] --> Store
    CLI --> RAG
    CLI --> Eval
```

模块划分（详见 `SPEC.md` 接口契约）：

- `store.py`：SQLite WAL 持久层，事务写、原子状态变更。
- `ingest.py`：文件 / 目录导入，sha256 去重，字符级 chunk（默认 size=500, overlap=80）。
- `bm25.py`：BM25 检索（k1=1.5, b=0.75），中英文分词（中文相邻二元组）。
- `ollama_client.py`：仅访问本地 Ollama，不自动 pull；连续 3 次失败熔断 30 秒。
- `claims.py`：按句末标点拆句、判定 JSON 解析与提示词构造。
- `rag.py`：检索增强生成与逐句校验；证据不足时输出「证据不足，无法回答」。
- `eval_adapter.py`：对接 medeval 的检索评测与 GSB 汇总，并统计 verdict 分布与可信度（supported/total）。
- `cli.py`：argparse 子命令入口，`__main__.py` 转发，`pyproject.toml` 注册 `medverify` 脚本。

## 与 medeval 的关系

- medverify 是质检台，medeval 是评测库：medverify 负责本地文档入库、检索、生成与逐句判定，medeval 负责检索质量与对比评测的度量方法。
- `eval_adapter.py` 通过 `try import medeval` 可选接入：`retrieval_eval` 调用 `medeval.retrieval.evaluate_retrieval(items, ks=(1, 3, 5))`，`gsb_eval` 调用 `medeval.gsb.gsb_summary(pairs)`；medeval 未安装时 `retrieval_eval` 抛 `RuntimeError('medeval not installed')`，其余本地质检流程不受影响。
- medverify 不修改 medeval；`doctor` 会检查 medeval 是否可导入并报告 PASS/FAIL。

## 验收指标

以下为验收口径，须以离线测试与 golden batch 报告为准，不以口头宣称代替：

- 功能：`doctor` 全部通过时 exit 0，否则 exit 1；`ingest` 相同 doc_hash 不重复加 chunk；`ask` 无证据或最高分 <= 0 时返回 `insufficient_evidence`；`verify` 仅输出四类 verdict 之一，解析失败降级为 `UNVERIFIABLE`。
- 检索：golden batch 报告给出 Recall@5（以及 medeval 的 Recall@1/@3/@5）；检索结果按 score 降序，`k<=0` 或空索引返回 `[]`。
- 判定质量：报告给出四类 verdict 计数与可信度分 `supported / total`，并保留每条判定的证据 chunk 与理由以便复核。
- 离线与安全：测试用 fake client 注入，不依赖真实 Ollama、不联网下载；Ollama 客户端只访问 `base_url`（默认回环），不自动 pull；`serve` 仅监听 127.0.0.1。
- 工程：Python 3.11，零新增依赖（仅标准库 + pydantic / PyYAML / requests）；pytest 全部离线通过；`batch` 报告与 runs 落库可复现。

## 路线图

- [x] v0.1.0 骨架与接口契约：store / ingest / bm25 / ollama_client / claims / rag / eval_adapter / cli。
- [ ] 扩充 golden 集与离线回归测试，固化 Recall@5 与 verdict 分布基线。
- [ ] 报告模板与 `batch` 汇总的稳定性改进（可信度分趋势、未完成 runs 巡检）。
- [ ] 评估更多本地模型与 `num_ctx` / `num_predict` 配置的质检表现。
- [ ] 视需要扩展证据来源与 chunk 策略（仍保持本地离线、零新增依赖为前提）。

## 许可证

MIT License，作者：王子浩。详见 [LICENSE](LICENSE)。

## 医疗安全声明

> 本项目仅供本地离线研究与质检评估使用，不提供医疗诊断、治疗建议或处方信息，不构成医疗服务。
> 回答与判定均基于用户提供的本地文档证据；证据不足时系统应拒答，判定结果（包括 `SUPPORTED`）不代表临床正确性。
> 请勿将本项目输出用于临床决策；涉及患者健康问题请咨询执业医师或有资质的医疗机构。
> 本项目不联网下载数据、不自动拉取模型，默认仅访问本地回环地址；请勿在未隔离的网络环境中暴露 `serve` 服务。

