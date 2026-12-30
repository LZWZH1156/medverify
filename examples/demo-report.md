# medverify 质检报告（示例）

> **示例报告**：本文件为格式模板，数据为虚构示例，不代表真实运行结果。实际报告由 `medverify batch --golden <jsonl> --report <md>` 生成，并落库到 `runs`。

- 生成时间：2026-12-31 01:22:35 +08:00（示例）
- 模型：`neuro-qwen:latest`（示例，本地 Ollama）
- 数据目录：`./data`（示例）
- Golden 集：`examples/golden.jsonl`（示例，3 条）

## 汇总

| 指标 | 示例值 |
| --- | --- |
| Golden 条目数 | 3 |
| Recall@5 | 0.67（示例） |
| 判定总句数 | 5 |
| SUPPORTED | 3 |
| UNSUPPORTED | 1 |
| CONTRADICTED | 0 |
| UNVERIFIABLE | 1 |
| 可信度分 supported/total | 0.60（示例） |

## 逐条结果（示例）

### 1. 胰岛素如何储存？

- 回答（示例）：胰岛素应冷藏于 2-8°C，未开封时避免冷冻。
- 检索：top-5 命中相关 chunk（示例 chunk_id：`demo-chunk-001`）。

| claim | verdict | evidence_chunk_ids | reason |
| --- | --- | --- | --- |
| 胰岛素应冷藏于 2-8°C | SUPPORTED | ["demo-chunk-001"] | 证据 chunk 明确给出 2-8°C 冷藏条件。 |
| 未开封时避免冷冻 | UNSUPPORTED | [] | 检索证据未提及冷冻禁忌。 |

### 2. 某药物的用法用量（示例）

- 回答（示例）：按说明书常规剂量使用。

| claim | verdict | evidence_chunk_ids | reason |
| --- | --- | --- | --- |
| 按说明书常规剂量使用 | UNVERIFIABLE | [] | 证据不足，无法核实具体剂量。 |

### 3. 证据不足的问题（示例）

- 回答（示例）：证据不足，无法回答。
- 说明：检索无结果或最高分 <= 0，系统拒答；`insufficient_evidence` 为 true。

## 备注

- 本示例仅展示报告结构：汇总指标、逐条 claim 判定、证据引用与理由。
- 实际使用时请以 `medverify batch` 生成的报告为准，并复核每条判定的证据 chunk。
- 医疗安全：报告内容不构成医疗建议，请勿用于临床决策（详见 README 医疗安全声明）。

