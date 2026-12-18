"""Paired live-Agent comparison for exact-question verified plans."""
from __future__ import annotations

import argparse
import json
import os
import urllib.request
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from benchmark.cases import load_cases
from benchmark.experience_eval import run_case


def run_pair(case, catalog: str) -> dict:
    overrides = {
        "VERIFIED_PLANS_FILE": catalog,
        "EXPERIENCE_MONITOR_ENABLED": "false",
        "EXPERIENCE_STORE_FILE": str(Path("benchmark/reports/compare_empty_experience.jsonl").resolve()),
    }
    previous = {key: os.environ.get(key) for key in (*overrides, "VERIFIED_PLANS_ENABLED")}
    try:
        os.environ.update(overrides)
        os.environ["VERIFIED_PLANS_ENABLED"] = "false"
        baseline = run_case(case, False)
        os.environ["VERIFIED_PLANS_ENABLED"] = "true"
        planned = run_case(case, False)
        return {"case_id": case.id, "question": case.question,
                "baseline": baseline, "planned": planned,
                "hit": planned.get("status") == "cache_hit" and planned.get("llm_calls") == 0
                       and planned.get("tool_calls") == 1}
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    catalog = args.catalog.resolve()
    plans = [json.loads(line) for line in catalog.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = {case.id: case for case in load_cases()}
    selected = [cases[plan["case_id"]] for plan in plans]
    with urllib.request.urlopen("http://127.0.0.1:8000/ontology/openapi.json", timeout=5) as response:
        if response.status != 200:
            parser.error("ontology backend health check failed")
    rows = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_pair, case, str(catalog)): case for case in selected}
        for future in as_completed(futures):
            row = future.result()
            rows.append(row)
            args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"{row['case_id']}: {row['baseline']['pass']} -> {row['planned']['pass']} "
                  f"hit={row['hit']} ms={row['baseline']['total_ms']}->{row['planned']['total_ms']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
