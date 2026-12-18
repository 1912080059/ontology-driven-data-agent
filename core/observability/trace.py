from __future__ import annotations

import hashlib
import json
import pathlib
import threading
import time
from datetime import datetime, time as datetime_time, timedelta, timezone
from typing import Any

from config.llm_config import get_llm_config
from core.runtime.exceptions import AgentError

_PROJECT_ROOT = pathlib.Path(__file__).parents[2]
_DEFAULT_TRACE_LOG = _PROJECT_ROOT / "logs" / "trace.jsonl"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _get_value(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _observability_config() -> dict:
    try:
        cfg = get_llm_config()
    except Exception:
        return {}
    observability = cfg.get("observability")
    return observability if isinstance(observability, dict) else {}


def _trace_enabled() -> bool:
    value = _observability_config().get("trace_enabled", True)
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


def _trace_log_path() -> pathlib.Path:
    raw = str(_observability_config().get("trace_log_path") or "").strip()
    if not raw:
        return _DEFAULT_TRACE_LOG
    path = pathlib.Path(raw)
    return path if path.is_absolute() else _PROJECT_ROOT / path


def _include_message_preview() -> bool:
    value = _observability_config().get("log_user_message", True)
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


def _preview_text(text: str, limit: int = 120) -> str:
    normalized = " ".join(str(text or "").split())
    return normalized if len(normalized) <= limit else normalized[:limit] + "..."


_BEIJING_TIMEZONE = timezone(timedelta(hours=8))


def _parse_clock(value: Any) -> datetime_time | None:
    try:
        return datetime_time.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _is_peak_time(at: datetime, periods: Any) -> bool:
    local_time = at.astimezone(_BEIJING_TIMEZONE).time().replace(tzinfo=None)
    if not isinstance(periods, list):
        return False
    for period in periods:
        if not isinstance(period, (list, tuple)) or len(period) != 2:
            continue
        start, end = _parse_clock(period[0]), _parse_clock(period[1])
        if start is not None and end is not None and start <= local_time < end:
            return True
    return False


def _cost_rates(model: str = "", at: datetime | None = None) -> tuple[float, float, float]:
    try:
        cfg = get_llm_config()
    except Exception:
        return 0.0, 0.0, 0.0
    observability = cfg.get("observability") if isinstance(cfg.get("observability"), dict) else {}
    cost = cfg.get("cost") if isinstance(cfg.get("cost"), dict) else {}
    models = cost.get("models") if isinstance(cost.get("models"), dict) else {}
    model_name = str(model or cost.get("default_model") or "").strip().lower()
    model_rates = models.get(model_name)
    if isinstance(model_rates, dict):
        current_time = at or datetime.now(timezone.utc)
        period_name = "peak" if _is_peak_time(current_time, cost.get("peak_periods")) else "off_peak"
        period_rates = model_rates.get(period_name)
        if isinstance(period_rates, dict):
            try:
                # 配置以人民币/百万 tokens 表示，内部沿用每千 tokens 费率。
                return (
                    float(period_rates.get("prompt", 0) or 0) / 1000,
                    float(period_rates.get("completion", 0) or 0) / 1000,
                    float(period_rates.get("prompt_cache_hit", 0) or 0) / 1000,
                )
            except (TypeError, ValueError):
                return 0.0, 0.0, 0.0

    # 兼容旧配置及未迁移的其他模型。
    prompt_rate = observability.get("cost_per_1k_prompt", cost.get("cost_per_1k_prompt", 0))
    completion_rate = observability.get(
        "cost_per_1k_completion", cost.get("cost_per_1k_completion", 0)
    )
    cache_hit_rate = observability.get(
        "cost_per_1k_prompt_cache_hit", cost.get("cost_per_1k_prompt_cache_hit", None)
    )
    try:
        prompt_f = float(prompt_rate or 0)
        completion_f = float(completion_rate or 0)
        # 未配置缓存命中价时退化为与未命中同价（缓存不打折）
        cache_hit_f = float(cache_hit_rate) if cache_hit_rate is not None else prompt_f
        return prompt_f, completion_f, cache_hit_f
    except (TypeError, ValueError):
        return 0.0, 0.0, 0.0


def estimate_cost(
    prompt_tokens: int,
    completion_tokens: int,
    cache_hit_tokens: int = 0,
    model: str = "",
    at: datetime | None = None,
) -> float:
    """缓存感知成本估算：命中前缀缓存的 prompt token 按缓存命中价计费。"""
    prompt_rate, completion_rate, cache_hit_rate = _cost_rates(model, at)
    hit = min(max(int(cache_hit_tokens or 0), 0), max(int(prompt_tokens or 0), 0))
    miss = max(int(prompt_tokens or 0) - hit, 0)
    cost = (
        miss / 1000 * prompt_rate
        + hit / 1000 * cache_hit_rate
        + completion_tokens / 1000 * completion_rate
    )
    return round(cost, 6)


def extract_usage(response: Any) -> dict:
    usage = _get_value(response, "usage")
    prompt_tokens = int(
        _get_value(usage, "prompt_tokens", None)
        or _get_value(usage, "input_tokens", 0)
        or 0
    )
    completion_tokens = int(
        _get_value(usage, "completion_tokens", None)
        or _get_value(usage, "output_tokens", 0)
        or 0
    )
    total_tokens = int(_get_value(usage, "total_tokens", 0) or 0)
    if total_tokens == 0:
        total_tokens = prompt_tokens + completion_tokens
    # 兼容网关扁平字段与 DeepSeek/OpenAI 的嵌套 prompt_tokens_details。
    prompt_details = (
        _get_value(usage, "prompt_tokens_details", None)
        or _get_value(usage, "input_tokens_details", {})
    )
    flat_hit_tokens = _get_value(usage, "prompt_cache_hit_tokens", None)
    nested_hit_tokens = _get_value(prompt_details, "cached_tokens", None)
    cache_hit_tokens = int(flat_hit_tokens or nested_hit_tokens or 0)
    flat_miss_tokens = _get_value(usage, "prompt_cache_miss_tokens", None)
    if flat_miss_tokens is not None:
        cache_miss_tokens = int(flat_miss_tokens or 0)
    elif flat_hit_tokens is not None or nested_hit_tokens is not None:
        cache_miss_tokens = max(prompt_tokens - cache_hit_tokens, 0)
    else:
        cache_miss_tokens = 0
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cache_hit_tokens": cache_hit_tokens,
        "cache_miss_tokens": cache_miss_tokens,
        "available": usage is not None,
    }


