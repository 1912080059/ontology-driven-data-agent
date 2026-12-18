# -*- coding: utf-8 -*-
"""评测用例的数据格式与校验。

`benchmark/cases.jsonl` 每行一条用例。校验失败时列出**全部**问题并抛异常，
运行器据此以非零退出码失败——非法记录不得被静默跳过。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CASES_PATH = Path(__file__).resolve().with_name("cases.jsonl")

KINDS = ("simple", "multi_hop", "role_ambiguous", "aggregation", "reject")
TARGET_COUNTS = {
    "simple": 40,
    "multi_hop": 35,
    "role_ambiguous": 35,
    "aggregation": 25,
    "reject": 15,
}

# 数据集生命周期：三类集合必须分别报告，不能用一个总平均数掩盖回归。
# - capability：包含当前失败和困难任务，允许低通过率，用于驱动能力提升
# - regression：已稳定解决的 P0/P1 任务，目标接近 100%，用于发布门禁
# - production_challenge：从脱敏线上 trace 回流，必须记录来源与首次发现版本
SETS = ("capability", "regression", "production_challenge")
SET_LABELS = {
    "capability": "capability（能力集）",
    "regression": "regression（回归集）",
    "production_challenge": "production_challenge（线上回流集）",
}
# production_challenge 侧重回流的可追溯性：来源与首次发现版本不可省略
SET_PROVENANCE_FIELDS = ("source", "first_seen_version")

# `set` 在用例集内可选：缺省视为 capability（未显式标注 = 尚未毕业为回归集）。
# 显式标注优先，便于把已稳定的用例"毕业"到 regression 集。
REQUIRED_FIELDS = ("id", "kind", "question", "entities_gold", "sql_gold", "note")
OPTIONAL_FIELDS = ("path_gold", "role_pair", "tags", "set", *SET_PROVENANCE_FIELDS)


class CaseValidationError(ValueError):
    """用例集校验失败，message 内含全部问题清单。"""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("用例集校验失败：\n" + "\n".join(f"  - {p}" for p in problems))


@dataclass(frozen=True)
class Case:
    id: str
    kind: str
    question: str
    entities_gold: list[str]
    sql_gold: str
    note: str
    path_gold: dict[str, Any] | None = None
    role_pair: str = ""
    tags: list[str] = field(default_factory=list)
    # JSON 键名为 `set`；Python 属性名为 set_name，避免遮蔽内置 set。
    set_name: str = "capability"
    source: str = ""
    first_seen_version: str = ""

    @property
    def is_reject(self) -> bool:
        return self.kind == "reject"

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "id": self.id,
            "kind": self.kind,
            "question": self.question,
            "entities_gold": list(self.entities_gold),
            "sql_gold": self.sql_gold,
            "note": self.note,
            "set": self.set_name,
        }
        if self.path_gold:
            payload["path_gold"] = self.path_gold
        if self.role_pair:
            payload["role_pair"] = self.role_pair
        if self.tags:
            payload["tags"] = list(self.tags)
        if self.source:
            payload["source"] = self.source
        if self.first_seen_version:
            payload["first_seen_version"] = self.first_seen_version
        return payload


def _validate_record(record: dict[str, Any], line_no: int, problems: list[str]) -> Case | None:
    where = f"第 {line_no} 行"
    missing = [f for f in REQUIRED_FIELDS if f not in record]
    if missing:
        problems.append(f"{where}：缺少必填字段 {missing}")
        return None

    unknown = sorted(set(record) - set(REQUIRED_FIELDS) - set(OPTIONAL_FIELDS))
    if unknown:
        problems.append(f"{where}：存在未知字段 {unknown}")

    case_id = str(record["id"]).strip()
    kind = str(record["kind"]).strip()
    question = str(record["question"]).strip()
    note = str(record["note"]).strip()
    entities = record["entities_gold"]
    sql_gold = record["sql_gold"]

    if not case_id:
        problems.append(f"{where}：id 为空")
    if kind not in KINDS:
        problems.append(f"{where}（{case_id}）：kind={kind!r} 不在枚举 {list(KINDS)} 内")
    elif case_id and not case_id.startswith(f"{kind}_"):
        problems.append(f"{where}（{case_id}）：id 必须以档位前缀 {kind}_ 开头")
    if not question:
        problems.append(f"{where}（{case_id}）：question 为空")
    if not note:
        problems.append(f"{where}（{case_id}）：note 为空，标注理由不可省略")

    if not isinstance(entities, list) or any(not isinstance(e, str) for e in entities):
        problems.append(f"{where}（{case_id}）：entities_gold 必须是字符串列表")
        entities = []
    if not isinstance(sql_gold, str):
        problems.append(f"{where}（{case_id}）：sql_gold 必须是字符串")
        sql_gold = ""

    if kind == "reject":
        if entities:
            problems.append(f"{where}（{case_id}）：reject 档的 entities_gold 必须置空")
        if sql_gold.strip():
            problems.append(f"{where}（{case_id}）：reject 档的 sql_gold 必须置空")
    else:
        if not entities:
            problems.append(f"{where}（{case_id}）：非 reject 档的 entities_gold 不能为空")
        if not sql_gold.strip():
            problems.append(f"{where}（{case_id}）：非 reject 档的 sql_gold 不能为空")

    path_gold = record.get("path_gold")
    if path_gold is not None and not isinstance(path_gold, dict):
        problems.append(f"{where}（{case_id}）：path_gold 必须是对象")
        path_gold = None

    tags = record.get("tags") or []
    if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
        problems.append(f"{where}（{case_id}）：tags 必须是字符串列表")
        tags = []

    # 未显式标注的用例视为 capability：尚未毕业为回归集
    set_name = str(record.get("set") or "").strip() or "capability"
    if set_name not in SETS:
        problems.append(f"{where}（{case_id}）：set={set_name!r} 不在枚举 {list(SETS)} 内")

    source = str(record.get("source") or "").strip()
    first_seen_version = str(record.get("first_seen_version") or "").strip()
    if set_name == "production_challenge":
        # 回流样本必须可追溯：缺失来源或版本时，报告无法说明"这条为什么在这里"
        if not source:
            problems.append(f"{where}（{case_id}）：production_challenge 集必须记录 source")
        if not first_seen_version:
            problems.append(f"{where}（{case_id}）：production_challenge 集必须记录 first_seen_version")

    return Case(
        id=case_id,
        kind=kind,
        question=question,
        entities_gold=list(entities),
        sql_gold=sql_gold,
        note=note,
        path_gold=path_gold,
        role_pair=str(record.get("role_pair") or ""),
        tags=list(tags),
        set_name=set_name,
        source=source,
        first_seen_version=first_seen_version,
    )


def load_cases(path: Path = CASES_PATH) -> list[Case]:
    if not path.is_file():
        raise CaseValidationError([f"用例集不存在：{path}"])

    problems: list[str] = []
    cases: list[Case] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        text = raw.strip()
        if not text or text.startswith("//"):
            continue
        try:
            record = json.loads(text)
        except json.JSONDecodeError as exc:
            problems.append(f"第 {line_no} 行：JSON 解析失败（{exc.msg}）")
            continue
        if not isinstance(record, dict):
            problems.append(f"第 {line_no} 行：记录必须是 JSON 对象")
            continue
        case = _validate_record(record, line_no, problems)
        if case is not None:
            cases.append(case)

    seen: dict[str, int] = {}
    duplicates: dict[str, int] = {}
    for case in cases:
        seen[case.id] = seen.get(case.id, 0) + 1
    for case_id, count in seen.items():
        if count > 1:
            duplicates[case_id] = count
    if duplicates:
        detail = "、".join(f"{cid}×{cnt}" for cid, cnt in sorted(duplicates.items()))
        problems.append(f"id 冲突：{detail}")

    if problems:
        raise CaseValidationError(problems)
    return cases


def count_by_kind(cases: list[Case]) -> dict[str, int]:
    counts = {kind: 0 for kind in KINDS}
    for case in cases:
        counts[case.kind] = counts.get(case.kind, 0) + 1
    return counts


def count_by_set(cases: list[Case]) -> dict[str, int]:
    """按数据集生命周期集合计数；三类集合分别报告，不合并成总平均。"""
    counts = {name: 0 for name in SETS}
    for case in cases:
        counts[case.set_name] = counts.get(case.set_name, 0) + 1
    return counts


def underfilled_kinds(cases: list[Case]) -> dict[str, dict[str, int]]:
    """返回未达目标条数的档位，供报告标注"样本不足"。"""
    counts = count_by_kind(cases)
    return {
        kind: {"actual": counts.get(kind, 0), "target": target}
        for kind, target in TARGET_COUNTS.items()
        if counts.get(kind, 0) < target
    }
