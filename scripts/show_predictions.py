# -*- coding: utf-8 -*-
"""打印 predictions.jsonl 的逐条判定明细，供人工复核。"""
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("report_dir", type=Path)
parser.add_argument("--pipeline", default=None)
parser.add_argument("--full-sql", action="store_true")
args = parser.parse_args()

for line in (args.report_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines():
    record = json.loads(line)
    if args.pipeline and record["pipeline"] != args.pipeline:
        continue
    print(f'\n=== {record["pipeline"]} / {record["case_id"]} ({record["kind"]}) ===')
    print(f'问句：{record["question"]}')
    for layer in ("L1", "L2", "L3", "L4"):
        info = record[layer]
        if not info.get("applicable"):
            print(f"  {layer}: n/a")
            continue
        extra = ""
        if layer == "L1":
            extra = f' 预测={info.get("predicted")} 漏={info.get("missing")} 多={info.get("spurious")}'
        if layer == "L2":
            extra = f' path={info.get("path")} role={info.get("role")}'
            iso = info.get("isolated") or {}
            extra += f'\n        隔离 path={iso.get("path")}'
        if layer in ("L3", "L4"):
            sql = info.get("sql", "")
            shown = sql if args.full_sql else sql[:220]
            extra = f' reason={(info.get("compare") or {}).get("reason")}\n        sql={shown}'
            iso = info.get("isolated") or {}
            if iso:
                iso_sql = iso.get("sql", "")
                extra += f'\n        隔离 pass={iso.get("pass")} sql={iso_sql if args.full_sql else iso_sql[:220]}'
        print(f'  {layer}: pass={info.get("pass")}{extra}')
    print(f'  错误类型={record["error_type"]} 最早出错层={record["earliest_failed_layer"]} 成本={record["cost"]}')
