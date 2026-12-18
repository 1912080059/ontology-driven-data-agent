from __future__ import annotations

from typing import Any


class AgentError(Exception):
    """Base class for request-level Agent errors."""

    def __init__(self, message: str, code: str = "INTERNAL", detail: dict[str, Any] | None = None):
        self.code = code
        self.detail = detail or {}
        super().__init__(message)

    def to_event(self, hint: str = "") -> dict[str, Any]:
        event: dict[str, Any] = {
            "type": "error",
            "code": self.code,
            "message": str(self),
            "detail": self.detail,
        }
        if hint:
            event["hint"] = hint
        return event


class LLMError(AgentError):
    """LLM request failure: timeout, auth, rate limit, unavailable model, etc."""

    def __init__(self, message: str, code: str = "LLM_ERROR", detail: dict[str, Any] | None = None):
        super().__init__(message, code=code, detail=detail)


class ConfigError(AgentError):
    """Configuration error: missing key, invalid provider, malformed config."""

    def __init__(self, message: str, key: str = "", code: str = "CONFIG_ERROR", detail: dict[str, Any] | None = None):
        payload = dict(detail or {})
        if key:
            payload["config_key"] = key
        super().__init__(message, code=code, detail=payload)


class BudgetError(AgentError):
    """Session token budget has blocked the request."""

    def __init__(self, message: str, detail: dict[str, Any] | None = None):
        super().__init__(message, code="BUDGET_EXCEEDED", detail=detail)


def _status_code(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None)
    if status is None:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def classify_llm_exception(exc: Exception, model: str = "") -> LLMError:
    """Map provider SDK/network exceptions to stable LLM error codes."""
    if isinstance(exc, LLMError):
        return exc
    if isinstance(exc, AgentError):
        return LLMError(str(exc), code=exc.code, detail=exc.detail)

    status = _status_code(exc)
    message = str(exc)
    lowered = message.lower()
    detail: dict[str, Any] = {"exception_type": type(exc).__name__}
    if model:
        detail["model"] = model
    if status is not None:
        detail["status_code"] = status

    name = type(exc).__name__.lower()
    if status in {408, 504} or "timeout" in lowered or "timeout" in name:
        return LLMError(message or "LLM 请求超时", code="LLM_TIMEOUT", detail=detail)
    if status in {401, 403} or "unauthorized" in lowered or "api key" in lowered or "authentication" in lowered:
        return LLMError(message or "LLM 认证失败", code="LLM_AUTH", detail=detail)
    if status == 429 or "rate limit" in lowered or "too many requests" in lowered:
        return LLMError(message or "LLM 触发限流", code="LLM_RATE_LIMIT", detail=detail)
    if status == 404 or "model" in lowered and ("not found" in lowered or "unavailable" in lowered):
        return LLMError(message or "LLM 模型不可用", code="LLM_MODEL_UNAVAILABLE", detail=detail)
    if status == 400 or "bad request" in lowered or "invalid request" in lowered:
        return LLMError(message or "LLM 请求参数错误", code="LLM_BAD_REQUEST", detail=detail)
    if status is not None and status >= 500:
        return LLMError(message or "LLM 服务端错误", code="LLM_SERVER_ERROR", detail=detail)
    return LLMError(message or "LLM 调用失败", code="LLM_ERROR", detail=detail)
