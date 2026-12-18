"""
经验记忆（add-experience-memory）—— 情景记忆 + 规则注入

三层结构：
  1) 情景记忆：logs/experience.jsonl，一行一条经验（candidate/verified）
  2) 规则库：config/experience_rules.md（正式区块注入，候选区块待人工审核）
  3) 注入：build_experience_section() 按意图门控构建随请求发送的历史经验区块

设计约束（见 openspec/changes/add-experience-memory/design.md）：
  - 新经验一律 candidate，须过验证闭环（--cases 复测）才 verified
  - 注入区块 ≤ max_inject_chars（默认 800），正式规则 ≤ max_rules（默认 10）
  - experience.enabled=false 时完全关闭（注入返回空串，落库跳过）
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import threading
import time
import uuid
from contextlib import contextmanager
from collections.abc import Callable
from typing import Any

from core.storage.cache import INTENT_WRITE, classify_intent
from core.observability.logger import setup_logger

logger = setup_logger("experience")

_PROJECT_ROOT = pathlib.Path(__file__).parents[2]
_LOCAL_STORE_LOCK = threading.RLock()


@contextmanager
def _store_write_lock(path: pathlib.Path):
    """Serialize updates across sessions and workers before read-modify-write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with _LOCAL_STORE_LOCK, lock_path.open("a+b") as lock_file:
        if lock_file.seek(0, os.SEEK_END) == 0:
            lock_file.write(b"\0")
            lock_file.flush()
        lock_file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            lock_file.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "store_file": "logs/experience.jsonl",
    "rules_file": "config/experience_rules.md",
    "max_rules": 10,            # 正式规则注入上限
    "max_inject_chars": 800,    # 注入区块总字符上限
    "reflect_max_per_session": 1,  # 每会话实时反思调用上限
    "distill_min_cluster_size": 3,  # 同类新证据达到阈值才离线蒸馏
    "retire_min_trials": 4,     # 至少试用 N 次后才判定淘汰
    "retire_win_rate": 0.5,     # 胜率低于该值 → retired
    "candidate_retention_days": 30,
    "learned_skills_enabled": True,
    "learned_skills_dir": "skills/learned",
    "learned_skill_max_entries": 2,
    "learned_skill_max_chars": 600,
    "episodic_top_k": 2,
    "candidate_trial_enabled": False,
    "promotion_min_cases": 10,
    "promotion_min_wins": 2,
    "promotion_max_losses": 0,
    "promotion_min_utility": 1.0,
}


_AGGREGATION_QUERY = re.compile(r"平均|均值|合计|总额|总数|总计|统计|求和|最大|最小|最高|最低|按.{0,8}分组|每.{0,10}(?:平均|总|合计|数量|多少)")


def infer_task_kind(question: str) -> str:
    """Conservative gate: only explicit aggregation language selects aggregate lessons."""
    return "aggregation" if _AGGREGATION_QUERY.search(question or "") else "general_read"


def get_experience_config() -> dict[str, Any]:
    """读取 llm.yaml 的 experience 段，缺省用 DEFAULT_CONFIG。"""
    try:
        from config.llm_config import get_llm_config
        cfg = get_llm_config().get("experience") or {}
    except Exception:  # noqa: BLE001
        cfg = {}
    merged = {**DEFAULT_CONFIG, **cfg}
    if os.getenv("EXPERIENCE_STORE_FILE"):
        merged["store_file"] = os.environ["EXPERIENCE_STORE_FILE"]
    candidate_trial = os.getenv("EXPERIENCE_CANDIDATE_TRIAL_ENABLED")
    if candidate_trial is not None:
        merged["candidate_trial_enabled"] = candidate_trial.strip().lower() in {"1", "true", "yes", "on"}
    enabled = merged.get("enabled", True)
    if isinstance(enabled, str):
        merged["enabled"] = enabled.strip().lower() not in {"false", "0", "no", "off"}
    return merged


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  情景记忆（Episodic Store）
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

