"""Read-only live comparison; clones session history without saving over it.

Run from the repository root with the backend running. This calls the configured
model twice and writes token/row-count observations, never business mutations.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.agent.loop import AgentLoop
from config.redis_config import create_redis_client
from core.storage.session_store import SessionStore


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--session-id", default="80b24a31-87ac-421e-98b6-bb9ec5b7e06c")
    parser.add_argument("--output", default="logs/token_optimization_validation.json")
    args = parser.parse_args()
    agent = AgentLoop()
    snapshot = SessionStore(create_redis_client()).load(args.session_id)
    if snapshot:
        agent.messages = deepcopy(snapshot["messages"])
        agent.messages[0] = {"role": "system", "content": agent._system_prompt}
        agent.memory._summary = snapshot.get("summary", "")
        agent.load_runtime_meta(snapshot.get("meta"))
    report = {"baseline_request": "req_2a043ea33e44", "baseline_tokens": 149529,
              "baseline_ms": 98665, "cloned_history": bool(snapshot), "runs": []}
    for question in ("查询张伟所在企业的销售订单", "继续查"):
        events = []
        request_id = "opt_" + uuid.uuid4().hex[:12]
        answer = agent.run(question, event_callback=events.append, request_id=request_id,
                           session_id="optimization-validation")
        summary = next(e for e in reversed(events) if e["type"] == "request_summary")
        tables = [e["table"] for e in events if e["type"] == "query_result"]
        run = {"question": question, "request_id": request_id, "answer": answer,
               "summary": summary, "table_row_counts": [len(t["rows"]) for t in tables],
               "decisions": [e["decisions"] for e in events if e["type"] == "llm_thinking"]}
        report["runs"].append(run)
        Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"question": question, "tokens": summary["total_tokens"],
                          "ms": summary["total_ms"], "llm_calls": summary["llm_calls"],
                          "row_counts": run["table_row_counts"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
