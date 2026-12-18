# -*- coding: utf-8 -*-
"""进程内调用本体检索与 SQL 编译。

评测直接导入后端模块而不走 HTTP：既能把 heuristics 开关原样传下去，
也避免评测结果受 FastAPI 服务是否在跑影响。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "ontology_backend"


def _load(module_name: str, filename: str):
    backend_path = str(BACKEND)
    if backend_path not in sys.path:
        sys.path.insert(0, backend_path)
    spec = importlib.util.spec_from_file_location(module_name, BACKEND / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


_retrieval = _load("benchmark_semantic_retrieval", "语义检索链路接口.py")
_sql = _load("benchmark_sql_generator", "生成sql.py")

ONTOLOGY = _retrieval.ONTOLOGY
OBJECT_NAMES = [obj["name"] for obj in ONTOLOGY["object_types"]]
NAME_TO_TABLE = {obj["name"]: obj["data_source"]["name"] for obj in ONTOLOGY["object_types"]}


def semantic_retrieval(entities: list[str], heuristics: dict | None = None) -> dict[str, Any]:
    return _retrieval.semantic_retrieval(ONTOLOGY, list(entities), heuristics=heuristics)


def generate_sql(payload: dict[str, Any], heuristics: dict | None = None) -> dict[str, Any]:
    request = _sql.SqlRequest(**{**payload, "heuristics": heuristics})
    return _sql.gen_sql(request)


def show_create_tables() -> str:
    """`naive_llm` 基线的全部上下文：只给建表语句，不给任何本体信息。"""
    from benchmark.sql_exec import run_query  # 延迟导入，避免无库环境导入即失败

    statements = []
    for table in sorted(set(NAME_TO_TABLE.values())):
        rows = run_query(f"SHOW CREATE TABLE `{table}`")["rows"]
        if rows:
            statements.append(str(rows[0][1]))
    return ";\n\n".join(statements)


def entity_catalog() -> str:
    """对象类名 + 属性清单，供本体链路的实体抽取提示词使用。"""
    lines = []
    for obj in ONTOLOGY["object_types"]:
        props = "、".join(p["name"] for p in obj.get("data_properties", []))
        lines.append(f'{obj["name"]}：{props}')
    return "\n".join(lines)


def path_node_names(valid_paths: Any) -> list[str]:
    if not valid_paths:
        return []
    first = valid_paths[0] if isinstance(valid_paths, list) else valid_paths
    if not isinstance(first, dict):
        return []
    return [str(node.get("name", "")) for node in first.get("nodes", [])]


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
