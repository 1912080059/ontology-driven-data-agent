"""受验证学习型 Skill 的本地发现与确定性路由。"""
from __future__ import annotations

from dataclasses import dataclass
import pathlib
from typing import Any

import yaml

from core.observability.logger import setup_logger

logger = setup_logger("learned_skills")

_PROJECT_ROOT = pathlib.Path(__file__).parents[2]
_REQUIRED_SECTIONS = ("## Steps", "## Failure Recovery", "## Verification")


@dataclass(frozen=True)
class LearnedSkill:
    name: str
    status: str
    intents: tuple[str, ...]
    triggers: tuple[str, ...]
    tools: tuple[str, ...]
    runtime: str
    evidence_ids: tuple[str, ...]
    case_ids: tuple[str, ...]
    path: pathlib.Path


class LearnedSkillStore:
    """从 ``skills/learned`` 读取经过验证的跨工具运行约束。"""

    def __init__(self, root: str | pathlib.Path | None = None, config: dict[str, Any] | None = None):
        self.config = config or {}
        configured = root or self.config.get("learned_skills_dir", "skills/learned")
        self.root = pathlib.Path(configured)
        if not self.root.is_absolute():
            self.root = _PROJECT_ROOT / self.root

    def discover(self) -> list[LearnedSkill]:
        if not self.root.exists():
            return []
        skills: list[LearnedSkill] = []
        for path in sorted(self.root.glob("*/SKILL.md")):
            skill = self._parse(path)
            if skill:
                skills.append(skill)
        return skills

    def route(self, question: str, intent: str) -> list[LearnedSkill]:
        if not self.config.get("learned_skills_enabled", True):
            return []
        max_entries = int(self.config.get("learned_skill_max_entries", 2))
        matched = [
            skill for skill in self.discover()
            if skill.status == "verified"
            and (not skill.intents or intent.lower() in skill.intents)
            and any(trigger in question for trigger in skill.triggers)
        ]
        return matched[:max_entries]

    def build_inject_block(self, question: str, intent: str) -> str:
        skills = self.route(question, intent)
        if not skills:
            return ""
        lines = [f"- [已验证技能：{skill.name}] {skill.runtime}" for skill in skills]
        block = "## 已验证流程约束\n" + "\n".join(lines)
        max_chars = int(self.config.get("learned_skill_max_chars", 600))
        return block[:max_chars].rstrip()

    def _parse(self, path: pathlib.Path) -> LearnedSkill | None:
        try:
            text = path.read_text(encoding="utf-8")
            frontmatter, body = self._split_frontmatter(text)
            metadata = yaml.safe_load(frontmatter) or {}
        except (OSError, yaml.YAMLError, ValueError) as exc:
            logger.warning("[学习技能] 无法读取 %s: %s", path, exc)
            return None
        if not isinstance(metadata, dict) or not all(section in body for section in _REQUIRED_SECTIONS):
            return None
        name = str(metadata.get("name") or "").strip()
        runtime = str(metadata.get("runtime") or "").strip()
        tools = self._as_strings(metadata.get("tools"))
        if not name or not runtime or not self._tools_exist(tools):
            return None
        return LearnedSkill(
            name=name,
            status=str(metadata.get("status") or "draft").strip().lower(),
            intents=self._as_strings(metadata.get("intents")),
            triggers=self._as_strings(metadata.get("triggers")),
            tools=tools,
            runtime=runtime,
            evidence_ids=self._as_strings(metadata.get("evidence_ids")),
            case_ids=self._as_strings(metadata.get("case_ids")),
            path=path,
        )

    @staticmethod
    def _split_frontmatter(text: str) -> tuple[str, str]:
        if not text.startswith("---\n"):
            raise ValueError("missing YAML frontmatter")
        _, frontmatter, body = text.split("---", 2)
        return frontmatter, body

    @staticmethod
    def _as_strings(value: Any) -> tuple[str, ...]:
        if not isinstance(value, list):
            return ()
        return tuple(str(item).strip().lower() for item in value if str(item).strip())

    @staticmethod
    def _tools_exist(tools: tuple[str, ...]) -> bool:
        try:
            from skills.registry import SKILL_REGISTRY
            return bool(tools) and set(tools).issubset(SKILL_REGISTRY)
        except Exception:  # noqa: BLE001
            return False