def summarize_params(tool_name: str, params: Any) -> str:
    if not isinstance(params, dict):
        return f"type={type(params).__name__}"

    parts: list[str] = []
    keys = sorted(str(key) for key in params.keys())
    if keys:
        suffix = "]" if len(keys) <= 8 else ", ...]"
        parts.append("keys=[" + ", ".join(keys[:8]) + suffix)

    for key, value in params.items():
        key_text = str(key)
        lowered = key_text.lower()
        if "sql" in lowered and isinstance(value, str):
            digest = hashlib.sha256(value.encode("utf-8", errors="ignore")).hexdigest()[:10]
            parts.append(f"{key_text}_len={len(value)}")
            parts.append(f"{key_text}_sha256={digest}")
        elif isinstance(value, list):
            parts.append(f"{key_text}_count={len(value)}")
        elif isinstance(value, dict):
            parts.append(f"{key_text}_keys={len(value)}")
        elif isinstance(value, bool):
            parts.append(f"{key_text}={str(value).lower()}")
        elif value is None:
            parts.append(f"{key_text}=null")
        else:
            parts.append(f"{key_text}_type={type(value).__name__}")

    if not parts:
        return f"tool={tool_name}, empty_params=true"
    return ", ".join(parts[:12])


def result_summary(result: Any) -> str:
    if isinstance(result, dict):
        keys = sorted(str(key) for key in result.keys())[:8]
        parts = ["keys=[" + ", ".join(keys) + "]"]
        for key, value in result.items():
            if isinstance(value, list):
                parts.append(f"{key}_count={len(value)}")
            elif isinstance(value, dict):
                parts.append(f"{key}_keys={len(value)}")
        return ", ".join(parts[:8])
    if isinstance(result, list):
        return f"list_count={len(result)}"
    return f"type={type(result).__name__}"


def trace_log(logger: Any, level: str, request_id: str, message: str) -> None:
    getattr(logger, level)(f"[{request_id or 'no-trace'}] {message}")


class TraceWriter:
    def __init__(self, path: pathlib.Path | None = None) -> None:
        self._path = path
        self._lock = threading.Lock()

    def write(self, event: dict) -> None:
        if not _trace_enabled():
            return
        path = self._path or _trace_log_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(event, ensure_ascii=False, default=str)
            with self._lock:
                with open(path, "a", encoding="utf-8") as file:
                    file.write(line + "\n")
        except Exception:
            return


TRACE_WRITER = TraceWriter()