# 反思文本中疑似工具名的 token（snake_case 标识符）
_TOOL_TOKEN_RE = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+")

# 一次性故障描述，不构成可复用经验
_EPHEMERAL_PATTERNS = ("开启新会话", "开新会话", "token超限", "token 超限", "token硬限")


def _known_tool_names() -> set[str]:
    """注册表中的真实工具名（惰性导入，失败时返回空集=不校验）。"""
    try:
        from skills.registry import SKILL_REGISTRY
        return set(SKILL_REGISTRY.keys())
    except Exception:  # noqa: BLE001
        return set()


def sanitize_reflection(reflection: str) -> str:
    """质量闸门：过滤幻觉工具名与一次性故障描述，返回清洗后的反思（可能为空串）。

    - 反思中出现 snake_case 工具名但不在注册表 → 视为幻觉，整条丢弃
    - 命中一次性故障模式（如"开启新会话"）→ 丢弃
    """
    text = (reflection or "").strip()
    if not text:
        return ""
    if any(p in text for p in _EPHEMERAL_PATTERNS):
        logger.info(f"[经验闸门] 丢弃一次性故障反思：{text[:50]}")
        return ""
    known = _known_tool_names()
    if known:
        mentioned = set(_TOOL_TOKEN_RE.findall(text))
        # 允许约定占位符
        mentioned -= {"valid_paths", "object_type_id", "action_type"}
        unknown = {m for m in mentioned if m not in known}
        if unknown:
            logger.info(f"[经验闸门] 丢弃含幻觉工具名 {unknown} 的反思：{text[:50]}")
            return ""
    return text


