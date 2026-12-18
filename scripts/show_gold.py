# -*- coding: utf-8 -*-
"""列出 gold 快照概要，供人工复核。"""
import json
import pathlib
import sys

GOLD = pathlib.Path(__file__).resolve().parents[1] / "benchmark" / "gold_results"

for path in sorted(GOLD.glob("*.json")):
    if path.name.startswith("_"):
        continue
    payload = json.loads(path.read_text(encoding="utf-8"))
    preview = json.dumps(payload["rows"][:4], ensure_ascii=False)
    print(f'{payload["case_id"]:22s} rows={payload["row_count"]:<3} cols={payload["columns"]}')
    print(f'    {preview}')
