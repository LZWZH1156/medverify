# medverify 数据格式

本文档描述 medverify 使用的数据文件格式。所有示例数据均为合成的通用科普文本，仅用于研究与教育演示。

## 语料文件（examples/corpus/）

- 扩展名：`.txt`（`ingest_directory` 默认还接受 `.md`）。
- 编码：UTF-8；读取时使用 `errors="replace"` 容忍个别非法字节。
- 每个文件代表一篇文档（document），`ingest_file` 按文件 SHA-256 去重。
- 内容要求：通用科普级表述，不包含具体剂量数值、处方建议或个体化诊疗信息。
- 当前示例文件：`hypertension.txt`（高血压生活方式）、`cold.txt`（感冒退热原则）、`diabetes.txt`（糖尿病监测）、`vaccine.txt`（疫苗接种间隔）。

## Chunk（文本片段）

`chunk_text(text, size=500, overlap=80)` 按字符切分，保留重叠；空文本返回 `[]`。

`ingest_file` 为每个 chunk 生成 `chunk_id = sha256(chunk 文本)`（十六进制小写），并以 `seq` 记录在文档内的顺序。`store.add_chunks` 接收的每项包含 `chunk_id`、`text`、`seq`；`store.get_chunks()` 返回的每项包含 `chunk_id`、`doc_id`、`text`、`source`、`version`、`seq`。

> 注意：由于 chunk_id 由 chunk 文本的 SHA-256 决定，同一文本在不同语料中也会得到相同的 chunk_id；因此 `examples/golden.jsonl` 中的 `relevant_chunk_ids` 必须与实际入库 chunk 的文本一致（当前四个语料文件均小于 500 字符，故每个文件只产生 1 个 chunk，其 chunk_id 等于整文件文本的 SHA-256）。

## Golden 评测集（examples/golden.jsonl）

JSONL 格式，每行一个 JSON 对象，字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `question` | string | 待回答的问题 |
| `gold_answer` | string | 参考答案（通用科普级） |
| `relevant_chunk_ids` | array of string | 回答该问题所需的 chunk_id 列表 |

示例：

```json
{
  "question": "高血压患者在生活方式上应注意哪些方面？",
  "gold_answer": "高血压患者应注意清淡饮食、减少高盐高油高糖摄入……",
  "relevant_chunk_ids": ["a08986d67aa4382b3009f5c5dd53be7a273e0bf5d246c439fa5a64c48664a03f"]
}
```

`cli.py batch` 按此格式读取 golden，每条先 `ask` 再 `verify`，汇总检索 Recall@5 与 `verdict_stats`，写 Markdown 报告并落库 runs。

## 逐句判定结果（verdicts）

每条判定为 JSON 对象，字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `claim` | string | 被判定的单句主张（`split_claims` 切分结果） |
| `verdict` | string | `SUPPORTED` / `UNSUPPORTED` / `CONTRADICTED` / `UNVERIFIABLE` 之一 |
| `evidence_chunk_ids` | array of string | 支撑判定的证据 chunk_id 列表 |
| `reason` | string | 判定理由 |

`eval_adapter.verdict_stats(verdicts)` 统计四类计数与可信度分 `trust_score = supported / total`（空输入为 `0.0`）；未知标签计入 `total` 并以 `UNKNOWN` 键报告。

## 检索评测输入（medeval 适配）

`eval_adapter.retrieval_eval(items)` 的 `items` 每项为 Mapping，格式与 `medeval.retrieval.evaluate_retrieval` 一致：

- `query`：问题文本；
- `retrieved`：检索到的 chunk_id 列表（按相关性排序）；
- `relevant`：相关 chunk_id 列表（或 `relevance`：`{chunk_id: 相关性评分}`）。

固定评估 `ks=(1, 3, 5)`，返回 `{"ks", "n_queries", "mean", "per_query"}`。

## GSB 对比判定输入

`eval_adapter.gsb_eval(pairs)` 接受判定标签字符串（`"A"` / `"B"` / `"tie"`，不区分大小写，medeval 还接受 good/bad、win/lose 等别名），或含 `verdict` / `winner` 字段的 Mapping；汇总委托给 `medeval.gsb.gsb_summary`。

## 持久化（SQLite）

默认数据目录为环境变量 `MEDVERIFY_DATA`，缺省 `./data`。`Store` 使用 SQLite WAL 模式，表结构见 SPEC.md（`documents`、`chunks`、`runs`、`cache`、`verdicts`）。
