# -*- coding: utf-8 -*-
"""数据指纹：记录 `yuyi` 库各表行数与列值校验和，用于检测评测数据漂移。

用法（项目根目录）：
    python -m benchmark.fingerprint --write     # 生成/刷新 data_fingerprint.json
    python -m benchmark.fingerprint --check     # 与已记录指纹比对，漂移则非零退出
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "ontology_backend"))
from db_config import get_db_config  # noqa: E402
from seed_clock import describe as describe_seed  # noqa: E402

ONTOLOGY_PATH = ROOT / "ontology_backend" / "SupplyChain（供应链）.json"
FINGERPRINT_PATH = Path(__file__).resolve().with_name("data_fingerprint.json")


def _canonical(value: Any) -> str:
    """把单元格值序列化成跨驱动稳定的字符串。

    NULL 与空串必须可区分，否则指纹会把两种数据状态混为一谈。
    """
    if value is None:
        return "\x00NULL"
    if isinstance(value, Decimal):
        return f"D:{value.normalize():f}"
    if isinstance(value, bool):
        return f"B:{int(value)}"
    if isinstance(value, datetime):
        return f"T:{value.isoformat(sep=' ')}"
    if isinstance(value, date):
        return f"D:{value.isoformat()}"
    if isinstance(value, (bytes, bytearray)):
        return "X:" + bytes(value).hex()
    return f"S:{value}"


def ontology_tables() -> list[str]:
    data = json.loads(ONTOLOGY_PATH.read_text(encoding="utf-8"))
    return sorted({obj["data_source"]["name"] for obj in data["object_types"]})


def _table_columns(cursor, table: str) -> list[str]:
    cursor.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND table_name = %s ORDER BY ordinal_position",
        (table,),
    )
    return [row[0] for row in cursor.fetchall()]


def _table_fingerprint(cursor, table: str) -> dict[str, Any]:
    columns = _table_columns(cursor, table)
    if not columns:
        return {"exists": False, "rows": 0, "columns": [], "checksum": ""}

    column_sql = ", ".join(f"`{c}`" for c in columns)
    cursor.execute(f"SELECT {column_sql} FROM `{table}`")
    # 行序由 MySQL 决定，先按行摘要排序再汇总，使指纹与物理行序无关
    row_digests = sorted(
        hashlib.sha256("\x1f".join(_canonical(v) for v in row).encode("utf-8")).hexdigest()
        for row in cursor.fetchall()
    )
    digest = hashlib.sha256("\n".join(row_digests).encode("utf-8")).hexdigest()
    return {"exists": True, "rows": len(row_digests), "columns": columns, "checksum": digest}


def compute_fingerprint() -> dict[str, Any]:
    cfg = get_db_config()
    connection = pymysql.connect(**cfg, charset="utf8mb4")
    try:
        cursor = connection.cursor()
        tables = {table: _table_fingerprint(cursor, table) for table in ontology_tables()}
    finally:
        connection.close()

    overall = hashlib.sha256(
        "\n".join(f"{name}:{info['rows']}:{info['checksum']}" for name, info in sorted(tables.items())).encode("utf-8")
    ).hexdigest()

    return {
        "generated_at": datetime.now().replace(microsecond=0).isoformat(),
        "database": cfg["database"],
        "seed": describe_seed(),
        "table_count": len(tables),
        "empty_tables": sorted(name for name, info in tables.items() if info["rows"] == 0),
        "missing_tables": sorted(name for name, info in tables.items() if not info["exists"]),
        "overall_checksum": overall,
        "tables": tables,
    }


def load_fingerprint(path: Path = FINGERPRINT_PATH) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write_fingerprint(fingerprint: dict[str, Any], path: Path = FINGERPRINT_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fingerprint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def compare(actual: dict[str, Any], recorded: dict[str, Any] | None) -> dict[str, Any]:
    """比对当前指纹与记录指纹，返回漂移明细。"""
    if not recorded:
        return {"match": False, "reason": "no_recorded_fingerprint", "changed_tables": [], "drift": True}

    changed = []
    recorded_tables = recorded.get("tables", {})
    actual_tables = actual.get("tables", {})
    for name in sorted(set(recorded_tables) | set(actual_tables)):
        before = recorded_tables.get(name) or {}
        after = actual_tables.get(name) or {}
        if before.get("checksum") != after.get("checksum") or before.get("rows") != after.get("rows"):
            changed.append(
                {
                    "table": name,
                    "recorded_rows": before.get("rows"),
                    "actual_rows": after.get("rows"),
                }
            )

    match = actual.get("overall_checksum") == recorded.get("overall_checksum")
    return {
        "match": match,
        "drift": not match,
        "reason": "" if match else "checksum_mismatch",
        "recorded_checksum": recorded.get("overall_checksum"),
        "actual_checksum": actual.get("overall_checksum"),
        "changed_tables": changed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成或校验评测数据指纹")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="生成并覆盖 data_fingerprint.json")
    group.add_argument("--check", action="store_true", help="与已记录指纹比对")
    args = parser.parse_args()

    actual = compute_fingerprint()

    if args.write:
        write_fingerprint(actual)
        print(f"已写入 {FINGERPRINT_PATH}")
        print(f"表数={actual['table_count']} 空表={len(actual['empty_tables'])} 校验和={actual['overall_checksum'][:16]}")
        if actual["empty_tables"]:
            print("空表清单：" + "、".join(actual["empty_tables"]))
        return 0

    result = compare(actual, load_fingerprint())
    if result["match"]:
        print(f"指纹一致：{result['actual_checksum'][:16]}")
        return 0
    print(f"指纹漂移：recorded={result['recorded_checksum']} actual={result['actual_checksum']}")
    for item in result["changed_tables"]:
        print(f"  {item['table']}: {item['recorded_rows']} -> {item['actual_rows']}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
