"""答案拆句与幻觉判定解析。

提供 :func:`split_claims` 把回答按句末标点切成单句主张，
:func:`parse_verdict` 容忍噪声地从模型输出中提取判定 JSON，
以及 :func:`build_verify_prompt` 构造判定提示词。
"""

from __future__ import annotations

import json
import re
from typing import Any

VERDICTS: frozenset[str] = frozenset(
    {"SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "UNVERIFIABLE"}
)

# 句末标点：中英文句号、问号、感叹号、分号，以及换行。
_SENTENCE_SPLIT_RE = re.compile(r"[。！？.!?；;\r\n]+")

# 匹配 ```json ... ``` 或 ``` ... ``` 代码围栏。
_FENCED_BLOCK_RE = re.compile(r"```(?:json)?\s*\n?(.*?)```", re.DOTALL | re.IGNORECASE)


def _failed_parse() -> dict[str, Any]:
    """解析失败时的降级结果。"""
    return {"verdict": "UNVERIFIABLE", "evidence_chunk_ids": [], "reason": "parse failed"}


def split_claims(answer: str) -> list[str]:
    """按句末标点（。！？.!?；; 与换行）切分回答，过滤长度 < 2 的片段。"""
    if not answer:
        return []
    claims: list[str] = []
    for part in _SENTENCE_SPLIT_RE.split(answer):
        claim = part.strip()
        if len(claim) >= 2:
            claims.append(claim)
    return claims


def _extract_first_json_object(text: str) -> dict[str, Any] | None:
    """在文本中找出第一个可解析的 JSON 对象，找不到返回 None。"""
    # 先尝试代码围栏内内容，再尝试裸文本中的第一个 {...} 区间。
    candidates: list[str] = []
    for match in _FENCED_BLOCK_RE.finditer(text):
        candidates.append(match.group(1).strip())
    candidates.append(text)
    for candidate in candidates:
        start = candidate.find("{")
        if start < 0:
            continue
        # 括号配平扫描，取第一个完整对象（允许对象内含嵌套与字符串）。
        depth = 0
        in_string = False
        escaped = False
        for idx in range(start, len(candidate)):
            ch = candidate[idx]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
            else:
                if ch == '"':
                    in_string = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            parsed = json.loads(candidate[start : idx + 1])
                        except json.JSONDecodeError:
                            break
                        return parsed if isinstance(parsed, dict) else None
        # 围栏内容解析失败时继续尝试下一候选（裸文本）。
    return None


def parse_verdict(raw: str) -> dict[str, Any]:
    """从模型输出中提取第一个 JSON 对象并校验 verdict。"""
    if not isinstance(raw, str) or not raw.strip():
        return _failed_parse()
    parsed = _extract_first_json_object(raw)
    if parsed is None:
        return _failed_parse()
    verdict = parsed.get("verdict")
    if not isinstance(verdict, str) or verdict not in VERDICTS:
        return _failed_parse()
    evidence = parsed.get("evidence_chunk_ids", [])
    if not isinstance(evidence, list) or not all(isinstance(item, str) for item in evidence):
        evidence = []
    reason = parsed.get("reason", "")
    if not isinstance(reason, str):
        reason = str(reason)
    return {"verdict": verdict, "evidence_chunk_ids": list(evidence), "reason": reason}


def build_verify_prompt(claim: str, evidence_chunks: list[dict[str, Any]]) -> str:
    """构造逐条判定提示：要求只输出 JSON，证据以 [chunk_id] 标注。"""
    lines = [
        "你是医学事实核查员。请仅依据下列证据，判定待核查主张是否被证据支持。",
        "只输出一个 JSON 对象，不要输出任何其他文字。JSON 结构：",
        '{"verdict": "SUPPORTED|UNSUPPORTED|CONTRADICTED|UNVERIFIABLE", "evidence_chunk_ids": ["chunk_id"], "reason": "简要理由"}',
        "verdict 取值：SUPPORTED=证据支持；UNSUPPORTED=证据未提及；CONTRADICTED=证据矛盾；UNVERIFIABLE=证据不足以判定。",
        "evidence_chunk_ids 只能填写证据中出现的 chunk_id。",
        "",
    ]
    lines.append(f"待核查主张：{claim}")
    lines.append("")
    lines.append("证据：")
    if evidence_chunks:
        for chunk in evidence_chunks:
            chunk_id = chunk.get("chunk_id", "")
            text = chunk.get("text", "")
            lines.append(f"[{chunk_id}] {text}")
    else:
        lines.append("（无检索证据）")
    return "\n".join(lines)
