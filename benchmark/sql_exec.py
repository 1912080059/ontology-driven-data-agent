# -*- coding: utf-8 -*-
"""评测用的只读 SQL 执行通道。

评测会执行 LLM 生成的 SQL，因此在触达数据库**之前**必须先过 SELECT-only 校验：
非查询语句直接判失败，连接都不建立。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pymysql
from core.runtime.sql_safety import NotSelectOnly, assert_select_only

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology_backend"))
from db_config import get_db_config  # noqa: E402

def run_query(sql: str, timeout_seconds: int = 30) -> dict[str, Any]:
    """执行只读查询，返回 {columns, rows}。调用方必须已过 assert_select_only。"""
    cfg = get_db_config()
    connection = pymysql.connect(**cfg, charset="utf8mb4", read_timeout=timeout_seconds)
    try:
        cursor = connection.cursor()
        cursor.execute("SET SESSION TRANSACTION READ ONLY")
        cursor.execute(sql)
        columns = [desc[0] for desc in (cursor.description or [])]
        rows = [list(row) for row in cursor.fetchall()]
    finally:
        connection.close()
    return {"columns": columns, "rows": rows}


def execute_readonly(sql: str, timeout_seconds: int = 30) -> dict[str, Any]:
    """先校验再执行；校验失败时不建立连接。"""
    checked = assert_select_only(sql)
    return run_query(checked, timeout_seconds=timeout_seconds)
