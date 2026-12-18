from __future__ import annotations

import math
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

# ── 操作意图分类（补丁 A）───────────────────────────────────────────
# embedding 相似度无法区分操作意图（"查询/删除"替换后相似度仍达 0.99），
# 因此在相似度命中后叠加正交的意图一致性校验。
# 词表刻意做宽 WRITE 匹配：READ 误判为 WRITE 只损失命中率（安全侧倾斜）。
WRITE_VERBS: tuple[str, ...] = (
    # 宽匹配单字动词：覆盖 删除/删掉/删了、修改/改成/改一下 等口语化变体
    "删", "改",
    "移除", "清空", "清除", "作废", "撤销", "注销", "去掉",
    "更新", "变更", "编辑", "调整", "设定", "设置",
    "新增", "新建", "添加", "创建", "插入", "录入", "登记", "注册", "加一条", "加个",
    "执行", "触发", "发起", "提交",
    "delete", "remove", "drop", "truncate", "clear",
    "update", "modify", "edit", "alter",
    "insert", "create", "add", "register",
    "execute", "trigger", "submit",
)

INTENT_READ = "READ"
INTENT_WRITE = "WRITE"


def classify_intent(text: str) -> str:
    """按操作动词词表分类问题意图：命中任一 WRITE 动词即 WRITE，否则 READ。"""
    lowered = (text or "").lower()
    for verb in WRITE_VERBS:
        if verb in lowered:
            return INTENT_WRITE
    return INTENT_READ


# 答案复用与读写分类是两个独立问题：READ 也可能是实时业务查询，
# 甚至只是分类器兜底的未知意图。保持 classify_intent 的字符串契约不变，
# 避免改变 PlanCache 的 SQL 重执行路径；文本答案另走封闭白名单。
_STATIC_TOPICS = (
    "本体", "知识图谱", "实体", "关系", "属性", "主键", "外键",
    "语义检索", "语义缓存", "计划缓存", "缓存", "数据库事务",
    "sql", "acid", "rag", "ontology", "knowledge graph", "primary key",
    "foreign key", "semantic retrieval", "semantic cache", "plan cache",
)
_STATIC_TOPIC_PATTERN = "(?:" + "|".join(re.escape(topic) for topic in _STATIC_TOPICS) + ")"
_STATIC_EXPLANATION = re.compile(
    rf"(?:"
    rf"(?:请(?:问)?\s*)?(?:"
    rf"什么是\s*{_STATIC_TOPIC_PATTERN}"
    rf"|{_STATIC_TOPIC_PATTERN}(?:\s*的(?:概念|定义|原理))?\s*是什么"
    rf"|(?:解释|说明|介绍)(?:一下)?\s*{_STATIC_TOPIC_PATTERN}(?:\s*的(?:概念|定义|原理))?"
    rf")"
    rf"|(?:please\s+)?(?:what is\s+|explain\s+|define\s+){_STATIC_TOPIC_PATTERN}"
    rf")\s*[?？。.!！]?",
    re.IGNORECASE,
)


def answer_cache_allowed(question: str) -> bool:
    """仅允许完整、独立的静态概念说明问句复用答案；不确定一律 miss。

    不以缺少「现在」或 classify_intent == READ 推断静态性。主题和句式
    均须完整匹配白名单，业务实体/状态、时间限定、跨轮指代、纠正、复合
    请求以及未识别表达不会通过。该策略只针对历史文本，不限制计划复用。
    """
    if not isinstance(question, str) or classify_intent(question) != INTENT_READ:
        return False
    return _STATIC_EXPLANATION.fullmatch(question.strip()) is not None


@dataclass
class CacheEntry:
    question: str
    answer: str
    embedding: list[float]
    created_at: float
    config_signature: str
    ontology_signature: str
    intent: str = INTENT_READ


