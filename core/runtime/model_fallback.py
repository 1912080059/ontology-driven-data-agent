from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.runtime.exceptions import LLMError


@dataclass
class ModelAttempt:
    index: int
    provider: str
    model: str
    base_url: str
    status: str
    code: str = ""
    message: str = ""
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "duration_ms": self.duration_ms,
        }


def build_model_chain(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    primary_keys = ("provider", "api_mode", "base_url", "api_key", "model", "timeout", "verify_ssl", "azure_endpoint", "azure_api_version")
    primary = {key: cfg.get(key) for key in primary_keys if key in cfg}
    primary.setdefault("provider", "openai")
    primary.setdefault("timeout", 60)
    primary.setdefault("verify_ssl", True)

    chain = [primary]
    models_cfg = cfg.get("models") if isinstance(cfg.get("models"), dict) else {}
    for item in models_cfg.get("fallbacks") or []:
        if not isinstance(item, dict):
            continue
        merged = {**primary, **item}
        chain.append(merged)
    return chain


def should_fallback(error: LLMError, current_cfg: dict[str, Any], remaining_chain: list[dict[str, Any]]) -> bool:
    if not remaining_chain:
        return False
    if error.code in {"LLM_TIMEOUT", "LLM_RATE_LIMIT", "LLM_MODEL_UNAVAILABLE", "LLM_SERVER_ERROR", "LLM_ERROR"}:
        return True
    if error.code == "LLM_AUTH":
        current_key = str(current_cfg.get("api_key") or "")
        current_url = str(current_cfg.get("base_url") or "")
        return any(
            str(item.get("api_key") or "") != current_key
            or str(item.get("base_url") or "") != current_url
            for item in remaining_chain
        )
    return False