class ExperienceStore:
    """JSONL 情景经验库。"""

    def __init__(self, path: str | pathlib.Path | None = None, config: dict | None = None):
        self.config = config or get_experience_config()
        p = path or self.config["store_file"]
        self.path = pathlib.Path(p)
        if not self.path.is_absolute():
            self.path = _PROJECT_ROOT / self.path

    @property
    def enabled(self) -> bool:
        return bool(self.config.get("enabled", True))

    def _replace_entries(self, entries: list[dict]) -> None:
        """Replace a complete snapshot while caller holds the write lock."""
        temporary = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("w", encoding="utf-8") as f:
                for entry in entries:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def record(
        self,
        question: str,
        outcome: str,
        tool_seq: list[str] | None = None,
        entities: list[str] | None = None,
        reflection: str = "",
        source: str = "online",
        trace_id: str = "",
        signal: str = "",
        case_ids: list[str] | None = None,
        validation: dict[str, Any] | None = None,
        task_kind: str = "",
        applicability: dict[str, Any] | None = None,
    ) -> dict | None:
        """追加一条经验，默认 status=candidate。enabled=false 时跳过。

        质量闸门（不满足则返回 None，不落库）：
          1) 反思清洗：幻觉工具名 / 一次性故障描述 → 反思置空
          2) 低价值跳过：pass 且无反思的 online 记录不落库
          3) 去重：(question, tool_seq, outcome, reflection) 与已有记录重复则跳过
        """
        if not self.enabled:
            return None
        reflection = sanitize_reflection(reflection)
        tool_seq = tool_seq or []
        case_ids = case_ids or []
        normalized_signal = signal or outcome
        if outcome == "pass" and source == "regression":
            return None
        with _store_write_lock(self.path):
            novel_tool_chain = self._is_novel_tool_chain(tool_seq)
            high_signal = outcome != "pass" or signal in {
                "user_correction", "user_corrected", "tool_failure", "tool_error",
                "regression_failure", "budget_warning",
            }
            if not (reflection or high_signal or novel_tool_chain):
                return None
            sig = (question, tuple(tool_seq), outcome, reflection, normalized_signal)
            for e in self.load():
                if (e.get("question"), tuple(e.get("tool_seq") or []),
                        e.get("outcome"), e.get("reflection", ""), e.get("signal", "")) == sig:
                    logger.info(f"[经验闸门] 重复经验跳过：{question[:30]}")
                    return None
            entry = {
                "id": f"exp-{uuid.uuid4().hex[:8]}",
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "question": question,
                "entities": entities or [],
                "intent": classify_intent(question).lower(),
                "task_kind": task_kind or infer_task_kind(question),
                "tool_seq": tool_seq,
                "outcome": outcome,
                "reflection": reflection,
                "source": source,
                "status": "candidate",
                "trace_id": trace_id,
                "signal": normalized_signal,
                "novel_tool_chain": novel_tool_chain,
                "case_ids": case_ids,
                "validation": validation or {},
                "applicability": applicability or {},
            }
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return entry

    def _is_novel_tool_chain(self, tool_seq: list[str]) -> bool:
        """首次出现的非空工具链是可供离线审阅的高信号证据。"""
        if not tool_seq:
            return False
        signature = tuple(tool_seq)
        return not any(tuple(entry.get("tool_seq") or []) == signature for entry in self.load())

    def load(self, status: str | None = None, source: str | None = None) -> list[dict]:
        if not self.path.exists():
            return []
        entries: list[dict] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if status and e.get("status") != status:
                continue
            if source and e.get("source") != source:
                continue
            entries.append(e)
        return entries

    def mark_verified(self, exp_ids: list[str], validation: dict[str, Any] | None = None) -> int:
        """仅在人工审阅且关联测试通过后晋升候选经验。"""
        automated = bool(validation and validation.get("automated"))
        reviewed = bool(validation and validation.get("reviewed"))
        if not validation or not validation.get("passed") or not (reviewed or automated):
            raise ValueError("经验晋升需要人工审阅，或独立留出集自动验证证据")
        case_ids = validation.get("case_ids")
        if not isinstance(case_ids, list) or not case_ids or not all(isinstance(x, str) and x for x in case_ids):
            raise ValueError("经验晋升需要非空的关联测试 ID")
        paired = validation.get("paired_eval") or {}
        utility = float(paired.get(
            "utility", int(paired.get("wins", 0)) - 2 * int(paired.get("losses", 0))
        ))
        if (int(paired.get("cases", 0)) < int(self.config.get("promotion_min_cases", 10))
                or int(paired.get("wins", 0)) < int(self.config.get("promotion_min_wins", 2))
                or int(paired.get("losses", 0)) > int(self.config.get("promotion_max_losses", 0))
                or utility < float(self.config.get("promotion_min_utility", 1.0))):
            raise ValueError("经验晋升需要独立配对评测达到最少题数、净胜与回归门槛")
        if automated and not paired.get("disjoint_holdout"):
            raise ValueError("自动晋升要求训练证据与留出评测用例完全隔离")
        with _store_write_lock(self.path):
            entries = self.load()
            ids = set(exp_ids)
            updated = 0
            for e in entries:
                if e.get("id") in ids and e.get("status") == "candidate" and e.get("reflection"):
                    e["status"] = "verified"
                    e["case_ids"] = case_ids
                    e["validation"] = validation
                    updated += 1
            if updated:
                self._replace_entries(entries)
            return updated

    def apply_evaluation(self, exp_id: str, evidence: dict[str, Any]) -> str:
        """Persist holdout evidence and retire a sufficiently tested harmful candidate."""
        if not evidence.get("disjoint_holdout"):
            raise ValueError("候选评测必须使用与训练证据隔离的留出集")
        with _store_write_lock(self.path):
            entries = self.load()
            matched = next((entry for entry in entries if entry.get("id") == exp_id), None)
            if matched is None:
                raise ValueError(f"unknown experience id: {exp_id}")
            validation = dict(matched.get("validation") or {})
            validation["paired_eval"] = dict(evidence)
            matched["validation"] = validation
            enough = int(evidence.get("cases", 0)) >= int(self.config.get("promotion_min_cases", 10))
            harmful = int(evidence.get("losses", 0)) > int(self.config.get("promotion_max_losses", 0))
            no_gain = float(evidence.get("utility", 0)) < float(
                self.config.get("promotion_min_utility", 1.0)
            )
            if matched.get("status") == "candidate" and (harmful or enough and no_gain):
                matched["status"] = "retired"
            self._replace_entries(entries)
            return str(matched.get("status") or "")

    def retire_expired(self, now: float | None = None) -> int:
        """将超过保留期、尚未验证的候选退役，防止证据库无限增长。"""
        if not self.enabled:
            return 0
        cutoff = (now if now is not None else time.time()) - (
            float(self.config.get("candidate_retention_days", 30)) * 86400)
        with _store_write_lock(self.path):
            entries = self.load()
            retired = 0
            for entry in entries:
                if entry.get("status") != "candidate":
                    continue
                try:
                    created = time.mktime(time.strptime(entry.get("ts", ""), "%Y-%m-%dT%H:%M:%S"))
                except (TypeError, ValueError):
                    continue
                if created < cutoff:
                    entry["status"] = "retired"
                    retired += 1
            if retired:
                self._replace_entries(entries)
            return retired

    def retrieve(self, question: str, k: int | None = None) -> list[dict]:
        """按实体/意图及问题文本相似度匹配经验，返回 top-k。

        自我进化：verified 优先；带反思的 candidate 以降权分参与"影子试用"，
        由 report_usage 的胜负统计决定晋升或淘汰。retired 永不注入。
        """
        k = k or int(self.config.get("episodic_top_k", 2))
        intent = classify_intent(question).lower()
        query_kind = infer_task_kind(question)
        scored: list[tuple[float, dict]] = []
        for e in self.load():
            status = e.get("status")
            if status not in {"candidate", "verified"}:
                continue
            if status == "candidate" and not e.get("reflection"):
                continue
            if status == "candidate" and (intent == "write" or not self.config.get("candidate_trial_enabled", True)):
                continue
            entry_kind = e.get("task_kind") or infer_task_kind(e.get("question", ""))
            if (entry_kind == "aggregation") != (query_kind == "aggregation"):
                continue
            declared_entities = [str(ent) for ent in (e.get("entities") or []) if ent]
            if status == "candidate" and declared_entities and not any(
                ent in question for ent in declared_entities
            ):
                continue
            applicability = e.get("applicability") or {}
            if not self._matches_applicability(question, applicability):
                continue
            score = 0.0
            if e.get("intent") == intent:
                score += 1
            else:
                continue
            overlap = False
            for ent in e.get("entities", []):
                if ent and ent in question:
                    score += 2
                    overlap = True
            old_terms = {e["question"][i:i + 2] for i in range(len(e.get("question", "")) - 1)}
            new_terms = {question[i:i + 2] for i in range(len(question) - 1)}
            if old_terms and new_terms:
                similarity = len(old_terms & new_terms) / min(len(old_terms), len(new_terms))
                if similarity >= 0.25:
                    score += similarity
                    overlap = True
            if not overlap:
                continue
            if status == "candidate":
                score -= 0.5  # 影子试用：低于同分 verified
            scored.append((score, e))
        scored.sort(key=lambda x: -x[0])
        return [e for _, e in scored[:k]]

    @staticmethod
    def _matches_applicability(question: str, applicability: dict[str, Any]) -> bool:
        """Require every declared term group to match; empty scope remains compatible."""
        groups = applicability.get("all_term_groups") if isinstance(applicability, dict) else None
        if not groups:
            return True
        for group in groups:
            terms = group if isinstance(group, list) else [group]
            if not any(str(term) and str(term) in question for term in terms):
                return False
        excluded = applicability.get("exclude_terms") or []
        return not any(str(term) and str(term) in question for term in excluded)

    def report_usage(self, exp_ids: list[str], success: bool | None = None) -> None:
        """Track exposure; only externally verified outcomes count as wins/losses.

        候选证据只能由关联回归验证显式晋升；这里仅记录使用结果并淘汰低价值证据。
        """
        if not exp_ids or not self.enabled:
            return
        with _store_write_lock(self.path):
            ids = set(exp_ids)
            entries = self.load()
            min_trials = int(self.config.get("retire_min_trials", 4))
            retire_rate = float(self.config.get("retire_win_rate", 0.5))
            changed = False
            for e in entries:
                if e.get("id") not in ids:
                    continue
                e["hits"] = int(e.get("hits", 0)) + 1
                if success is True:
                    e["wins"] = int(e.get("wins", 0)) + 1
                elif success is False:
                    e["losses"] = int(e.get("losses", 0)) + 1
                wins, losses, hits = int(e.get("wins", 0)), int(e.get("losses", 0)), e["hits"]
                labeled = wins + losses
                if e.get("status") == "candidate" and labeled >= min_trials and wins / labeled < retire_rate:
                    e["status"] = "retired"
                    logger.info(f"[经验进化] 淘汰 retired：{e['id']} 胜率 {wins}/{hits}")
                changed = True
            if changed:
                self._replace_entries(entries)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  规则库解析与注入
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

