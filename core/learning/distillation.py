"""Distill reusable strategy candidates from multiple labeled trajectories.

This module deliberately stores no executable SQL or concrete answer.  It turns a
cluster of related, labeled episodes into a scoped instruction which must still
pass a disjoint paired holdout before promotion.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from core.learning.experience import ExperienceStore, sanitize_reflection


@dataclass(frozen=True)
class Episode:
    case_id: str
    question: str
    task_kind: str
    entities: tuple[str, ...]
    baseline_sql: str
    corrected_sql: str
    tool_seq: tuple[str, ...] = ()


_DISTILL_PROMPT = """你是 Agent 经验蒸馏器。请比较同一类任务的失败轨迹与已验证正确轨迹，
抽象出一条能迁移到新实体、新问法的执行策略。不得复述具体答案、单个业务 ID、完整 SQL，
不得声称某个结果值。输出严格 JSON：
{{"lesson":"不超过120字的策略", "all_term_groups":[["同义触发词1","同义触发词2"]]}}
all_term_groups 中每组至少命中一个词才适用；只保留能避免该类错误的角色或运算触发词。

轨迹：
{episodes}
"""

_SQL_WORDS = re.compile(r"\b(?:select|from|join|where|group\s+by|order\s+by|limit)\b", re.I)
_CONCRETE_ID = re.compile(r"(?:\b[a-z]{1,8}\d{2,}\b|\d{4}-\d{2}-\d{2})", re.I)


def parse_candidate(text: str, source_questions: list[str]) -> tuple[str, dict[str, Any]]:
    cleaned = re.sub(r"^```(?:json)?|```$", "", str(text or "").strip(), flags=re.M).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("蒸馏结果不是 JSON 对象")
    payload = json.loads(cleaned[start:end + 1])
    lesson = sanitize_reflection(str(payload.get("lesson") or "").strip())
    if not lesson or len(lesson) > 180:
        raise ValueError("蒸馏策略为空或过长")
    if _SQL_WORDS.search(lesson) or _CONCRETE_ID.search(lesson):
        raise ValueError("蒸馏策略含完整 SQL 片段或具体业务 ID")
    if any(question and question in lesson for question in source_questions):
        raise ValueError("蒸馏策略复述了训练问题")
    raw_groups = payload.get("all_term_groups") or []
    groups: list[list[str]] = []
    for raw in raw_groups[:4]:
        values = raw if isinstance(raw, list) else [raw]
        terms = [str(value).strip() for value in values[:6] if 1 < len(str(value).strip()) <= 16]
        if terms:
            groups.append(terms)
    return lesson, {"all_term_groups": groups}


def distill(llm_client: Any, model: str, episodes: list[Episode], store: ExperienceStore) -> dict:
    minimum = int(store.config.get("distill_min_cluster_size", 3))
    if len(episodes) < minimum:
        raise ValueError(f"同类独立证据至少需要 {minimum} 条")
    kinds = {episode.task_kind for episode in episodes}
    if len(kinds) != 1:
        raise ValueError("一次只能蒸馏同一任务类型")
    evidence = []
    for episode in episodes:
        evidence.append({
            "case_id": episode.case_id,
            "question": episode.question,
            "failed_tool_sequence": list(episode.tool_seq),
            "failed_sql": episode.baseline_sql[:800],
            "verified_sql": episode.corrected_sql[:800],
        })
    prompt = _DISTILL_PROMPT.format(episodes=json.dumps(evidence, ensure_ascii=False, indent=2))
    response = llm_client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
    )
    lesson, applicability = parse_candidate(
        response.choices[0].message.content or "", [episode.question for episode in episodes]
    )
    entities = sorted({entity for episode in episodes for entity in episode.entities})
    return store.record(
        question=f"{next(iter(kinds))} strategy cluster",
        outcome="distilled_candidate",
        tool_seq=sorted({tool for episode in episodes for tool in episode.tool_seq}),
        entities=entities,
        reflection=lesson,
        source="trajectory_distillation",
        signal="labeled_contrast",
        case_ids=[episode.case_id for episode in episodes],
        task_kind=next(iter(kinds)),
        applicability=applicability,
        validation={"stage": "candidate", "evidence_count": len(episodes)},
    ) or {}
