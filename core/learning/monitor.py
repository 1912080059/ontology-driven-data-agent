"""Small, privacy-conscious request telemetry for experience injection."""
from __future__ import annotations

import json
import os
import pathlib
import threading
from datetime import datetime, timezone

_ROOT = pathlib.Path(__file__).parents[2]
_LOCK = threading.Lock()
_MAX_BYTES = 5 * 1024 * 1024


def monitor_path() -> pathlib.Path:
    raw = os.getenv("EXPERIENCE_MONITOR_FILE", "logs/experience_monitor.jsonl")
    path = pathlib.Path(raw)
    return path if path.is_absolute() else _ROOT / path


def record_request(summary: dict) -> None:
    """Record operational signals only. A successful run is not a correctness label."""
    if os.getenv("EXPERIENCE_MONITOR_ENABLED", "true").lower() in {"0", "false", "off", "no"}:
        return
    if str(summary.get("session_id", "")).startswith("eval::"):
        return
    event = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "status": summary.get("status"),
        "experience_ids": list(summary.get("experience_ids") or []),
        "llm_calls": summary.get("llm_calls", 0),
        "tool_calls": summary.get("tool_calls", 0),
        "error_count": summary.get("error_count", 0),
        "total_ms": summary.get("total_ms", 0),
        "total_tokens": summary.get("total_tokens", 0),
        "estimated_cost_usd": summary.get("estimated_cost_usd", 0),
        "correctness": "unknown",
    }
    path = monitor_path()
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size >= _MAX_BYTES:
            rotated = path.with_suffix(path.suffix + ".1")
            os.replace(path, rotated)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def summarize(path: pathlib.Path | None = None) -> dict:
    path = path or monitor_path()
    events = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    groups = {}
    for event in events:
        key = "injected" if event.get("experience_ids") else "uninjected"
        group = groups.setdefault(key, {"requests": 0, "errors": 0, "tool_calls": 0, "tokens": 0, "total_ms": 0})
        group["requests"] += 1
        group["errors"] += int(event.get("status") == "error" or (event.get("error_count") or 0) > 0)
        for field in ("tool_calls", "tokens", "total_ms"):
            source = "total_tokens" if field == "tokens" else field
            group[field] += int(event.get(source) or 0)
    return {"total": len(events), "groups": groups, "correctness": "unknown; use labeled evaluation"}