_SECTION_RE = re.compile(r"^##\s+(.+)$")


def load_rules(rules_path: str | pathlib.Path | None = None,
               config: dict | None = None) -> dict[str, list[str]]:
    """解析 experience_rules.md，返回 {"general": [...], "write": [...]}（仅正式区块）。

    文件结构约定：
      ## 通用规则（正式）      → general
      ## 写操作军规（正式）    → write
      ## 候选规则（待审核）    → 忽略（不注入）
    """
    cfg = config or get_experience_config()
    p = pathlib.Path(rules_path or cfg["rules_file"])
    if not p.is_absolute():
        p = _PROJECT_ROOT / p
    rules: dict[str, list[str]] = {"general": [], "write": []}
    if not p.exists():
        return rules
    current: str | None = None
    for line in p.read_text(encoding="utf-8").splitlines():
        m = _SECTION_RE.match(line.strip())
        if m:
            title = m.group(1)
            if "候选" in title:
                current = None
            elif "写操作" in title or "写军规" in title:
                current = "write"
            elif "通用" in title:
                current = "general"
            else:
                current = None
            continue
        if current and line.strip().startswith("- "):
            rules[current].append(line.strip()[2:].strip())
    return rules


def build_experience_section(question: str,
                             store: ExperienceStore | None = None,
                             config: dict | None = None) -> str:
    """构建注入区块（兼容旧调用，只返回文本）。"""
    section, _ = build_experience_injection(question, store=store, config=config)
    return section