class TraceContext:
    def __init__(
        self,
        request_id: str,
        session_id: str,
        message: str,
        model: str,
        writer: TraceWriter | None = None,
    ) -> None:
        self.request_id = request_id
        self.session_id = session_id
        self.message = message
        self.model = model
        self.start_time = time.time()
        self.timeline: list[dict] = []
        self.llm_turns: list[dict] = []
        self.tool_steps: list[dict] = []
        self.llm_calls = 0
        self.tool_calls = 0
        self.error_count = 0
        self.turns = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_tokens = 0
        self.total_cache_hit_tokens = 0
        self.total_cache_miss_tokens = 0
        self.total_llm_ms = 0
        self.total_tools_ms = 0
        self.estimated_cost_usd = 0.0
        self.cache_kind = ""
        self.semantic_cache_similarity: float | None = None
        self.semantic_cache_direct = False
        self.budget_status = "ok"
        self.budget_total_tokens = 0
        self.budget_limits: dict[str, int] = {}
        self.fallback_activated = False
        self.fallback_attempts: list[dict] = []
        self.writer = writer or TRACE_WRITER

    def _offset_ms(self) -> int:
        return int((time.time() - self.start_time) * 1000)

    def _base_event(self, event: str) -> dict:
        return {
            "ts": _utc_now(),
            "level": "INFO",
            "event": event,
            "request_id": self.request_id,
            "session_id": self.session_id,
        }

    def _write(self, event: dict) -> None:
        self.writer.write(event)

    def record_user_input(self) -> None:
        event = self._base_event("user_input")
        if _include_message_preview():
            event["message_preview"] = _preview_text(self.message)
        self.timeline.append({"offset_ms": self._offset_ms(), "event": "user_input"})
        self._write(event)

    def record_llm(
        self,
        turn: int,
        model: str,
        duration_ms: int,
        tool_calls: list[str],
        usage: dict,
        finish_reason: str,
    ) -> None:
        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        completion_tokens = int(usage.get("completion_tokens", 0) or 0)
        total_tokens = int(usage.get("total_tokens", 0) or 0)
        cache_hit_tokens = int(usage.get("cache_hit_tokens", 0) or 0)
        cache_miss_tokens = int(usage.get("cache_miss_tokens", 0) or 0)
        cost = estimate_cost(prompt_tokens, completion_tokens, cache_hit_tokens, model=model)

        self.turns = max(self.turns, turn)
        self.llm_calls += 1
        self.total_llm_ms += duration_ms
        self.total_prompt_tokens += prompt_tokens
        self.total_completion_tokens += completion_tokens
        self.total_tokens += total_tokens
        self.total_cache_hit_tokens += cache_hit_tokens
        self.total_cache_miss_tokens += cache_miss_tokens
        self.estimated_cost_usd = round(self.estimated_cost_usd + cost, 6)
        self.llm_turns.append({
            "turn": turn, "model": model, "duration_ms": duration_ms,
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
            "total_tokens": total_tokens, "cache_hit_tokens": cache_hit_tokens,
            "tools_requested": list(tool_calls),
        })

        self.timeline.append({
            "offset_ms": self._offset_ms(),
            "event": "llm_call",
            "turn": turn,
            "tools": tool_calls,
            "duration_ms": duration_ms,
        })
        self._write({
            **self._base_event("llm_call"),
            "turn": turn,
            "model": model,
            "duration_ms": duration_ms,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "cache_hit_tokens": cache_hit_tokens,
            "cache_miss_tokens": cache_miss_tokens,
            "estimated_cost_usd": cost,
            "tool_calls": tool_calls,
            "finish_reason": finish_reason,
            "usage_available": bool(usage.get("available", False)),
        })

    def record_answer_stream(self, duration_ms: int) -> None:
        self.llm_calls += 1
        self.total_llm_ms += duration_ms
        self.timeline.append({
            "offset_ms": self._offset_ms(),
            "event": "answer_stream",
            "duration_ms": duration_ms,
        })
        self._write({
            **self._base_event("answer_stream"),
            "model": self.model,
            "duration_ms": duration_ms,
        })

    def record_tool(
        self,
        turn: int,
        tool: str,
        params: dict,
        success: bool,
        duration_ms: int,
        error_msg: str | None = None,
        error_code: str | None = None,
        tool_call_id: str | None = None,
    ) -> None:
        self.tool_calls += 1
        self.total_tools_ms += duration_ms
        if not success:
            self.error_count += 1
        self.tool_steps.append({
            "tool_call_id": tool_call_id,
            "turn": turn, "tool": tool, "success": success,
            "duration_ms": duration_ms, "error_code": error_code or "",
        })

        self.timeline.append({
            "offset_ms": self._offset_ms(),
            "event": "tool_execute",
            "turn": turn,
            "tool": tool,
            "duration_ms": duration_ms,
            "success": success,
            **({"error_code": error_code} if error_code else {}),
        })
        self._write({
            **self._base_event("tool_execute"),
            "turn": turn,
            "tool": tool,
            "params_summary": summarize_params(tool, params),
            "tool_call_id": tool_call_id,
            "entities": params.get("entities") if tool == "semantic_retrieval" else None,
            "success": success,
            "duration_ms": duration_ms,
            "error_code": error_code,
            "error_msg": error_msg,
        })

    def record_write_denied(
        self,
        turn: int,
        tool: str,
        object_type_name: str | None,
        action_type: str | None,
        updatable_fields: list | None,
        message: str | None = None,
    ) -> None:
        """写能力门卫拒绝：单独事件，与 tool_execute（发现/执行）可区分。"""
        self.timeline.append({
            "offset_ms": self._offset_ms(),
            "event": "write_denied",
            "turn": turn,
            "tool": tool,
            "object_type_name": object_type_name,
            "action_type": action_type,
        })
        self._write({
            **self._base_event("write_denied"),
            "turn": turn,
            "tool": tool,
            "object_type_name": object_type_name,
            "action_type": action_type,
            "updatable_fields": updatable_fields or [],
            "message": _preview_text(message or "", 300),
        })

    def record_error(self, error: Exception | str) -> None:
        if isinstance(error, AgentError):
            message = str(error)
            code = error.code
            detail = error.detail
        else:
            message = str(error)
            code = "UNKNOWN"
            detail = {}

        self.error_count += 1
        self.timeline.append({
            "offset_ms": self._offset_ms(),
            "event": "error",
            "code": code,
            "message": _preview_text(message, 160),
        })
        self._write({
            **self._base_event("error"),
            "code": code,
            "detail": detail,
            "message": _preview_text(message, 500),
        })

    def record_cache_hit(self, kind: str, similarity: float | None = None, direct: bool = False) -> None:
        self.cache_kind = kind
        self.semantic_cache_similarity = similarity
        self.semantic_cache_direct = direct
        payload = {
            "offset_ms": self._offset_ms(),
            "event": "cache_hit",
            "kind": kind,
            "direct": direct,
        }
        if similarity is not None:
            payload["similarity"] = similarity
        self.timeline.append(payload)
        self._write({**self._base_event("cache_hit"), **payload})

    def record_budget(self, status: str, total_tokens: int, limits: dict[str, int]) -> None:
        self.budget_status = status
        self.budget_total_tokens = total_tokens
        self.budget_limits = limits
        self._write({
            **self._base_event("budget"),
            "status": status,
            "total_tokens": total_tokens,
            "limits": limits,
        })

    def record_model_fallback(self, attempts: list[dict]) -> None:
        if not attempts or not any(item.get("status") == "failed" for item in attempts):
            return
        self.fallback_activated = any(
            item.get("index", 0) > 0 and item.get("status") == "success"
            for item in attempts
        )
        self.fallback_attempts = attempts
        self.timeline.append({
            "offset_ms": self._offset_ms(),
            "event": "model_fallback",
            "fallback_activated": self.fallback_activated,
        })
        self._write({
            **self._base_event("model_fallback"),
            "fallback_activated": self.fallback_activated,
            "attempts": attempts,
        })

    def build_summary(self, status: str, cache_hit: bool = False, answer_preview: str = "") -> dict:
        total_ms = self._offset_ms()
        summary = {
            "type": "request_summary",
            "event": "request_summary",
            "request_id": self.request_id,
            "session_id": self.session_id,
            "status": status,
            "model_used": self.model,
            "total_duration_ms": total_ms,
            "total_ms": total_ms,
            "llm_ms": self.total_llm_ms,
            "tools_ms": self.total_tools_ms,
            "turns": self.turns,
            "llm_calls": self.llm_calls,
            "tool_calls": self.tool_calls,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_tokens": self.total_tokens,
            "cache_hit_tokens": self.total_cache_hit_tokens,
            "cache_miss_tokens": self.total_cache_miss_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "cache_hit": cache_hit,
            "cache_kind": self.cache_kind,
            "semantic_cache_similarity": self.semantic_cache_similarity,
            "semantic_cache_direct": self.semantic_cache_direct,
            "budget_status": self.budget_status,
            "budget_total_tokens": self.budget_total_tokens,
            "budget_limits": self.budget_limits,
            "fallback_activated": self.fallback_activated,
            "fallback_attempts": self.fallback_attempts,
            "error_count": self.error_count,
            "timeline": self.timeline,
            "llm_turns": self.llm_turns,
            "tool_steps": self.tool_steps,
        }
        if _include_message_preview():
            summary["message_preview"] = _preview_text(self.message)
        if answer_preview:
            summary["answer_preview"] = _preview_text(answer_preview)
        return summary

    def write_summary(self, summary: dict) -> None:
        self._write({
            **self._base_event("request_summary"),
            **summary,
        })
