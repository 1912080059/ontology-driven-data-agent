# -*- coding: utf-8 -*-
"""基于本体关系为 80 张供应链实体表生成可关联的合成数据。"""
import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import pymysql


ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY_PATH = ROOT / "ontology_backend" / "SupplyChain（供应链）.json"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "ontology_backend"))
from db_config import get_db_config  # noqa: E402
from seed_clock import apply_seed, resolve_anchor_date, resolve_anchor_datetime  # noqa: E402


SEED = apply_seed()
ANCHOR_DATE = resolve_anchor_date()
ANCHOR_DATETIME = resolve_anchor_datetime()


STATUS_VALUES = ["草拟", "执行中", "已完成", "待复核", "异常"]
PRIORITY_VALUES = ["低", "中", "高", "紧急"]
LEVEL_VALUES = ["低", "中", "高", "重大"]
TYPE_VALUES = ["标准", "计划", "生产", "采购", "质量"]


def parse_args():
    parser = argparse.ArgumentParser(description="生成关系一致的供应链合成数据")
    parser.add_argument("--rows-per-table", type=int, default=20, help="每张实体表的合成行数")
    parser.add_argument("--database", default="yuyi_synth", help="目标库；合成数据默认写入独立库，避免污染评测用的种子库 yuyi")
    parser.add_argument("--dry-run", action="store_true", help="只验证生成计划，不写数据库")
    return parser.parse_args()


def synthetic_id(table, index):
    return f"syn_{table}_{index:04d}"


def load_ontology():
    return json.loads(ONTOLOGY_PATH.read_text(encoding="utf-8"))


def existing_ids(cursor, table):
    cursor.execute(f"SELECT `id` FROM `{table}`")
    return [str(row[0]) for row in cursor.fetchall()]


def build_id_pools(cursor, objects, rows_per_table):
    pools = {}
    for obj in objects:
        table = obj["data_source"]["name"]
        current = existing_ids(cursor, table) if cursor is not None else []
        generated = [synthetic_id(table, index) for index in range(1, rows_per_table + 1)]
        pools[obj["id"]] = list(dict.fromkeys(current + generated))
    return pools


def build_foreign_key_pools(ontology, id_pools):
    objects = {obj["id"]: obj for obj in ontology["object_types"]}
    candidates = defaultdict(list)
    for relation in ontology["relation_types"]:
        rule = relation["mapping_rules"][0]
        source_field = rule["source_property"]["name"]
        target_field = rule["target_property"]["name"]
        source_id = relation["source_object_type_id"]
        target_id = relation["target_object_type_id"]

        if source_field != "id" and target_field == "id":
            candidates[(source_id, source_field)].append((target_id, id_pools[target_id]))
        if target_field != "id" and source_field == "id":
            candidates[(target_id, target_field)].append((source_id, id_pools[source_id]))

    pools = {}
    for key, options in candidates.items():
        field = key[1]
        expected_table = field[:-3] if field.endswith("_id") else ""
        exact = [values for object_id, values in options if objects[object_id]["data_source"]["name"] == expected_table]
        selected = exact or [values for _, values in options]
        pools[key] = list(dict.fromkeys(value for values in selected for value in values))
    return pools


def string_value(entity_name, field, index):
    lowered = field.lower()
    if field == "name":
        return f"{entity_name}样例{index:03d}"
    if "status" in lowered or lowered == "result":
        return STATUS_VALUES[(index - 1) % len(STATUS_VALUES)]
    if "priority" in lowered:
        return PRIORITY_VALUES[(index - 1) % len(PRIORITY_VALUES)]
    if "level" in lowered or "severity" in lowered or "criticality" in lowered:
        return LEVEL_VALUES[(index - 1) % len(LEVEL_VALUES)]
    if "type" in lowered or "category" in lowered:
        return TYPE_VALUES[(index - 1) % len(TYPE_VALUES)]
    if "email" in lowered:
        return f"synthetic{index:03d}@example.invalid"
    if "phone" in lowered:
        return f"000-{index:08d}"
    if "no" in lowered or "code" in lowered or field in {"period", "version"}:
        return f"SYN-{field.upper()}-{index:04d}"
    if "location" in lowered or field in {"origin", "destination", "zone"}:
        return ["深圳", "东莞", "上海", "北京", "武汉"][(index - 1) % 5]
    if "owner" in lowered or "operator" in lowered or "requester" in lowered or "inspector" in lowered:
        return f"合成用户{index:03d}"
    return f"{entity_name}-{field}-{index:03d}"


