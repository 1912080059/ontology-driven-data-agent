"""Opt-in exact-question plans verified offline against gold result sets."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from core.storage.cache import INTENT_READ, classify_intent

ROOT = Path(__file__).parents[2]
ONTOLOGY = ROOT / "ontology_backend" / "SupplyChain（供应链）.json"


def schema_digest() -> str:
    return hashlib.sha256(ONTOLOGY.read_bytes()).hexdigest()


def config() -> dict:
    from config.llm_config import get_llm_config
    cfg = get_llm_config().get("verified_plans") or {}
    enabled = os.getenv("VERIFIED_PLANS_ENABLED", cfg.get("enabled", False))
    if isinstance(enabled, str):
        enabled = enabled.strip().lower() in {"1", "true", "yes", "on"}
    raw = os.getenv("VERIFIED_PLANS_FILE") or cfg.get("catalog_file", "logs/verified_plans.jsonl")
    path = Path(raw)
    return {"enabled": bool(enabled), "path": path if path.is_absolute() else ROOT / path}


def find_plan(question: str) -> dict | None:
    cfg = config()
    if not cfg["enabled"] or classify_intent(question) != INTENT_READ:
        return None
    path = cfg["path"]
    if not path.is_file():
        return None
    signature = schema_digest()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            plan = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (plan.get("question") == question and plan.get("schema_digest") == signature
                and plan.get("verified") is True):
            return plan
    return None
