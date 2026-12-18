# -*- coding: utf-8 -*-
"""结果集快照与 Execution Accuracy 比对语义。

比对规则（对应 eval-harness 规范）：
- 行顺序无关；gold SQL 含 `ORDER BY` 时行序敏感
- 列顺序无关（按行内单元格的规范化键排序后比对），但列数必须一致
- 浮点按约定精度比较
- `NULL` 与空字符串视为不同

`生成sql.py` 会给每个路径节点追加 `__source_*_id` 溯源列，那是系统内部产物、
人工 gold SQL 不会有；比对前统一剥离，避免把溯源能力误判成列集合不一致。
"""
from __future__ import annotations

import re
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

DEFAULT_PRECISION = 6
EVIDENCE_COLUMN_PREFIX = "__source_"

_ORDER_BY = re.compile(r"\border\s+by\b", re.I)
_LINE_COMMENT = re.compile(r"(--|#)[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_STRING_LITERAL = re.compile(r"'(?:''|\\.|[^'])*'|\"(?:\"\"|\\.|[^\"])*\"", re.S)


def normalize_cell(value: Any, precision: int = DEFAULT_PRECISION) -> Any:
    """把驱动返回的单元格转成 JSON 可序列化且可比对的值。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        return round(float(value), precision)
    if isinstance(value, float):
        return round(value, precision)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    return str(value)


def _sort_key(value: Any) -> tuple[str, str]:
    """带类型标签的排序键：None 与 "" 不会互相塌缩。"""
    if value is None:
        return ("0null", "")
    if isinstance(value, bool):
        return ("1bool", str(int(value)))
    if isinstance(value, (int, float)):
        return ("2num", f"{float(value):+.12e}")
    return ("3str", str(value))


def snapshot(columns: list[str], rows: list[list[Any]], precision: int = DEFAULT_PRECISION) -> dict[str, Any]:
    normalized = [[normalize_cell(cell, precision) for cell in row] for row in rows]
    return {"columns": list(columns), "rows": normalized, "row_count": len(normalized)}


def strip_evidence_columns(result: dict[str, Any]) -> dict[str, Any]:
    columns = result.get("columns") or []
    keep = [i for i, name in enumerate(columns) if not str(name).startswith(EVIDENCE_COLUMN_PREFIX)]
    if len(keep) == len(columns):
        return result
    return {
        "columns": [columns[i] for i in keep],
        "rows": [[row[i] for i in keep] for row in (result.get("rows") or [])],
        "row_count": result.get("row_count", len(result.get("rows") or [])),
    }


def is_order_sensitive(sql: str) -> bool:
    text = _BLOCK_COMMENT.sub(" ", str(sql or ""))
    text = _LINE_COMMENT.sub(" ", text)
    text = _STRING_LITERAL.sub("''", text)
    return bool(_ORDER_BY.search(text))


def _canonical_rows(result: dict[str, Any], ordered: bool) -> list[tuple]:
    rows = [tuple(sorted((_sort_key(cell) for cell in row))) for row in (result.get("rows") or [])]
    return rows if ordered else sorted(rows)


def compare(
    gold: dict[str, Any],
    prediction: dict[str, Any],
    ordered: bool = False,
    precision: int = DEFAULT_PRECISION,
) -> dict[str, Any]:
    """比对两个结果集快照，返回 {match, reason, detail}。"""
    if prediction is None:
        return {"match": False, "reason": "no_prediction", "detail": ""}

    gold_clean = strip_evidence_columns(gold)
    pred_clean = strip_evidence_columns(prediction)

    gold_cols = len(gold_clean.get("columns") or [])
    pred_cols = len(pred_clean.get("columns") or [])
    if gold_cols != pred_cols:
        return {
            "match": False,
            "reason": "column_count_mismatch",
            "detail": f"gold={gold_cols} pred={pred_cols}",
        }

    gold_rows = _canonical_rows(gold_clean, ordered)
    pred_rows = _canonical_rows(pred_clean, ordered)

    if len(gold_rows) != len(pred_rows):
        return {
            "match": False,
            "reason": "row_count_mismatch",
            "detail": f"gold={len(gold_rows)} pred={len(pred_rows)}",
        }
    if gold_rows != pred_rows:
        return {
            "match": False,
            "reason": "row_order_mismatch" if ordered and sorted(gold_rows) == sorted(pred_rows) else "cell_mismatch",
            "detail": "",
        }
    return {"match": True, "reason": "", "detail": ""}
