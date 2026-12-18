"""
MCP Server：将本体接口脚本暴露为 MCP tools。

运行方式（stdio）：
  python mcp_server.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
from typing import Any

from mcp.server.fastmcp import FastMCP

_CURRENT_DIR = pathlib.Path(__file__).resolve().parent
if str(_CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(_CURRENT_DIR))
# 避免生成sql.py 使用相对路径加载本体时找不到文件
os.chdir(_CURRENT_DIR)

from 执行action import execute_action
from 查询sql语句接口 import execute_sql
from 根据对象类查询行动类接口 import QueryRequest, query_by_object_type
from 生成sql import SqlRequest, gen_sql
from 语义检索链路接口 import ONTOLOGY, semantic_retrieval
from 注册action import register_action as _register_action, list_object_types

mcp = FastMCP("ontology-tools")


class _DateTimeEncoder(json.JSONEncoder):
    """处理 pymysql 返回的 datetime/date/Decimal 等不可序列化类型。"""
    def default(self, obj):
        import datetime
        from decimal import Decimal
        if hasattr(obj, "model_dump"):
            return obj.model_dump()
        if hasattr(obj, "dict"):
            return obj.dict()
        if isinstance(obj, (datetime.datetime, datetime.date)):
            return obj.isoformat()
        if isinstance(obj, datetime.timedelta):
            return str(obj)
        if isinstance(obj, Decimal):
            return float(obj)
        return super().default(obj)


def _to_json_text(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, cls=_DateTimeEncoder)


def _extract_pushdown_options(req_data: dict) -> dict:
    order_by = req_data.get("order_by") or req_data.get("sort_by") or []
    if isinstance(order_by, dict):
        order_by = [order_by]
    if isinstance(order_by, str):
        order_by = [{"field": order_by, "direction": req_data.get("direction", "asc")}]

    limit = req_data.get("limit")
    if limit is None:
        limit = req_data.get("top_n") or req_data.get("top_k")

    page = req_data.get("page")
    page_size = req_data.get("page_size")
    offset = req_data.get("offset")
    if page is not None and page_size is not None:
        try:
            page_int = int(page)
            page_size_int = int(page_size)
            offset = max(0, (page_int - 1) * page_size_int)
            limit = page_size_int
        except (TypeError, ValueError):
            pass

    try:
        limit = int(limit) if limit is not None else None
    except (TypeError, ValueError):
        limit = None

    try:
        offset = int(offset) if offset is not None else None
    except (TypeError, ValueError):
        offset = None

    normalized_order_by = []
    for item in order_by:
        if isinstance(item, dict):
            field = str(item.get("field") or item.get("name") or "").strip()
            direction = str(item.get("direction") or item.get("order") or "asc").strip().lower()
        else:
            field = str(item).strip()
            direction = str(req_data.get("direction", "asc")).strip().lower()
        if not field:
            continue
        normalized_order_by.append({"field": field, "direction": "desc" if direction == "desc" else "asc"})

    return {"order_by": normalized_order_by, "limit": limit, "offset": offset}


def _sql_field_name(field: str) -> str:
    field = field.strip()
    if "." in field:
        field = field.split(".")[-1]
    return field


def _apply_sql_pushdown(sql: str, options: dict) -> str:
    text = (sql or "").strip()
    if not text:
        return sql
    if text.endswith(";"):
        text = text[:-1].rstrip()

    upper = text.upper()
    order_by = options.get("order_by") or []
    limit = options.get("limit")
    offset = options.get("offset")

    clauses = []
    if order_by and "ORDER BY" not in upper:
        clause_parts = []
        for item in order_by:
            field = _sql_field_name(item["field"])
            direction = "DESC" if item["direction"] == "desc" else "ASC"
            clause_parts.append(f"{field} {direction}")
        clauses.append("ORDER BY " + ", ".join(clause_parts))

    if limit is not None and "LIMIT" not in upper:
        if offset is not None and offset >= 0:
            clauses.append(f"LIMIT {offset}, {limit}")
        else:
            clauses.append(f"LIMIT {limit}")

    if not clauses:
        return text
    return f"{text} {' '.join(clauses)}"


@mcp.tool(name="semantic_retrieval", description="语义检索：根据实体名称检索关联路径")
def semantic_retrieval_tool(entities: list[str]) -> str:
    result = semantic_retrieval(ONTOLOGY, entities)
    payload = {"code": 200, "msg": "success", "data": result}
    return _to_json_text(payload)


@mcp.tool(name="generate_sql", description="生成 SQL：根据语义路径与筛选条件生成 SQL")
def generate_sql_tool(
    valid_paths: list[dict[str, Any]],
    where: list[dict[str, Any]],
    output: list[str],
    request_type: str = "read",
    order_by: list[dict[str, Any]] | None = None,
    limit: int | None = None,
    offset: int | None = None,
    page: int | None = None,
    page_size: int | None = None,
    include_synthetic: bool = False,
) -> str:
    pushdown_options = _extract_pushdown_options({
        "order_by": order_by or [],
        "limit": limit,
        "offset": offset,
        "page": page,
        "page_size": page_size,
    })
    req = SqlRequest(
        valid_paths=valid_paths,
        where=where,
        output=output,
        request_type=request_type,
        include_synthetic=include_synthetic,
    )
    result = gen_sql(req)
    if isinstance(result, dict) and result.get("sql"):
        result["sql"] = _apply_sql_pushdown(result["sql"], pushdown_options)
        if pushdown_options.get("order_by") or pushdown_options.get("limit") is not None:
            result["pushdown"] = pushdown_options
    return _to_json_text(result)


@mcp.tool(name="execute_sql", description="执行 SQL：在数据库执行查询并返回结果")
def execute_sql_tool(sql: str) -> str:
    result = execute_sql(sql)
    return _to_json_text(result)


@mcp.tool(name="query_action", description="查询业务动作：根据实体和动作类型查找可触发 action")
async def query_action_tool(entities: list[str], action_type: str = "") -> str:
    req = QueryRequest(entities=entities, action_type=action_type)
    result = await query_by_object_type(req)
    return _to_json_text(result)


@mcp.tool(name="func_execute", description="执行业务动作：根据 action_id 和 FuncParams 执行 action。action_id 可传 '__auto__' 启用自动推导模式")
def func_execute_tool(action_id: str, FuncParams: dict[str, Any]) -> str:
    try:
        result = execute_action(action_id, FuncParams)
        return _to_json_text(result)
    except Exception as exc:  # noqa: BLE001
        payload = {
            "success": False,
            "action_id": action_id,
            "message": f"执行失败: {exc}",
        }
        return _to_json_text(payload)


@mcp.tool(name="add_action", description=(
    "注册新的业务 action：传入 name, action_type (add/update/delete), object_type_id, "
    "以及可选的 parameters 和 submissionCriteria。不传 parameters 则自动从对象属性推导。"
))
def add_action_tool(
    name: str,
    action_type: str,
    object_type_id: str,
    parameters: list[dict[str, Any]] | None = None,
    submissionCriteria: dict[str, Any] | None = None,
) -> str:
    try:
        from 注册action import RegisterActionRequest, CriteriaDef, ParameterDef
        req = RegisterActionRequest(
            name=name,
            action_type=action_type,
            object_type_id=object_type_id,
            parameters=[ParameterDef(**p) for p in parameters] if parameters else None,
            submissionCriteria=CriteriaDef(**submissionCriteria) if submissionCriteria else None,
        )
        result = _register_action(req)
        return _to_json_text(result.model_dump())
    except Exception as exc:
        return _to_json_text({"success": False, "message": f"注册失败: {exc}"})


@mcp.tool(name="list_object_types", description="列出所有可用对象类型（含属性摘要）。用于了解可操作的对象后注册 action 或使用 __auto__ 模式。")
def list_object_types_tool() -> str:
    try:
        result = list_object_types()
        return _to_json_text([r.model_dump() for r in result])
    except Exception as exc:
        return _to_json_text({"error": str(exc)})


if __name__ == "__main__":
    mcp.run(transport="stdio")