def build_experience_injection(question: str,
                               store: ExperienceStore | None = None,
                               config: dict | None = None) -> tuple[str, list[str]]:
    """构建随请求发送的正式规则、技能和相关情景经验。

    - enabled=false / 无可注入内容 → 返回 ("", [])
    - 通用正式规则始终注入；写操作军规仅在写意图时注入（意图门控）
    - 总长截断到 max_inject_chars
    """
    cfg = config or get_experience_config()
    if not cfg.get("enabled", True):
        return "", []
    store = store or ExperienceStore(config=cfg)
    store.retire_expired()
    rules = load_rules(config=cfg)
    max_rules = int(cfg.get("max_rules", 10))
    max_chars = int(cfg.get("max_inject_chars", 800))
    lines: list[str] = []
    picked: list[str] = list(rules["general"])
    if classify_intent(question) == INTENT_WRITE:
        picked += rules["write"]
    for r in picked[:max_rules]:
        lines.append(f"- {r}")

    try:
        from core.learning.learned_skills import LearnedSkillStore
        skill_block = LearnedSkillStore(config=cfg).build_inject_block(
            question, classify_intent(question).lower())
    except Exception:  # noqa: BLE001
        logger.warning("[学习技能] 构建注入区块失败，跳过", exc_info=True)
        skill_block = ""

    section = ""
    if lines:
        section = "## 已审核的历史规则\n" + "\n".join(lines)
        if len(section) > max_chars:
            section = section[:max_chars].rstrip()

    if skill_block:
        section = f"{section}\n\n{skill_block}" if section else skill_block
    if section and len(section) > max_chars:
        section = section[:max_chars].rstrip()

    injected_ids: list[str] = []
    for entry in store.retrieve(question):
        lesson = str(entry.get("reflection") or "").strip().replace("\n", " ")[:180]
        if not lesson:
            continue
        label = "已验证" if entry["status"] == "verified" else "候选试用"
        addition = f"\n- [{label}经验] {lesson}"
        if len(section) + len(addition) + 14 > max_chars:
            break
        if not injected_ids:
            section += "\n## 相关情景经验"
        section += addition
        injected_ids.append(entry["id"])

    if not section:
        return "", []
    return section, injected_ids


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  实时反思（Online Reflector）⭐
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

