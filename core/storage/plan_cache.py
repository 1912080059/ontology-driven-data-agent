"""
计划缓存（add-plan-cache）—— 命中即绕过 LLM 的确定性快路径

设计定位（见 openspec/changes/add-plan-cache/design.md）：
- 主判据 = 问题「结构模板」（槽位挖空后的捕获正则）：换实体问题只改槽位值、骨架不变，
  整体命中同一模板即为决定性依据；embedding 对被换实体过度敏感（换名后余弦仅 ≈0.72），
  故仅作粗筛下限防跨域巧合命中，不做主判据。
- 缓存内容 = 已验证轨迹「计划模板」：valid_paths + SQL 模板 + 变量槽位，而非具体结果。
- 命中后由本模块代码重放、确定性填槽、生成 SQL、执行，绕过 LLM（不再花 ≈10s）。
- 快但危险：短路前多重正交校验闸门（结构模板 / 读写意图 / 槽位可绑定 / 相似度粗筛），
  任一不过即降级回完整 LLM 流程；宁可 miss 不可错命中。
- 默认安全：enabled=false 时行为与引入本能力前完全一致；无 Redis 时进程内降级。
"""
from __future__ import annotations

import json
import re
import threading
import time
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from core.storage.cache import classify_intent, cosine_similarity
from core.observability.logger import setup_logger

logger = setup_logger("plan_cache")

# 槽位占位符：SQL 模板与问题模式中用 {{S0}}、{{S1}} … 标记变量位置
_SLOT_TOKEN = "{{S%d}}"
_SLOT_TOKEN_RE = re.compile(r"\{\{S(\d+)\}\}")

# 槽位值安全字符集：短路会把捕获值拼进 SQL，拒绝含 SQL 元字符/注释的值（防注入，改走降级）
_UNSAFE_VALUE_RE = re.compile(r"""['"`;\\{}\x00-\x1f\x7f]|--|/\*|\*/""")


def _is_safe_slot_value(value: str) -> bool:
    """槽位值是否可安全绑定进 SQL：非空、长度合理、不含 SQL 元字符/注释。"""
    if not isinstance(value, str):
        return False
    v = value.strip()
    return bool(v) and len(value) <= 128 and _UNSAFE_VALUE_RE.search(value) is None


def _question_pattern(question: str, slots: list[str]) -> str | None:
    """用不重叠的原文位置生成显式 S 序号映射，不依赖 SQL/问句出现顺序。"""
    if (not isinstance(question, str) or not isinstance(slots, list) or not slots
            or not all(_is_safe_slot_value(value) for value in slots)
            or len(set(slots)) != len(slots)):
        return None
    spans = []
    for index, value in enumerate(slots):
        if not _is_safe_slot_value(value) or question.count(value) != 1:
            return None
        start = question.index(value)
        spans.append((start, start + len(value), index))
    pieces = []
    end = 0
    for start, stop, index in sorted(spans):
        if start < end:
            return None
        pieces.extend((re.escape(question[end:start]), f"(?P<S{index}>.+?)"))
        end = stop
    pieces.append(re.escape(question[end:]))
    return "".join(pieces)


def _sql_literal_spans(sql: str) -> list[tuple[int, int, str]] | None:
    """只识别普通单引号字面量；backtick 标识符不替换，双引号歧义直接拒绝。

    这是有意收窄的词法子集，不是 SQL 解析器或通用只读沙箱。注释、方言前缀、
    dollar quoting、反斜杠、相邻字面量等无法统一证明边界的形式全部 miss。
    返回完整字面量（含引号）的原文区间；绝不对 SQL 做全串子串替换。
    """
    if not isinstance(sql, str) or not sql or "\\" in sql:
        return None
    spans = []
    outside = []
    index = 0
    previous_end = -1
    while index < len(sql):
        char = sql[index]
        if char not in "'`":
            if (char in '$[]"' or ord(char) < 32 and char not in "\t\r\n"
                or char == ";" and sql[index + 1:].strip()
                    or sql.startswith(("--", "/*", "*/", "#"), index)):
                return None
            outside.append(char)
            index += 1
            continue
        start = index
        if char == "'" and (
            start > 0 and (sql[start - 1].isalnum() or sql[start - 1] in "_$'\"`&")
            or previous_end >= 0 and not sql[previous_end:start].strip()
        ):
            return None
        index += 1
        value = []
        while index < len(sql):
            if sql[index] == char:
                if index + 1 < len(sql) and sql[index + 1] == char:
                    value.append(char)
                    index += 2
                    continue
                index += 1
                break
            value.append(sql[index])
            index += 1
        else:
            return None
        outside.append(" " * (index - start))
        if char == "'":
            if index < len(sql) and (sql[index].isalnum() or sql[index] in "_$'\"`"):
                return None
            spans.append((start, index, "".join(value)))
            previous_end = index
    skeleton = "".join(outside).strip()
    # One SELECT only; a trailing terminator is harmless, multiple statements are not.
    if (not re.match(r"SELECT\b", skeleton, re.I)
            or re.search(r"\b(INSERT|UPDATE|DELETE|MERGE|INTO|DROP|ALTER|CREATE|CALL|COPY|EXEC|TRUNCATE)\b", skeleton, re.I)):
        return None
    return spans


