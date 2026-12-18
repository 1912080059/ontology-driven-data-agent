from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class BudgetResult:
    status: str
    model: str
    message: str = ""


class TokenBudget:
    """Session-level token budget guard."""

    def __init__(self, config: dict[str, Any] | None = None, total_tokens: int = 0, warned: bool = False) -> None:
        cfg = config or {}
        self.enabled = bool(cfg.get("enabled", True))
        self.soft_limit = int(cfg.get("soft_limit", 20_000) or 20_000)
        self.hard_limit = int(cfg.get("hard_limit", 60_000) or 60_000)
        self.max_limit = int(cfg.get("max_limit", 100_000) or 100_000)
        self.fallback_model = str(cfg.get("fallback_model") or "")
        self.warn_once_per_session = bool(cfg.get("warn_once_per_session", True))
        self.estimate_when_usage_missing = bool(cfg.get("estimate_when_usage_missing", True))
        # 前缀缓存感知（cache-friendly-context）：命中缓存的 prompt token 按折扣计入预算，
        # 与 DeepSeek 实际计价一致（cache hit ≈ 1 折），避免只增不减的上下文把原始
        # token 堆到熔断线而实际费用很低
        self.cache_hit_discount = float(cfg.get("cache_hit_discount", 0.1))
        self.total_tokens = int(total_tokens or 0)
        self.warned = bool(warned)

    @classmethod
    def from_config(cls, config: dict[str, Any] | None, meta: dict[str, Any] | None = None) -> "TokenBudget":
        payload = meta or {}
        return cls(
            config=config,
            total_tokens=int(payload.get("budget_total_tokens", 0) or 0),
            warned=bool(payload.get("budget_warned", False)),
        )

    def check(self, model: str) -> BudgetResult:
        if not self.enabled:
            return BudgetResult("ok", model)
        if self.total_tokens >= self.max_limit:
            return BudgetResult("blocked", model, "当前会话已达到 token 上限，请开启新会话")
        if self.total_tokens >= self.hard_limit:
            if self.fallback_model and self.fallback_model != model:
                return BudgetResult("downgraded", self.fallback_model, f"Token 已达硬限，模型降级为 {self.fallback_model}")
            return BudgetResult("warning", model, "当前会话 token 已达硬限，请考虑开启新会话")
        if self.total_tokens >= self.soft_limit:
            if not self.warn_once_per_session or not self.warned:
                self.warned = True
                return BudgetResult("warning", model, "当前会话 token 即将超限")
        return BudgetResult("ok", model)

    def add_tokens(self, tokens: int) -> None:
        self.total_tokens += max(int(tokens or 0), 0)

    def add_usage(self, usage: dict[str, Any]) -> int:
        """按有效成本计入预算：缓存命中部分打折，返回实际计入的 token 数。

        usage 无缓存字段（网关不透传）时退化为按 total_tokens 全额计数。
        """
        total = int(usage.get("total_tokens", 0) or 0)
        hit = int(usage.get("cache_hit_tokens", 0) or 0)
        if hit <= 0:
            effective = total
        else:
            effective = max(0, total - hit) + int(hit * self.cache_hit_discount)
        self.add_tokens(effective)
        return effective

    def limits(self) -> dict[str, int]:
        return {"soft": self.soft_limit, "hard": self.hard_limit, "max": self.max_limit}

    def to_meta(self) -> dict[str, Any]:
        return {"budget_total_tokens": self.total_tokens, "budget_warned": self.warned}


def estimate_tokens_from_text(text: str) -> int:
    normalized = str(text or "")
    if not normalized:
        return 0
    ascii_chars = sum(1 for char in normalized if ord(char) < 128)
    non_ascii_chars = len(normalized) - ascii_chars
    return max(1, int(ascii_chars / 4 + non_ascii_chars / 1.7))


def estimate_tokens_from_messages(messages: list[dict[str, Any]]) -> int:
    total = 0
    for message in messages:
        total += estimate_tokens_from_text(str(message.get("content") or ""))
        for call in message.get("tool_calls") or []:
            total += estimate_tokens_from_text(str(call))
    return total
