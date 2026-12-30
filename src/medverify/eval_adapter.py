"""medeval 适配层。

本模块把 medverify 的检索结果与逐句判定结果适配到 medeval
（外部评测库）的评测接口：

- retrieval_eval：调用 medeval.retrieval.evaluate_retrieval，
  固定评估 ks=(1, 3, 5)；
- gsb_eval：调用 medeval.gsb.gsb_summary 汇总 A / B / tie 判定；
- verdict_stats：统计四类幻觉判定（SUPPORTED / UNSUPPORTED /
  CONTRADICTED / UNVERIFIABLE）的计数与可信度分（supported / total）。

medeval 未安装时，retrieval_eval 与 gsb_eval 抛出
RuntimeError('medeval not installed')；verdict_stats 不依赖
medeval，始终可用。本模块仅做薄适配，不修改 medeval。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

try:
    import medeval  # type: ignore[import-not-found]

    _MEDEVAL_AVAILABLE = True
except Exception:  # ImportError 或包损坏时视为不可用
    medeval = None  # type: ignore[assignment]
    _MEDEVAL_AVAILABLE = False

__all__ = ["VERDICTS", "retrieval_eval", "gsb_eval", "verdict_stats"]

# 幻觉判定四类标签（与 claims.py 的 VERDICTS 保持一致）。
VERDICTS: tuple[str, ...] = ("SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "UNVERIFIABLE")


def _require_medeval() -> None:
    """medeval 不可用时统一抛出 RuntimeError('medeval not installed')。"""
    if not _MEDEVAL_AVAILABLE or medeval is None:
        raise RuntimeError("medeval not installed")


def retrieval_eval(items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """用 medeval 评估检索质量，固定 ks=(1, 3, 5)。

    参数:
        items: 每项为一个查询记录（Mapping），需包含 query、
            retrieved（检索到的 chunk_id 列表）以及 relevant
            （相关 chunk_id 列表）或 relevance（相关性评分映射），
            格式与 medeval.retrieval.evaluate_retrieval 一致。

    返回:
        medeval 的评测结果字典，含 ks、n_queries、mean
        （各指标均值）与 per_query（逐条明细）。

    异常:
        RuntimeError: medeval 未安装时抛出。
    """
    _require_medeval()
    try:
        from medeval import retrieval as _retrieval
    except ImportError as exc:  # pragma: no cover - 仅在 medeval 残缺时触发
        raise RuntimeError("medeval not installed") from exc
    return _retrieval.evaluate_retrieval(items, ks=(1, 3, 5))


def _extract_gsb_verdict(item: Any) -> str:
    """从一条 GSB 判定记录中提取判定标签（A / B / tie 之一）。

    兼容输入形态：字符串直接使用；Mapping 取 verdict / winner /
    result / label / choice 字段；单元素元组/列表取其元素；
    其余情况转为字符串后交由 medeval 校验。
    """
    if isinstance(item, str):
        return item
    if isinstance(item, Mapping):
        for key in ("verdict", "winner", "result", "label", "choice"):
            if key in item and item[key] is not None:
                return str(item[key])
    if isinstance(item, (tuple, list)) and len(item) == 1:
        return str(item[0])
    return str(item)


def gsb_eval(pairs: Iterable[Any]) -> dict[str, Any]:
    """用 medeval 汇总 A/B/tie 对比判定结果。

    参数:
        pairs: 判定记录的 Iterable。每条可为判定标签字符串（如 'A'、
            'B'、'tie'），或含 verdict / winner 字段的
            Mapping；提取出的标签交给 medeval.gsb.gsb_summary。

    返回:
        medeval 的 GSB 汇总字典，含 n、A、B、tie、
        各胜率、Wilson 置信区间与符号检验 p 值。

    异常:
        RuntimeError: medeval 未安装时抛出。
    """
    _require_medeval()
    try:
        from medeval import gsb as _gsb
    except ImportError as exc:  # pragma: no cover - 仅在 medeval 残缺时触发
        raise RuntimeError("medeval not installed") from exc
    verdicts = [_extract_gsb_verdict(item) for item in pairs]
    return _gsb.gsb_summary(verdicts)


def _extract_verdict(item: Any) -> str:
    """从一条判定记录中提取大写的 verdict 标签。"""
    if isinstance(item, str):
        return item.strip().upper()
    if isinstance(item, Mapping):
        value = item.get("verdict")
        return str(value).strip().upper() if value is not None else ""
    return ""


def verdict_stats(verdicts: Iterable[Any]) -> dict[str, Any]:
    """统计四类幻觉判定的计数与可信度分。

    参数:
        verdicts: 判定记录的 Iterable。每条可为 verdict 标签字符串，
            或含 verdict 字段的 Mapping（如 verify_answer 的
            返回项）。未知标签不计入四类，但计入 total 并在结果中
            以 UNKNOWN 键单独报告。

    返回:
        字典，包含四类计数（SUPPORTED / UNSUPPORTED /
        CONTRADICTED / UNVERIFIABLE）、同名 counts 子字典、
        total（输入条数）、supported（SUPPORTED 计数）以及
        trust_score（supported / total，空输入时为 0.0）。
        本函数不依赖 medeval。
    """
    counts: dict[str, int] = {name: 0 for name in VERDICTS}
    unknown = 0
    total = 0
    for item in verdicts:
        total += 1
        name = _extract_verdict(item)
        if name in counts:
            counts[name] += 1
        else:
            unknown += 1
    supported = counts["SUPPORTED"]
    result: dict[str, Any] = {
        **counts,
        "counts": dict(counts),
        "total": total,
        "supported": supported,
        "trust_score": supported / total if total else 0.0,
    }
    if unknown:
        result["UNKNOWN"] = unknown
    return result