def extract_sql_literals(sql: str) -> list[str]:
    """Agent 自动沉淀和 storage 使用同一安全词法规则；不支持的 SQL 返回空。"""
    return [value for _, _, value in (_sql_literal_spans(sql) or [])]


def _replace_spans(text: str, replacements: list[tuple[int, int, str]]) -> str:
    pieces = []
    end = 0
    for start, stop, value in replacements:
        pieces.extend((text[end:start], value))
        end = stop
    pieces.append(text[end:])
    return "".join(pieces)


@dataclass
class PlanEntry:
    """一条已验证轨迹的计划模板。"""

    question: str
    embedding: list[float]
    valid_paths: Any
    sql_template: str                 # 变量位置替换为 {{Si}} 的 SQL 骨架
    slots: list[str]                   # 槽位原始值（S0..Sn，与命名捕获显式对应）
    intent: str
    schema_signature: str
    created_at: float = field(default_factory=time.time)
    question_pattern: str = ""         # 由原问题槽位挖空得到的捕获正则（源串）
    entities: list[str] = field(default_factory=list)  # 涉及的实体名（写后失效索引用）

    def match_slots(self, question: str) -> list[str] | None:
        """只接受可从原题重建且原槽位 roundtrip 一致的命名模式；legacy 拒绝。"""
        canonical = _question_pattern(self.question, self.slots)
        if canonical is None or self.question_pattern != canonical:
            return None
        pattern = re.compile(canonical)
        original = pattern.fullmatch(self.question)
        names = [f"S{index}" for index in range(len(self.slots))]
        if original is None or [original.group(name) for name in names] != self.slots:
            return None
        m = pattern.fullmatch((question or "").strip())
        if not m:
            return None
        values = [m.group(name) for name in names]
        if not all(_is_safe_slot_value(value) for value in values):
            return None
        return values

    def bind_sql(self, values: list[str]) -> str | None:
        """再次校验安全值与占位符边界，只替换完整单引号字面量。"""
        if (not values or len(values) != len(self.slots)
                or not all(_is_safe_slot_value(value) for value in values)):
            return None
        spans = _sql_literal_spans(self.sql_template)
        if spans is None:
            return None
        replacements = []
        seen = set()
        for start, stop, literal in spans:
            token = _SLOT_TOKEN_RE.fullmatch(literal)
            if token is None:
                continue
            index = int(token.group(1))
            if index >= len(values) or literal != _SLOT_TOKEN % index:
                return None
            seen.add(index)
            replacements.append((start, stop, "'" + values[index] + "'"))
        if seen != set(range(len(values))):
            return None
        bound = _replace_spans(self.sql_template, replacements)
        if "{{" in bound or "}}" in bound:
            return None
        return bound

    # ── 序列化（Redis 后端）──────────────────────────────────────────
    def to_json(self) -> str:
        return json.dumps(self.__dict__, ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> "PlanEntry":
        data = json.loads(raw)
        return cls(**data)


def build_plan_entry(
    question: str,
    embedding: list[float],
    valid_paths: Any,
    sql: str,
    slot_values: list[str],
    schema_signature: str,
    entities: list[str] | None = None,
    intent: str | None = None,
) -> PlanEntry | None:
    """从一条走通的轨迹构造计划模板：把槽位值在问题与 SQL 中挖空成占位符。

    每个槽位在问题串中恰好出现一次、不与其他槽位重叠，并在 SQL 中至少作为
    一个完整普通单引号字面量出现；原题必须逐字回放原 SQL。否则不落库。
    """
    q = (question or "").strip()
    if not q or not sql:
        return None

    if not all(_is_safe_slot_value(value) for value in slot_values):
        return None
    slots = [value.strip() for value in slot_values]
    pattern = _question_pattern(q, slots)
    spans = _sql_literal_spans(sql)
    if pattern is None or spans is None or "{{" in sql or "}}" in sql:
        return None
    slot_index = {value: index for index, value in enumerate(slots)}
    replacements = []
    seen = set()
    for start, stop, literal in spans:
        if literal in slot_index:
            index = slot_index[literal]
            seen.add(index)
            replacements.append((start, stop, "'" + _SLOT_TOKEN % index + "'"))
        elif any(value in literal for value in slots):
            # LIKE '%entity%' / derived literals cannot be treated as constants safely.
            return None
    if seen != set(range(len(slots))):
        return None
    entry = PlanEntry(
        question=q,
        embedding=list(embedding or []),
        valid_paths=deepcopy(valid_paths),
        sql_template=_replace_spans(sql, replacements),
        slots=slots,
        intent=intent or classify_intent(q),
        schema_signature=schema_signature,
        question_pattern=pattern,
        entities=list(entities or []),
    )
    original_values = entry.match_slots(q)
    if original_values != slots or entry.bind_sql(original_values) != sql:
        return None
    return entry


@dataclass
class ShortCircuitPlan:
    """一次命中且通过全部校验的短路执行计划。"""

    sql: str
    valid_paths: Any
    intent: str
    similarity: float
    confidence: float
    slot_values: list[str]


class PlanCache:
    """问题向量为 key 的计划缓存：命中且校验通过则短路绕过 LLM。"""

    def __init__(
        self,
        enabled: bool = False,
        threshold: float = 0.9,
        min_confidence: float = 0.9,
        ttl_seconds: int = 1800,
        max_size: int = 200,
        scope: str = "session",
        redis_client: Any | None = None,
    ) -> None:
        self.enabled = bool(enabled)
        self.threshold = float(threshold)
        self.min_confidence = float(min_confidence)
        self.ttl_seconds = max(1, int(ttl_seconds))
        self.max_size = max(1, int(max_size))
        self.scope = scope or "session"
        self._redis = redis_client
        self._entries_by_scope: dict[str, list[PlanEntry]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.intent_blocked = 0
        self.slot_failed = 0
        self.low_confidence = 0

    @classmethod
    def from_config(cls, config: dict[str, Any] | None, redis_client: Any | None = None) -> "PlanCache":
        cfg = config or {}
        enabled_raw = cfg.get("enabled", False)
        if isinstance(enabled_raw, str):
            enabled = enabled_raw.strip().lower() not in ("", "false", "0", "no", "off")
        else:
            enabled = bool(enabled_raw)
        return cls(
            enabled=enabled,
            threshold=float(cfg.get("threshold", 0.9) or 0.9),
            min_confidence=float(cfg.get("min_confidence", 0.9) or 0.9),
            ttl_seconds=int(cfg.get("ttl_seconds", 1800) or 1800),
            max_size=int(cfg.get("max_size", 200) or 200),
            scope=str(cfg.get("scope", "session") or "session"),
            redis_client=redis_client,
        )

    # ── Redis key 约定 ───────────────────────────────────────────────
    def _redis_key(self, scope_key: str) -> str:
        return f"plan_cache:{scope_key}"

    def _load_entries(self, scope_key: str) -> list[PlanEntry]:
        if self._redis is not None:
            try:
                raw_list = self._redis.lrange(self._redis_key(scope_key), 0, -1) or []
                return [PlanEntry.from_json(r) for r in raw_list]
            except Exception as exc:  # noqa: BLE001 — Redis 故障静默降级到进程内
                logger.warning(f"[计划缓存] Redis 读取失败，降级进程内: {exc}")
        return list(self._entries_by_scope.get(scope_key, []))

    def _persist_entries(self, scope_key: str, entries: list[PlanEntry]) -> None:
        self._entries_by_scope[scope_key] = entries
        if self._redis is not None:
            try:
                key = self._redis_key(scope_key)
                pipe = self._redis.pipeline()
                pipe.delete(key)
                for entry in entries:
                    pipe.rpush(key, entry.to_json())
                pipe.expire(key, self.ttl_seconds)
                pipe.execute()
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[计划缓存] Redis 写入失败，仅保留进程内: {exc}")

    def get(
        self,
        scope_key: str,
        question_embedding: list[float] | None,
        schema_signature: str,
        question: str,
    ) -> ShortCircuitPlan | None:
        """检索并全量校验；通过则返回可短路的执行计划，否则返回 None（降级）。

        命中判据以「结构模板」为主、embedding 相似度为辅：
        换实体问题（张伟→李娜）只改捕获的槽位值，模板骨架不变，故整体命中同一条
        question_pattern 正则即为决定性依据；而 embedding 对被换实体过度敏感
        （实测换名后余弦仅 ≈0.72），不足以做主判据，仅用作粗筛下限防跨域巧合命中。
        """
        if not self.enabled:
            return None

        now = time.time()
        with self._lock:
            entries = [
                e for e in self._load_entries(scope_key)
                if now - e.created_at <= self.ttl_seconds
                and e.schema_signature == schema_signature
            ]
            self._persist_entries(scope_key, entries)

        q_intent = classify_intent(question)
        matched_template = False   # 有条目模板整体匹配（用于区分未命中原因）
        intent_mismatch = False    # 模板匹配但读写意图不一致

        # 闸门 1（主判据）：结构模板匹配 + 意图一致 + 槽位可确定性回绑
        candidates: list[tuple[PlanEntry, list[str], str, float]] = []
        for entry in entries:
            values = entry.match_slots(question)      # 正则整体匹配 + 槽位值安全
            if values is None:
                continue
            matched_template = True
            if q_intent != entry.intent:              # 读写意图正交校验
                intent_mismatch = True
                continue
            bound_sql = entry.bind_sql(values)        # 槽位回绑 SQL（绝不调 LLM 补槽）
            if bound_sql is None:
                continue
            if question_embedding and entry.embedding:
                sim = cosine_similarity(question_embedding, entry.embedding)
            else:
                sim = 1.0
            candidates.append((entry, values, bound_sql, sim))

        if not candidates:
            if matched_template and intent_mismatch:
                self.intent_blocked += 1
            else:
                self.slot_failed += 1
            self.misses += 1
            return None

        # 结构合法候选中取 embedding 最相似者（多模板并存时择优）
        best_entry, values, bound_sql, best_score = max(candidates, key=lambda c: c[3])

        # 闸门 2（粗筛下限）：余弦须过 threshold，防跨域模板巧合命中；
        # 阈值远低于精确缓存（换实体≈0.72），因结构模板已是主判据。
        if best_score < self.threshold:
            self.low_confidence += 1
            self.misses += 1
            return None

        # 闸门 3（综合置信度）：首版取相似度；低于 min_confidence 降级（防御纵深）
        confidence = float(best_score)
        if confidence < self.min_confidence:
            self.low_confidence += 1
            self.misses += 1
            return None

        self.hits += 1
        return ShortCircuitPlan(
            sql=bound_sql,
            valid_paths=deepcopy(best_entry.valid_paths),
            intent=best_entry.intent,
            similarity=round(float(best_score), 4),
            confidence=round(float(best_score), 4),
            slot_values=values,
        )

    def set(self, scope_key: str, plan: PlanEntry | None) -> None:
        """验证后沉淀：把一条走通且判定正确的计划模板落库（失败/降级不调用此方法）。"""
        if not self.enabled or plan is None:
            return
        with self._lock:
            entries = self._load_entries(scope_key)
            entries.append(deepcopy(plan))
            if len(entries) > self.max_size:  # 容量上限：淘汰最旧
                entries = entries[len(entries) - self.max_size:]
            self._persist_entries(scope_key, entries)

    def invalidate_scope(self, scope_key: str) -> int:
        """清空某 scope 的全部计划（写后保守失效兜底）。"""
        with self._lock:
            entries = self._entries_by_scope.pop(scope_key, [])
            if self._redis is not None:
                try:
                    self._redis.delete(self._redis_key(scope_key))
                except Exception:  # noqa: BLE001
                    pass
        return len(entries)

    def invalidate_entity(self, scope_key: str, entity: str) -> int:
        """写操作成功后：失效涉及该实体的计划条目（按实体名索引，退化为保守清理）。"""
        ent = (entity or "").strip()
        if not ent:
            return self.invalidate_scope(scope_key)
        removed = 0
        with self._lock:
            kept: list[PlanEntry] = []
            for e in self._load_entries(scope_key):
                if ent in e.entities or ent in e.question:
                    removed += 1
                else:
                    kept.append(e)
            self._persist_entries(scope_key, kept)
        return removed

    def stats(self) -> dict[str, Any]:
        with self._lock:
            size = sum(len(v) for v in self._entries_by_scope.values())
            scopes = len(self._entries_by_scope)
        total = self.hits + self.misses
        return {
            "enabled": self.enabled,
            "scope": self.scope,
            "size": size,
            "scopes": scopes,
            "hits": self.hits,
            "misses": self.misses,
            "intent_blocked": self.intent_blocked,
            "slot_failed": self.slot_failed,
            "low_confidence": self.low_confidence,
            "hit_rate": f"{(self.hits / total):.1%}" if total else "0.0%",
            "threshold": self.threshold,
            "min_confidence": self.min_confidence,
        }