def numeric_value(field, index, integer=False):
    lowered = field.lower()
    if "probability" in lowered or "confidence" in lowered:
        value = 0.5 + (index % 10) * 0.04
    elif "rate" in lowered or "score" in lowered or "oee" in lowered:
        value = 60 + (index * 3) % 39
    elif any(token in lowered for token in ("amount", "cost", "price", "budget")):
        value = 1000 + index * 275
    elif any(token in lowered for token in ("quantity", "qty", "capacity", "stock")):
        value = 20 + index * 5
    elif "hours" in lowered:
        value = 2 + index % 48
    elif "days" in lowered or "sequence" in lowered or "count" in lowered:
        value = 1 + index % 30
    else:
        value = index * 10
    return int(value) if integer else round(float(value), 2)


def field_value(obj, prop, index, foreign_key_pools):
    field = prop["name"]
    if field == "id":
        return synthetic_id(obj["data_source"]["name"], index)

    options = foreign_key_pools.get((obj["id"], field))
    if options:
        return options[(index - 1) % len(options)]

    field_type = prop.get("type", "string")
    if field_type == "date":
        return ANCHOR_DATE + timedelta(days=index - 10)
    if field_type == "datetime":
        return ANCHOR_DATETIME + timedelta(hours=index - 10)
    if field_type == "integer":
        return numeric_value(field, index, integer=True)
    if field_type == "decimal":
        return numeric_value(field, index)
    if field_type == "text":
        return f"{obj['name']}合成说明第{index:03d}条，仅用于本地测试与演示。"
    return string_value(obj["name"], field, index)


def build_rows(obj, rows_per_table, foreign_key_pools):
    return [
        {
            prop["name"]: field_value(obj, prop, index, foreign_key_pools)
            for prop in obj["data_properties"]
        }
        for index in range(1, rows_per_table + 1)
    ]


def insert_rows(cursor, table, rows):
    if not rows:
        return 0
    columns = list(rows[0])
    column_sql = ", ".join(f"`{column}`" for column in columns)
    placeholders = ", ".join(["%s"] * len(columns))
    updates = ", ".join(
        f"`{column}`=VALUES(`{column}`)" for column in columns if column != "id"
    )
    sql = (
        f"INSERT INTO `{table}` ({column_sql}) VALUES ({placeholders}) "
        f"ON DUPLICATE KEY UPDATE {updates}"
    )
    cursor.executemany(sql, [[row[column] for column in columns] for row in rows])
    return len(rows)


def validate_tables(cursor, objects):
    cursor.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()")
    available = {row[0] for row in cursor.fetchall()}
    expected = {obj["data_source"]["name"] for obj in objects}
    missing = sorted(expected - available)
    if missing:
        raise RuntimeError(f"数据库缺少本体表，请先运行 seed_yuyi_db.py：{missing}")


def main():
    args = parse_args()
    if args.rows_per_table < 1:
        raise ValueError("--rows-per-table 必须大于 0")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.database):
        raise ValueError("数据库名只能包含英文字母、数字和下划线，且不能以数字开头")

    print(f"数据种子 seed={SEED} anchor_date={ANCHOR_DATE.isoformat()} target_db={args.database}")
    ontology = load_ontology()
    objects = ontology["object_types"]

    if args.dry_run:
        id_pools = build_id_pools(None, objects, args.rows_per_table)
        foreign_key_pools = build_foreign_key_pools(ontology, id_pools)
        planned = [(obj["data_source"]["name"], build_rows(obj, args.rows_per_table, foreign_key_pools)) for obj in objects]
        print(f"dry_run tables={len(planned)} rows={sum(len(rows) for _, rows in planned)} (offline; no database access)")
        return

    cfg = get_db_config()
    connection = pymysql.connect(**{**cfg, "database": args.database}, autocommit=False)
    cursor = connection.cursor()
    try:
        validate_tables(cursor, objects)
        id_pools = build_id_pools(cursor, objects, args.rows_per_table)
        foreign_key_pools = build_foreign_key_pools(ontology, id_pools)
        planned = []
        for obj in objects:
            table = obj["data_source"]["name"]
            rows = build_rows(obj, args.rows_per_table, foreign_key_pools)
            planned.append((table, rows))

        written = sum(insert_rows(cursor, table, rows) for table, rows in planned)
        connection.commit()
        print(f"generated tables={len(planned)} rows={written} rows_per_table={args.rows_per_table}")
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


if __name__ == "__main__":
    main()
