"""Preview or add indexes for ontology join columns without rebuilding tables."""
import argparse
import json
import re
import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology_backend"))
from db_config import get_db_config  # noqa: E402


def index_plan(ontology):
    objects = {obj["id"]: obj for obj in ontology["object_types"]}
    planned = set()
    skipped = []
    for relation in ontology["relation_types"]:
        for rule in relation.get("mapping_rules", []):
            for end in ("source", "target"):
                obj = objects[relation[f"{end}_object_type_id"]]
                field = rule[f"{end}_property"]["name"]
                props = {p["name"]: p for p in obj["data_properties"]}
                if field == "id":
                    continue
                if field not in props:
                    skipped.append((relation["id"], field, "missing property"))
                    continue
                if props[field]["type"] == "text":
                    skipped.append((relation["id"], field, "text field"))
                    continue
                planned.add((obj["data_source"]["name"], field))
    return sorted(planned), skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--apply", action="store_true", help="Add missing indexes")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.database):
        raise ValueError("Invalid database identifier")
    ontology = json.loads((ROOT / "ontology_backend" / "SupplyChain（供应链）.json").read_text(encoding="utf-8"))
    plan, skipped = index_plan(ontology)
    cfg = {**get_db_config(), "database": args.database}
    conn = pymysql.connect(**cfg, charset="utf8mb4", autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT table_name,column_name FROM information_schema.statistics WHERE table_schema=%s", (args.database,))
            indexed = set(cur.fetchall())
            missing = [(table, field) for table, field in plan if (table, field) not in indexed]
            print(f"database={args.database} planned={len(plan)} missing={len(missing)} skipped={len(skipped)} apply={args.apply}")
            for table, field in missing:
                name = f"idx_{field}"
                if len(name) > 64:
                    name = name[:64]
                print(f"{table}.{field}")
                if args.apply:
                    cur.execute(f"ALTER TABLE `{table}` ADD INDEX `{name}` (`{field}`)")
            for relation_id, field, reason in skipped:
                print(f"SKIP {relation_id} {field}: {reason}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
