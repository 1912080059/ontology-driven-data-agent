"""Read-only schema, row-count, and ontology relationship audit."""
import argparse
import json
import re
import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology_backend"))
from db_config import get_db_config  # noqa: E402
from ensure_relation_indexes import index_plan  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.database):
        raise ValueError("Invalid database identifier")
    ontology = json.loads((ROOT / "ontology_backend" / "SupplyChain（供应链）.json").read_text(encoding="utf-8"))
    objects = {obj["id"]: obj for obj in ontology["object_types"]}
    expected = {obj["data_source"]["name"] for obj in objects.values()}
    conn = pymysql.connect(**{**get_db_config(), "database": args.database}, charset="utf8mb4")
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema=%s", (args.database,))
            actual = {row[0] for row in cur.fetchall()}
            missing = sorted(expected - actual)
            print(f"database={args.database} tables={len(expected - set(missing))}/{len(expected)} missing={missing}")
            rows = {}
            for table in sorted(expected & actual):
                cur.execute(f"SELECT COUNT(*) FROM `{table}`")
                rows[table] = cur.fetchone()[0]
            print(f"rows={sum(rows.values())} empty_tables={[table for table, n in rows.items() if not n]}")

            plan, skipped = index_plan(ontology)
            cur.execute("SELECT table_name,column_name FROM information_schema.statistics WHERE table_schema=%s", (args.database,))
            indexed = set(cur.fetchall())
            missing_indexes = [(table, field) for table, field in plan if table in actual and (table, field) not in indexed]
            print(f"join_indexes={len(plan)-len(missing_indexes)}/{len(plan)} missing={len(missing_indexes)}")
            cur.execute("SELECT COUNT(*) FROM information_schema.referential_constraints WHERE constraint_schema=%s", (args.database,))
            print(f"physical_foreign_key_constraints={cur.fetchone()[0]}")

            checked = 0
            orphan_relations = []
            non_key_mappings = []
            for relation in ontology["relation_types"]:
                rule = relation["mapping_rules"][0]
                source = objects[relation["source_object_type_id"]]["data_source"]["name"]
                target = objects[relation["target_object_type_id"]]["data_source"]["name"]
                source_field = rule["source_property"]["name"]
                target_field = rule["target_property"]["name"]
                if source_field.endswith("_id") and target_field == "id":
                    child, field, parent = source, source_field, target
                elif target_field.endswith("_id") and source_field == "id":
                    child, field, parent = target, target_field, source
                else:
                    non_key_mappings.append((relation["id"], source_field, target_field))
                    continue
                if child not in actual or parent not in actual:
                    continue
                cur.execute(
                    f"SELECT COUNT(*) FROM `{child}` c LEFT JOIN `{parent}` p ON c.`{field}`=p.`id` "
                    f"WHERE c.`{field}` IS NOT NULL AND p.`id` IS NULL"
                )
                count = cur.fetchone()[0]
                checked += 1
                if count:
                    orphan_relations.append((relation["id"], child, field, parent, count))
            print(f"logical_reference_relations_checked={checked} orphan_relations={orphan_relations}")
            print(f"non_key_mappings={non_key_mappings}")
            print(f"unindexed_or_non_joinable_mappings={skipped}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
