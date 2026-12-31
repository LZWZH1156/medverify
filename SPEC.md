# medverify 接口契约（所有 worker 必须严格遵守）

项目：medverify，路径 D:\DSH\medverify\，Python 3.11，零新增依赖（仅标准库 + 已装 pydantic/PyYAML/requests）。
定位：本地离线医学 AI 回答逐句质检台（RAG 生成 + 幻觉判定 + medeval 评测）。

## store.py
class Store(db_path):
  init_schema()
  add_document(source, version, doc_hash) -> int doc_id
  add_chunks(doc_id, chunks: list[dict])  # 每项含 chunk_id(str), text(str), seq(int)
  get_chunks() -> list[dict]  # 每项含 chunk_id, doc_id, text, source, version, seq
  record_run(kind, payload: dict) -> int run_id
  update_run_status(run_id, status, result: dict|None=None)
  get_runs(status: str|None=None) -> list[dict]  # 含 id, kind, status, payload, result, created_at
  cache_get(key) -> str|None
  cache_put(key, value: str)
  insert_verdicts(run_id, verdicts: list[dict])
  close()
SQLite WAL 模式。表：documents(id, source, version, doc_hash, ingested_at); chunks(id, chunk_id UNIQUE, doc_id, seq, text); runs(id, kind, status, payload_json, result_json, created_at, updated_at); cache(key PRIMARY KEY, value, updated_at); verdicts(id, run_id, claim, verdict, evidence_chunk_ids_json, reason, created_at)。写操作用事务，状态变更原子。

## ingest.py
chunk_text(text, size=500, overlap=80) -> list[str]：按字符切，保留重叠；空文本返回 []。
file_sha256(path) -> str
ingest_file(store, path, source, version) -> int doc_id：读文件(utf-8, errors=replace)，sha256 去重（已有相同 doc_hash 则返回已有 id 且不重复加 chunk），切 chunk 后用 sha256(chunk 文本) 生成 chunk_id，跳过已存在 chunk_id，调用 store.add_chunks。
ingest_directory(store, dir, source, version, suffixes=('.txt','.md')) -> list[int]

## bm25.py
tokenize(text) -> list[str]：小写化；英文/数字按单词切；中文按相邻二元组（bigram）切，单字中文也保留；标点丢弃。
class BM25Index(chunks: list[dict])：建倒排索引；search(query, k=5) -> list[dict]，每项含 chunk_id, doc_id, text, score(float)，按 score 降序；空索引返回 []；k<=0 返回 []。参数 k1=1.5, b=0.75。
module 函数 build_index(chunks) -> BM25Index。

## ollama_client.py
class OllamaClient(base_url='http://127.0.0.1:11434', model='neuro-qwen:latest', timeout=60, num_ctx=None, num_predict=None)：
 health() -> bool（GET /api/tags，200 且模型名在列表中）
  generate(prompt, num_predict=None, temperature=0.0, num_ctx=None) -> str：POST /api/generate，返回 response 字段；失败抛 OllamaError。num_predict/num_ctx 未传时用实例级默认值，仍未设则回退 512/4096。
  chat(messages, ...) -> str：POST /api/chat，返回 message.content（同 generate 的实例默认回退规则）。
  熔断：连续 3 次失败后 30 秒内直接抛 OllamaError('circuit open')。
class OllamaError(Exception)。只允许访问 base_url（默认回环），不做自动 pull。

## claims.py
split_claims(answer: str) -> list[str]：按句末标点（。！？.!?；; 和换行）切分，过滤长度<2 的片段。
VERDICTS = {'SUPPORTED','UNSUPPORTED','CONTRADICTED','UNVERIFIABLE'}
parse_verdict(raw: str) -> dict：提取第一个 JSON 对象（容忍 ```json 包裹和前后噪声），校验 verdict 在 VERDICTS 中，返回 {'verdict', 'evidence_chunk_ids', 'reason'}；解析失败返回 {'verdict':'UNVERIFIABLE','evidence_chunk_ids':[],'reason':'parse failed'}。
build_verify_prompt(claim, evidence_chunks) -> str：构造判定提示，要求只输出 JSON {verdict, evidence_chunk_ids, reason}，证据用 [chunk_id] 标注。

## rag.py
RAG_PROMPT 模板：要求仅依据证据回答，每句带 [chunk_id] 引用，证据不足输出「证据不足，无法回答」。
answer_question(client, index, question, k=5, num_ctx=4096, num_predict=512, temperature=0.0) -> dict：检索 top-k，无结果或最高分<=0 时返回 {'answer':'证据不足，无法回答。','citations':[],'insufficient_evidence':True}；否则组装 prompt 调用 client.generate，预算参数透传，返回 {'answer':..., 'citations':[chunk_id...], 'insufficient_evidence': False}。
verify_answer(client, index, answer, k=5, num_ctx=4096, num_predict=256, temperature=0.0) -> list[dict]：split_claims 后逐条检索证据、build_verify_prompt、client.generate 透传预算参数（不再硬编码 256/0.0），parse_verdict，返回每条含 claim, verdict, evidence_chunk_ids, reason。

## eval_adapter.py
try import medeval；retrieval_eval(items) 调用 medeval.retrieval.evaluate_retrieval(items, ks=(1,3,5))，medeval 不可用时抛 RuntimeError('medeval not installed')；gsb_eval(pairs) 调用 medeval.gsb.gsb_summary(pairs)。verdict_stats(verdicts) -> dict：统计四类计数与可信度分 supported/total。

## cli.py（argparse 子命令）
doctor：检查 Ollama health、模型、磁盘剩余、medeval 可导入、SQLite 可写，打印 PASS/FAIL 行，全部通过 exit 0 否则 1。
ingest <path> --source --version（默认 source=路径父目录名，version='v1'）。
ask <question>：建 Store+index，调用 rag.answer_question 打印回答与引用。
verify --input <jsonl>：每行 {question, answer}，逐条 verify_answer，写出 verdicts 到 stdout JSONL。
batch --golden <jsonl> --report <md>：golden 每行 {question, gold_answer, relevant_chunk_ids}：对每条先 ask 再 verify，汇总检索 Recall@5 与 verdict_stats，写 Markdown 报告并落库 runs。
serve --port 8765：http.server ThreadingHTTPServer 仅 127.0.0.1，GET /health 返回 {ok:true}，POST /ask {question}，POST /verify {answer}。
status：列出未完成 runs。默认数据目录：环境变量 MEDVERIFY_DATA 或 ./data。config 用 config.yaml（PyYAML 可选，缺失用默认值）。

## 包入口与 pyproject
__init__.py：__version__ = '0.1.0'，导出 Store, BM25Index, OllamaClient, answer_question, verify_answer。
__main__.py：from .cli import main; main()。
pyproject.toml：name medverify, version 0.1.0, requires-python >=3.11, dependencies pydantic, PyYAML, requests；[project.scripts] medverify = 'medeval.cli:main' 改为 medverify.cli:main；setuptools src 布局。
config.yaml：model, base_url, port, daily_call_cap 等顶层默认值；generation / verification 嵌套段分任务预算（generation num_ctx=4096/num_predict=512，verification num_ctx=4096/num_predict=256，temperature 均 0.0），缺段或缺键回退内置默认值。CLI ask/verify/batch/serve 构造 OllamaClient 时以 base_url 配置化并按段传入 num_ctx/num_predict，doctor 打印生效预算行。

通用要求：所有模块写 docstring 与类型标注；不联网下载；不修改 medeval；每个 worker 在自己写作用域内写 tests/test_<模块>.py（pytest，可离线运行，不依赖真实 Ollama，用 fake client 注入）。