class SemanticCache:
    """Session-scoped static-explanation cache with TTL and signature checks."""

    def __init__(
        self,
        max_size: int = 200,
        threshold: float = 0.88,
        direct_threshold: float = 0.95,
        ttl_seconds: int = 1800,
        enabled: bool = False,
    ) -> None:
        self.max_size = max(1, int(max_size))
        self.threshold = float(threshold)
        self.direct_threshold = float(direct_threshold)
        self.ttl_seconds = max(1, int(ttl_seconds))
        self.enabled = bool(enabled)
        self._entries_by_session: dict[str, list[CacheEntry]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.intent_blocked = 0

    @classmethod
    def from_config(cls, config: dict[str, Any] | None) -> "SemanticCache":
        cfg = config or {}
        enabled_raw = cfg.get("enabled", False)
        if isinstance(enabled_raw, str):
            enabled = enabled_raw.strip().lower() not in ("", "false", "0", "no", "off")
        else:
            enabled = bool(enabled_raw)
        return cls(
            max_size=int(cfg.get("max_size", 200) or 200),
            threshold=float(cfg.get("threshold", 0.88) or 0.88),
            direct_threshold=float(cfg.get("direct_threshold", 0.95) or 0.95),
            ttl_seconds=int(cfg.get("ttl_seconds", 1800) or 1800),
            enabled=enabled,
        )

    def get(
        self,
        session_id: str,
        question_embedding: list[float],
        config_signature: str,
        ontology_signature: str,
        question: str = "",
    ) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        # 查询侧也必须 gate，不能只靠新条目写入时校验：进程中可能已有旧答案。
        if not answer_cache_allowed(question):
            self.misses += 1
            if classify_intent(question) == INTENT_WRITE:
                self.intent_blocked += 1
            return None

        now = time.time()
        best_entry: CacheEntry | None = None
        best_score = -1.0

        with self._lock:
            entries = [
                entry for entry in self._entries_by_session.get(session_id, [])
                if now - entry.created_at <= self.ttl_seconds
                and entry.config_signature == config_signature
                and entry.ontology_signature == ontology_signature
                and answer_cache_allowed(entry.question)
            ]
            self._entries_by_session[session_id] = entries

            for entry in entries:
                score = cosine_similarity(question_embedding, entry.embedding)
                if score > best_score:
                    best_score = score
                    best_entry = entry

        if not best_entry or best_score < self.threshold:
            self.misses += 1
            return None

        # ── 意图一致性校验（补丁 A）：相似度命中后，问题与条目意图不一致判 miss ──
        if classify_intent(question) != best_entry.intent:
            self.intent_blocked += 1
            self.misses += 1
            return None

        self.hits += 1
        return {
            "answer": best_entry.answer,
            "cached_question": best_entry.question,
            "similarity": round(float(best_score), 4),
            "direct": best_score >= self.direct_threshold,
        }

    def set(
        self,
        session_id: str,
        question: str,
        answer: str,
        embedding: list[float],
        config_signature: str,
        ontology_signature: str,
    ) -> None:
        if not self.enabled or not answer.strip() or not embedding:
            return
        if not answer_cache_allowed(question):
            return
        intent = classify_intent(question)
        entry = CacheEntry(
            question=question,
            answer=answer,
            embedding=embedding,
            created_at=time.time(),
            config_signature=config_signature,
            ontology_signature=ontology_signature,
            intent=intent,
        )
        with self._lock:
            entries = self._entries_by_session.setdefault(session_id, [])
            entries.append(entry)
            if len(entries) > self.max_size:
                del entries[:len(entries) - self.max_size]

    def clear_session(self, session_id: str) -> int:
        """写后失效（补丁 C）：清空指定会话的全部缓存条目，返回清除数量。"""
        with self._lock:
            entries = self._entries_by_session.pop(session_id, [])
        return len(entries)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            size = sum(len(entries) for entries in self._entries_by_session.values())
            sessions = len(self._entries_by_session)
        total = self.hits + self.misses
        return {
            "enabled": self.enabled,
            "scope": "session",
            "size": size,
            "sessions": sessions,
            "hits": self.hits,
            "misses": self.misses,
            "intent_blocked": self.intent_blocked,
            "hit_rate": f"{(self.hits / total):.1%}" if total else "0.0%",
            "threshold": self.threshold,
            "direct_threshold": self.direct_threshold,
        }


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0