# 用户显式纠正的简单模式（弱信号，产出经验一律 candidate）
_CORRECTION_PATTERNS = ("不对", "不是", "错了", "重来", "不要问", "别问", "直接执行", "刚才说了")

_REFLECT_PROMPT = (
    "你是 Agent 的反思器。当前任务执行遇到问题，请根据以下信息用一句话（≤60字）"
    "总结教训，指导后续步骤直接、正确地完成任务（例如：该走哪个工具、缺参数时用 __auto__、"
    "不要绕弯路）。只输出教训本身，不要解释。\n\n"
    "用户问题：{question}\n"
    "失败信号：{signal}\n"
    "已调用工具序列：{tool_seq}\n"
    "补充信息：{detail}"
)


class Reflector:
    """会话内实时反思：失败信号 → LLM 生成教训 → 同会话立即注入 + 落库 candidate。"""

    def __init__(
        self,
        store: ExperienceStore | None = None,
        config: dict | None = None,
        usage_recorder: Callable[[dict[str, Any]], Any] | None = None,
    ):
        self.config = config or get_experience_config()
        self.store = store or ExperienceStore(config=self.config)
        self.max_per_session: int = int(self.config.get("reflect_max_per_session", 1))
        self.usage_recorder = usage_recorder
        self._count = 0

    @property
    def enabled(self) -> bool:
        return bool(self.config.get("enabled", True))

    def can_reflect(self) -> bool:
        return self.enabled and self._count < self.max_per_session

    @staticmethod
    def is_user_correction(prev_assistant: str, user_message: str) -> bool:
        """上一轮 assistant 反问后，用户消息命中纠正模式 → 视为纠正信号。"""
        if not prev_assistant or "？" not in prev_assistant and "?" not in prev_assistant:
            return False
        return any(p in user_message for p in _CORRECTION_PATTERNS)

    def reflect(
        self,
        llm_client: Any,
        model: str,
        question: str,
        signal: str,
        tool_seq: list[str] | None = None,
        detail: str = "",
        trace_id: str = "",
    ) -> str:
        """触发一次反思。返回教训文本（失败/超限时返回空串）。"""
        if not self.can_reflect():
            # 超限：仍落库记录信号，但不调用 LLM
            self.store.record(question, outcome=signal, tool_seq=tool_seq,
                              reflection="", source="online", trace_id=trace_id)
            return ""
        self._count += 1
        prompt = _REFLECT_PROMPT.format(
            question=question, signal=signal,
            tool_seq=tool_seq or [], detail=detail[:500],
        )
        lesson = ""
        try:
            resp = llm_client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
            )
            if self.usage_recorder and getattr(resp, "usage", None):
                usage = resp.usage
                if hasattr(usage, "model_dump"):
                    usage = usage.model_dump()
                elif not isinstance(usage, dict):
                    usage = {
                        key: getattr(usage, key, 0)
                        for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cache_hit_tokens")
                    }
                self.usage_recorder(usage)
            lesson = (resp.choices[0].message.content or "").strip()
        except Exception:  # noqa: BLE001
            logger.warning("[实时反思] LLM 调用失败", exc_info=True)
        self.store.record(question, outcome=signal, tool_seq=tool_seq,
                          reflection=lesson, source="online", trace_id=trace_id)
        if lesson:
            logger.info(f"[实时反思] 教训：{lesson}")
        return lesson


