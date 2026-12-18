# -*- coding: utf-8 -*-
"""评测专用的 LLM 调用与成本计量。

三条链路 MUST 共用同一模型、同一温度（固定 0）、同一 max_tokens，否则对照不公平。
token 计量复用 `core/runtime/budget.py` 的缓存命中折扣口径，与实际计费一致。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from config.llm_config import create_llm_client, get_llm_config
from core.observability.trace import extract_usage
from core.runtime.budget import TokenBudget

EVAL_TEMPERATURE = 0.0
EVAL_MAX_TOKENS = 2048


@dataclass
class CostMeter:
    """逐条用例的成本与效率计量。"""

    turns: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cache_hit_tokens: int = 0
    effective_tokens: int = 0
    latency_ms: int = 0
    _budget: TokenBudget = field(default_factory=lambda: TokenBudget(get_llm_config().get("budget")))

    def record(self, usage: dict[str, Any], latency_ms: int, turns: int = 1) -> None:
        self.turns += turns
        self.prompt_tokens += int(usage.get("prompt_tokens", 0) or 0)
        self.completion_tokens += int(usage.get("completion_tokens", 0) or 0)
        self.total_tokens += int(usage.get("total_tokens", 0) or 0)
        self.cache_hit_tokens += int(usage.get("cache_hit_tokens", 0) or 0)
        self.effective_tokens += self._budget.add_usage(usage)
        self.latency_ms += int(latency_ms)

    def merge(self, other: "CostMeter") -> None:
        self.turns += other.turns
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.total_tokens += other.total_tokens
        self.cache_hit_tokens += other.cache_hit_tokens
        self.effective_tokens += other.effective_tokens
        self.latency_ms += other.latency_ms

    def to_dict(self) -> dict[str, int]:
        return {
            "turns": self.turns,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cache_hit_tokens": self.cache_hit_tokens,
            "effective_tokens": self.effective_tokens,
            "latency_ms": self.latency_ms,
        }


class EvalLLM:
    """固定参数的一次性问答客户端，三条链路共用。

    `replay=True` 时，同一进程内完全相同的请求回放首次响应——这是**配对消融**的需要：
    同一次运行内比较 `system` 与 `no_heuristics` 时，必须让两条链路看到同一个响应，
    否则差值里会混入供应商端采样噪声。

    独立可靠性实验要求相反：每个 trial 必须真实独立采样，因此每个 trial 使用**新的**
    `EvalLLM` 实例（缓存恒为空），或显式传 `replay=False`。跨 trial 复用实例等于回放旧响应，
    会把「一次结果」重复计入多次 trial 的分母。
    """

    def __init__(self, model: str = "", temperature: float = EVAL_TEMPERATURE,
                 max_tokens: int = EVAL_MAX_TOKENS, replay: bool = True) -> None:
        cfg = get_llm_config()
        self.config = cfg
        self.model = model or str(cfg.get("model") or "")
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.replay = bool(replay)
        self.client = create_llm_client(cfg)
        self._response_cache: dict[tuple[str, str, str, float, int], tuple[str, dict[str, Any], int]] = {}

    def describe(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "provider": str(self.config.get("provider", "")),
            "api_mode": str(self.config.get("api_mode", "chat")),
            "deterministic_replay": self.replay,
        }

    def complete(self, system_prompt: str, user_prompt: str, meter: CostMeter) -> str:
        cache_key = (self.model, system_prompt, user_prompt, self.temperature, self.max_tokens)
        if self.replay:
            cached = self._response_cache.get(cache_key)
            if cached is not None:
                content, usage, latency_ms = cached
                meter.record(usage, latency_ms)
                return content

        started = time.time()
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )
        latency_ms = int((time.time() - started) * 1000)
        usage = extract_usage(response)
        meter.record(usage, latency_ms)
        choice = response.choices[0]
        content = str(getattr(choice.message, "content", "") or "")
        finish_reason = str(getattr(choice, "finish_reason", "") or "")
        truncated = finish_reason == "length" or bool(getattr(choice, "finish_reason", None) == "length")

        # 推理模型可能把 max_tokens 全部花在 reasoning 上：要么 content 为空（finish_reason=length），
        # 要么 JSON 在中间被截断。这属于生成预算耗尽而非模型能力问题：单次重试并放宽 max_tokens，
        # 避免把“预算不足”误计为拒答/解析失败。
        if not content.strip() or truncated:
            retry_max = min(max(self.max_tokens * 2, self.max_tokens + 1024), 8192)
            started2 = time.time()
            response2 = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=self.temperature,
                max_tokens=retry_max,
            )
            latency_ms += int((time.time() - started2) * 1000)
            usage2 = extract_usage(response2)
            meter.record(usage2, int((time.time() - started2) * 1000))
            content2 = str(getattr(response2.choices[0].message, "content", "") or "")
            if content2.strip():
                content = content2

        if self.replay:
            self._response_cache[cache_key] = (content, dict(usage), latency_ms)
        return content
