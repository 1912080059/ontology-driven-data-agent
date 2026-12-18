import os
import json
import pathlib
import re
import uuid
import contextvars
import traceback
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

import pymysql
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from db_config import get_db_config

ONTOLOGY_FILE_PATH = str(pathlib.Path(__file__).resolve().with_name("SupplyChain（供应链）.json"))

# =========================
# 基础配置
# =========================

router = APIRouter()


# =========================
# 请求/响应模型
# =========================

class PreconditionSpec(BaseModel):
    """条件写前置校验：与写操作同一事务内执行的 SELECT-only 校验。"""
    sql: str = Field(..., description="SELECT-only 校验语句")
    expect: str = Field(..., description="期望结果：empty / non_empty")


class ActionExecuteRequest(BaseModel):
    action_id: str = Field(..., description="动作ID")
    FuncParams: Dict[str, Any] = Field(default_factory=dict, description="动作输入参数")
    precondition: Optional[PreconditionSpec] = Field(default=None, description="可选前置校验")
    request_id: Optional[str] = Field(default=None, description="调用方 request_id，写入 undo log")


class ActionExecuteResponse(BaseModel):
    success: bool
    action_id: str
    action_name: Optional[str] = None
    object_type_id: Optional[str] = None
    object_type_name: Optional[str] = None
    data: Optional[Dict[str, Any]] = None
    context: Optional[Dict[str, Any]] = None
    message: Optional[str] = None
    error_code: Optional[str] = None
    undo_log_ids: Optional[List[int]] = None
    updatable_fields: Optional[List[str]] = None


# =========================
# 自定义异常
# =========================

class ActionRuntimeError(Exception):
    pass


class ActionDefinitionNotFound(ActionRuntimeError):
    pass


class ObjectDefinitionNotFound(ActionRuntimeError):
    pass


class ValidationError(ActionRuntimeError):
    pass


class RuleExecutionError(ActionRuntimeError):
    pass
class RelationResolveError(ActionRuntimeError):
    pass


class PreconditionFailed(ActionRuntimeError):
    """precondition 校验不满足（非异常流程，事务已回滚）。"""
    pass


class InvalidPrecondition(ActionRuntimeError):
    """precondition 语句不合法（非 SELECT-only）。"""
    pass


class TooManyRowsAffected(ActionRuntimeError):
    """写操作受影响行数超过限制，拒绝执行。"""
    pass


class WriteCapabilityDenied(ActionRuntimeError):
    """对象写能力门卫拒绝：add/delete 开关关闭，或 update 命中非白名单字段。"""

    def __init__(self, message: str, object_type_id: Optional[str] = None,
                 object_type_name: Optional[str] = None,
                 updatable_fields: Optional[List[str]] = None,
                 action_type: Optional[str] = None,
                 denied_fields: Optional[List[str]] = None):
        super().__init__(message)
        self.object_type_id = object_type_id
        self.object_type_name = object_type_name
        self.updatable_fields = updatable_fields or []
        self.action_type = action_type
        self.denied_fields = denied_fields or []


# =========================
# 工具函数
# =========================

def get_conn():
    cfg = get_db_config()
    return pymysql.connect(
        host=cfg["host"],
        user=cfg["user"],
        password=cfg["password"],
        database=cfg["database"],
        port=cfg["port"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False
    )


# =========================
# 前置校验（precondition）
# =========================

_PRECONDITION_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|replace|truncate|drop|alter|create|grant|revoke|call|load|into\s+outfile)\b",
    re.IGNORECASE,
)


def validate_precondition_sql(sql: str) -> str:
    """SELECT-only 校验：单条 SELECT，禁止分号与写关键字。"""
    stripped = (sql or "").strip().rstrip(";").strip()
    if not stripped:
        raise InvalidPrecondition("precondition.sql 为空")
    if ";" in stripped:
        raise InvalidPrecondition("precondition.sql 不允许包含多条语句")
    if not stripped.lower().startswith("select"):
        raise InvalidPrecondition("precondition.sql 必须是 SELECT 语句")
    if _PRECONDITION_FORBIDDEN.search(stripped):
        raise InvalidPrecondition("precondition.sql 包含被禁止的写关键字")
    return stripped


def check_precondition(conn, precondition: "PreconditionSpec") -> None:
    """在与写操作相同的事务连接内执行前置校验；不满足时抛 PreconditionFailed。"""
    if precondition.expect not in ("empty", "non_empty"):
        raise InvalidPrecondition(f"不支持的 expect: {precondition.expect}")
    sql = validate_precondition_sql(precondition.sql)
    with conn.cursor() as cursor:
        cursor.execute(sql)
        rows = cursor.fetchall()
    if precondition.expect == "empty" and rows:
        raise PreconditionFailed(f"前置校验失败：期望结果为空，实际返回 {len(rows)} 行")
    if precondition.expect == "non_empty" and not rows:
        raise PreconditionFailed("前置校验失败：期望结果非空，实际返回 0 行")


# =========================
# Undo Log（回滚快照）
# =========================

MAX_WRITE_ROWS = 1000

# 当前请求上下文（request_id、action_id、累计的 undo_log_ids）
_CURRENT_REQUEST_ID: contextvars.ContextVar = contextvars.ContextVar("undo_request_id", default=None)
_CURRENT_ACTION_ID: contextvars.ContextVar = contextvars.ContextVar("undo_action_id", default=None)
_UNDO_LOG_IDS: contextvars.ContextVar = contextvars.ContextVar("undo_log_ids", default=None)


def _context_action_id() -> Optional[str]:
    return _CURRENT_ACTION_ID.get()

_UNDO_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS action_undo_log (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    action_id VARCHAR(128),
    table_name VARCHAR(128) NOT NULL,
    op_type VARCHAR(16) NOT NULL,
    snapshot_json MEDIUMTEXT NOT NULL,
    request_id VARCHAR(128),
    undone_at DATETIME NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

_undo_table_ready = False


def ensure_undo_table(conn) -> None:
    global _undo_table_ready
    if _undo_table_ready:
        return
    with conn.cursor() as cursor:
        cursor.execute(_UNDO_TABLE_DDL)
    _undo_table_ready = True


def _get_table_pk_cols(conn, table_name: str) -> List[str]:
    with conn.cursor() as cursor:
        cursor.execute(f"SHOW KEYS FROM `{table_name}` WHERE Key_name = 'PRIMARY'")
        rows = cursor.fetchall()
    return [r["Column_name"] for r in rows] or ["id"]


def record_undo_log(conn, action_id: str, table_name: str, op_type: str,
                    rows: List[Dict[str, Any]], pk_cols: List[str]) -> int:
    """在写操作同一事务内写入快照；返回 undo log id。"""
    ensure_undo_table(conn)
    snapshot = json.dumps({"pk_cols": pk_cols, "rows": rows}, ensure_ascii=False, default=str)
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO action_undo_log (action_id, table_name, op_type, snapshot_json, request_id) "
            "VALUES (%s, %s, %s, %s, %s)",
            (action_id, table_name, op_type, snapshot, _CURRENT_REQUEST_ID.get()),
        )
        log_id = cursor.lastrowid
    ids = _UNDO_LOG_IDS.get()
    if ids is not None:
        ids.append(log_id)
    return log_id


def snapshot_rows_for_write(conn, table_name: str, where_clause: str,
                            params: List[Any]) -> List[Dict[str, Any]]:
    """按写操作相同的 WHERE 先行快照；超过 MAX_WRITE_ROWS 拒绝执行。"""
    sql = f"SELECT * FROM `{table_name}`"
    if where_clause:
        sql += f" WHERE {where_clause}"
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    if len(rows) > MAX_WRITE_ROWS:
        raise TooManyRowsAffected(
            f"写操作将影响 {len(rows)} 行，超过上限 {MAX_WRITE_ROWS}，已拒绝执行")
    return rows


def ensure_dir(path: str):
    if not os.path.exists(path):
        os.makedirs(path, exist_ok=True)


def load_json_file(file_path: str) -> Dict[str, Any]:
    if not os.path.exists(file_path):
        raise FileNotFoundError(file_path)
    with open(file_path, "r", encoding="utf-8") as f:
        return json.load(f)


def get_current_time_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def generate_uuid() -> str:
    return str(uuid.uuid4())


def is_empty(value: Any) -> bool:
    return value is None or value == ""


def safe_get(d: Dict[str, Any], key: str, default=None):
    return d.get(key, default) if isinstance(d, dict) else default


# =========================
# 元数据加载
# =========================

def load_action_definition(action_id: str) -> Dict[str, Any]:
    file_path = ONTOLOGY_FILE_PATH
    try:
        data = load_json_file(file_path)
        actions = data.get('action_types', [])
        for action in actions:
            if action.get('action_id') == action_id:
                return action
        raise ActionDefinitionNotFound(f"未找到 action 定义: {action_id} 在 {file_path}")
    except FileNotFoundError:
        raise ActionDefinitionNotFound(f"未找到 action 定义: {action_id}, 路径: {file_path}")


def load_object_definition(object_type_id: str) -> Dict[str, Any]:
    file_path = ONTOLOGY_FILE_PATH
    try:
        data = load_json_file(file_path)
        objects = data.get('object_types', [])
        for obj in objects:
            if obj.get('id') == object_type_id:
                return obj
        raise ObjectDefinitionNotFound(f"未找到对象定义: {object_type_id} 在 {file_path}")
    except FileNotFoundError:
        raise ObjectDefinitionNotFound(f"未找到对象定义: {object_type_id}, 路径: {file_path}")


# =========================
# 参数绑定
# =========================

def bind_parameters(parameters_def: List[Dict[str, Any]], input_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    将输入参数绑定到上下文
    """
    context: Dict[str, Any] = {}

    for param in parameters_def:
        name = param["name"]
        required = param.get("required", False)
        param_type = param.get("type")
        value = input_data.get(name)

        if required and is_empty(value):
            raise ValidationError(f"参数 {name} 必填")

        # 简单类型校验
        if not is_empty(value):
            validate_basic_type(name, value, param_type)

        context[name] = value

    return context


def validate_basic_type(field_name: str, value: Any, field_type: Optional[str]):
    if not field_type:
        return

    if field_type == "string":
        if not isinstance(value, str):
            raise ValidationError(f"参数 {field_name} 必须为 string")
    elif field_type == "decimal":
        try:
            if isinstance(value, bool) or not Decimal(str(value)).is_finite():
                raise ValueError("not a finite number")
        except (InvalidOperation, ValueError):
            raise ValidationError(f"参数 {field_name} 必须为 decimal")
    elif field_type in {"int", "integer", "bigint"}:
        if type(value) is not int:
            raise ValidationError(f"参数 {field_name} 必须为整数，不能使用布尔值或小数字符串")
    elif field_type in {"boolean", "bool"}:
        if type(value) is not bool:
            raise ValidationError(f"参数 {field_name} 必须为 boolean")
    elif field_type == "datetime":
        # 这里只做字符串格式的简单判定
        if not isinstance(value, str):
            raise ValidationError(f"参数 {field_name} 必须为 datetime 字符串")
        try:
            datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            raise ValidationError(f"参数 {field_name} 时间格式必须为 yyyy-MM-dd HH:mm:ss")


# =========================
# 系统变量注入
# =========================

def inject_system_variables(context: Dict[str, Any]):
    context["now"] = get_current_time_str()
    context["uuid"] = generate_uuid()


# =========================
# 对象定义处理
# =========================

def get_table_name(object_def: Dict[str, Any]) -> str:
    data_source = object_def.get("data_source", {})
    table_name = data_source.get("name")
    if not table_name:
        raise ObjectDefinitionNotFound(f"对象 {object_def.get('name')} 未配置 data_source.name")
    return table_name


def get_object_fields_map(object_def: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    result = {}
    for prop in object_def.get("data_properties", []):
        result[prop["name"]] = prop
    return result


def get_primary_keys(object_def: Dict[str, Any]) -> List[str]:
    return object_def.get("primary_keys", [])


def validate_properties_against_object(properties: Dict[str, Any], object_def: Dict[str, Any]):
    field_map = get_object_fields_map(object_def)
    for prop_name, prop_value in properties.items():
        if prop_name not in field_map:
            raise ValidationError(f"字段 {prop_name} 不存在于对象 {object_def.get('name')} 的定义中")

        field_type = field_map[prop_name].get("type")
        if prop_value is not None:
            validate_basic_type(prop_name, prop_value, field_type)


# =========================
# 表达式/变量解析
# =========================

def resolve_value(value: Any, context: Dict[str, Any]) -> Any:
    """
    支持：
    - "$name" -> context["name"]
    - "$now"  -> context["now"]
    - 普通字面量原样返回
    """
    if isinstance(value, str) and value.startswith("$"):
        key = value[1:]
        return context.get(key)
    return value


def resolve_property_updates(property_updates: List[Dict[str, Any]], context: Dict[str, Any]) -> Dict[str, Any]:
    properties: Dict[str, Any] = {}
    for item in property_updates:
        prop = item["property"]
        value = resolve_value(item.get("value"), context)
        properties[prop] = value
    return properties


# =========================
# 校验引擎
# =========================

def execute_submission_criteria(criteria: Dict[str, Any], context: Dict[str, Any], object_def: Dict[str, Any], conn):
    if not criteria:
        return

    logic = criteria.get("logic", "AND").upper()
    conditions = criteria.get("conditions", [])

    if logic == "AND":
        for cond in conditions:
            execute_condition(cond, context, object_def, conn)
    elif logic == "OR":
        passed = False
        errors = []
        for cond in conditions:
            try:
                execute_condition(cond, context, object_def, conn)
                passed = True
                break
            except ValidationError as e:
                errors.append(str(e))
        if not passed:
            raise ValidationError("；".join(errors))
    else:
        raise ValidationError(f"不支持的校验逻辑: {logic}")


def execute_condition(cond: Dict[str, Any], context: Dict[str, Any], object_def: Dict[str, Any], conn):
    field = cond.get("field")
    operator = cond.get("operator")
    failure_message = cond.get("failureMessage", "校验失败")
    ignore_empty = cond.get("ignoreEmpty", False)

    value = context.get(field)
    print("field:"+field)
    # 新增：如果配置了ignoreEmpty且值为空，直接跳过当前校验
    if ignore_empty and is_empty(value):
        return

    if operator == "not_empty":
        if is_empty(value):
            raise ValidationError(failure_message)

    elif operator == "unique":
        check_unique(conn, object_def, field, value, failure_message,context)

    elif operator == "==":
        expected = cond.get("value")
        expected = resolve_value(expected, context)
        if value != expected:
            raise ValidationError(failure_message)

    elif operator == "!=":
        expected = cond.get("value")
        expected = resolve_value(expected, context)
        if value == expected:
            raise ValidationError(failure_message)
    elif operator == "exist":
        # 优先用 submissionCriteria 里写的 object_type_id，否则自动推断
        target_object_type_id = cond.get("object_type_id")
        target_field = "id"
        print(f"object_type_id: {target_object_type_id}")
        if not target_object_type_id:
            # 自动推断
            source_object_type_id = object_def.get("id")
            print(f"source_object_type_id: {source_object_type_id}")
            target_object_type_id, target_field = find_relation_target(source_object_type_id, field)
            print("target_object_type_id:"+target_object_type_id)
            if not target_object_type_id:
                raise ValidationError(f"无法自动推断 {field} 的目标对象类型，请补充本体建模 relation_types 配置")
        target_object_def = load_object_definition(target_object_type_id)
        table_name = get_table_name(target_object_def)
        sql = f"SELECT COUNT(1) AS cnt FROM `{table_name}` WHERE `{target_field}` = %s"
        with conn.cursor() as cursor:
            print(sql,[value])
            cursor.execute(sql, [value])
            row = cursor.fetchone()
            cnt = row["cnt"] if row else 0
            print(cnt)
            if cnt == 0:
                raise ValidationError(failure_message)

    else:
        raise ValidationError(f"暂不支持的校验操作符: {operator}")
def find_relation_target(object_type_id: str, field_name: str) -> (str, str):
    """
    自动解析 relation_types + mapping_rules，匹配字段对应的目标对象
    :param object_type_id: 源对象类型ID
    :param field_name: 源字段名
    :return: (目标对象类型ID, 目标字段名)
    """
    # 1. 加载本体数据
    ontology_data = load_ontology_definition()
    relation_types = ontology_data.get('relation_types', [])

    # 2. 遍历所有关系（正确匹配你的结构）
    for rel in relation_types:
        # 先匹配：源对象ID 是否一致
        if rel.get('source_object_type_id') != object_type_id:
            continue


        # 读取当前关系的映射规则
        mapping_rules = rel.get('mapping_rules', [])
        for rule in mapping_rules:
            # 读取源字段名（你的结构是 source_property.name）
            source_prop = rule.get('source_property', {}).get('name')

            # 匹配字段：legal_person_id
            if source_prop == field_name:
                # 找到！返回目标对象ID + 目标字段名
                target_obj_id = rel.get('target_object_type_id')
                target_field = rule.get('target_property', {}).get('name', 'id')
                return target_obj_id, target_field

    # 3. 没找到才报错
    raise RelationResolveError(
        f"无法自动推断 {field_name} 的目标对象类型，请补充本体建模 relation_types 配置"
    )
def load_ontology_definition() -> Dict[str, Any]:
    """通用加载本体建模文件（包含 action_types/object_types/relation_types/mapping_rules）"""
    try:
        return load_json_file(ONTOLOGY_FILE_PATH)
    except FileNotFoundError:
        raise ActionRuntimeError(f"本体建模文件不存在: {ONTOLOGY_FILE_PATH}")

def check_unique(conn, object_def: Dict[str, Any], field: str, value: Any, failure_message: str,context=None):
    if is_empty(value):
        return

    table_name = get_table_name(object_def)
    field_map = get_object_fields_map(object_def)

    if field not in field_map:
        raise ValidationError(f"唯一校验字段 {field} 不存在于对象定义中")

    sql = f"SELECT COUNT(1) AS cnt FROM `{table_name}` WHERE `{field}` = %s"
    params = [value]
    # 自动获取主键字段名
    primary_keys = get_primary_keys(object_def)
    if context and primary_keys:
        pk = primary_keys[0]
        pk_value = context.get(pk)
        if pk_value:
            sql += f" AND `{pk}` != %s"
            params.append(pk_value)

    with conn.cursor() as cursor:
        print(sql,params)
        cursor.execute(sql, params)
        row = cursor.fetchone()
        cnt = row["cnt"] if row else 0
        if cnt > 0:
            raise ValidationError(failure_message)


# =========================
# Function 扩展点
# =========================

def invoke_function(function_name: str, args: List[Any], context: Dict[str, Any]) -> Any:
    """
    声明式无法覆盖时的兜底函数入口
    你后续可以把函数注册机制做得更完善
    """
    func_registry = {
        "add_company": add_company_function,
        "generate_uuid": generate_uuid_function
    }

    if function_name not in func_registry:
        raise RuleExecutionError(f"未注册的 function: {function_name}")

    resolved_args = [resolve_value(arg, context) for arg in args]
    return func_registry[function_name](*resolved_args)


def add_company_function(name: str, legal_person_id: str, industry_id: str) -> Dict[str, Any]:
    """
    示例 function：这里只演示结构
    实际如果你走 rules 为主，这个函数可以不直接落库
    """
    return {
        "name": name,
        "legal_person_id": legal_person_id,
        "industry_id": industry_id
    }


def generate_uuid_function() -> str:
    return generate_uuid()


# =========================
# Repository：通用增改
# =========================

def insert_object(conn, object_def: Dict[str, Any], properties: Dict[str, Any]) -> Dict[str, Any]:
    table_name = get_table_name(object_def)
    primary_keys = get_primary_keys(object_def)

    # 自动补主键：如果主键只有 id 且未传，则自动生成 UUID
    if "id" in primary_keys and "id" not in properties:
        properties["id"] = generate_uuid()

    validate_properties_against_object(properties, object_def)

    columns = list(properties.keys())
    values = [properties[c] for c in columns]

    column_sql = ", ".join([f"`{c}`" for c in columns])
    placeholder_sql = ", ".join(["%s"] * len(columns))

    sql = f"INSERT INTO `{table_name}` ({column_sql}) VALUES ({placeholder_sql})"

    with conn.cursor() as cursor:
        cursor.execute(sql, values)

    # undo log：记录新对象主键，回滚时反向 DELETE
    pk_row = {c: properties.get(c) for c in primary_keys if c in properties}
    if pk_row:
        record_undo_log(conn, _context_action_id(), table_name, "insert", [pk_row], primary_keys)

    # 返回刚插入对象
    return properties


def update_object(conn, object_def: Dict[str, Any], properties: Dict[str, Any], where: Dict[str, Any]) -> Dict[str, Any]:
    table_name = get_table_name(object_def)

    if not where:
        raise RuleExecutionError("modifyObject 缺少 where 条件")

    validate_properties_against_object(properties, object_def)
    validate_properties_against_object(where, object_def)

    set_columns = list(properties.keys())
    where_columns = list(where.keys())

    set_sql = ", ".join([f"`{c}` = %s" for c in set_columns])
    where_sql = " AND ".join([f"`{c}` = %s" for c in where_columns])

    sql = f"UPDATE `{table_name}` SET {set_sql} WHERE {where_sql}"
    params = [properties[c] for c in set_columns] + [where[c] for c in where_columns]

    # undo log：同 WHERE 先行快照（超限直接拒绝）
    snapshot = snapshot_rows_for_write(conn, table_name, where_sql, [where[c] for c in where_columns])
    if snapshot:
        record_undo_log(conn, _context_action_id(), table_name, "update", snapshot,
                        _get_table_pk_cols(conn, table_name))

    with conn.cursor() as cursor:
        affected = cursor.execute(sql, params)

    return {
        "affected_rows": affected,
        "updated_fields": properties,
        "where": where
    }


# =========================
# Rule 执行引擎
# =========================

def execute_rules(conn, action_def: Dict[str, Any], object_def: Dict[str, Any], context: Dict[str, Any]) -> Any:
    last_result = None
    for rule in action_def.get("rules", []):
        last_result = execute_rule(conn, rule, action_def, object_def, context)
    return last_result


def execute_rule(conn, rule: Dict[str, Any], action_def: Dict[str, Any], object_def: Dict[str, Any], context: Dict[str, Any]) -> Any:
    rule_type = rule.get("type")

    if rule_type == "createObject":
        properties = resolve_property_updates(rule.get("propertyUpdates", []), context)
        created = insert_object(conn, object_def, properties)

        bind_name = rule.get("bind")
        if bind_name:
            context[bind_name] = created

        return created

    elif rule_type == "modifyObject":
        properties = resolve_property_updates(rule.get("propertyUpdates", []), context)
        where = resolve_where(rule.get("where", []), context)
        updated = update_object(conn, object_def, properties, where)

        bind_name = rule.get("bind")
        if bind_name:
            context[bind_name] = updated

        return updated
    elif rule_type == "deleteObject":
        where = resolve_where(rule.get("where", []), context)
        deleted = delete_object(conn, object_def, where)
        bind_name = rule.get("bind")
        if bind_name:
            context[bind_name] = deleted
        return deleted

    elif rule_type == "invokeFunction":
        function_name = rule.get("function")
        args = rule.get("args", [])
        result = invoke_function(function_name, args, context)

        bind_name = rule.get("bind")
        if bind_name:
            context[bind_name] = result

        return result

    else:
        raise RuleExecutionError(f"暂不支持的 rule 类型: {rule_type}")

def delete_object(conn, object_def: Dict[str, Any], where: Dict[str, Any]) -> Dict[str, Any]:
    table_name = get_table_name(object_def)
    if not where:
        raise RuleExecutionError("deleteObject 缺少 where 条件")
    validate_properties_against_object(where, object_def)
    where_columns = list(where.keys())
    where_sql = " AND ".join([f"`{c}` = %s" for c in where_columns])
    sql = f"DELETE FROM `{table_name}` WHERE {where_sql}"
    params = [where[c] for c in where_columns]
    # undo log：同 WHERE 先行快照（超限直接拒绝）
    snapshot = snapshot_rows_for_write(conn, table_name, where_sql, params)
    if snapshot:
        record_undo_log(conn, _context_action_id(), table_name, "delete", snapshot,
                        _get_table_pk_cols(conn, table_name))
    with conn.cursor() as cursor:
        affected = cursor.execute(sql, params)
    return {
        "affected_rows": affected,
        "where": where
    }
def resolve_where(where_list: List[Dict[str, Any]], context: Dict[str, Any]) -> Dict[str, Any]:
    """
    示例：
    "where": [
      {"field": "id", "value": "$id"}
    ]
    """
    where = {}
    for item in where_list:
        field = item["field"]
        value = resolve_value(item.get("value"), context)
        where[field] = value
    return where


# =========================
#  __auto__ 自动推导模式
# =========================

# 动作类型 → 默认 rule type 映射
_AUTO_RULE_MAP: Dict[str, str] = {
    "add":    "createObject",
    "update": "modifyObject",
    "delete": "deleteObject",
}


def _resolve_object_type_id(identifier: str) -> str:
    """根据 ID 或 name 解析 object_type_id。"""
    data = load_json_file(ONTOLOGY_FILE_PATH)
    for obj in data.get("object_types", []):
        if obj.get("id") == identifier:
            return identifier
        if obj.get("name") == identifier:
            return obj["id"]
    raise ObjectDefinitionNotFound(f"未找到对象类型: {identifier}")


def get_write_capability(object_def: Dict[str, Any]) -> Dict[str, Any]:
    """读取对象的写能力声明；缺省安全默认（默认拒绝）。

    返回 {"add": bool, "delete": bool, "updatable_fields": [str, ...]}。
    未声明 write_capability 时：不可 add、不可 delete、updatable_fields=[]。
    """
    cap = object_def.get("write_capability") or {}
    fields = cap.get("updatable_fields") or []
    if not isinstance(fields, list):
        fields = []
    return {
        "add": bool(cap.get("add", False)),
        "delete": bool(cap.get("delete", False)),
        "updatable_fields": [str(f) for f in fields],
    }


def enforce_action_write_capability(
    action_def: Dict[str, Any], object_def: Dict[str, Any],
) -> None:
    """对所有 action（包括手写/动态注册）执行对象级写能力校验。"""
    cap = get_write_capability(object_def)
    object_type_id = object_def.get("id")
    object_name = object_def.get("name", "对象")
    declared = str(action_def.get("action_type") or "").strip().lower()
    declared = {"insert": "add", "create": "add", "modify": "update",
                "edit": "update", "remove": "delete"}.get(declared, declared)

    rule_types = {str(rule.get("type") or "") for rule in action_def.get("rules", [])}
    wants_add = declared == "add" or "createObject" in rule_types
    wants_delete = declared == "delete" or "deleteObject" in rule_types
    wants_update = declared == "update" or "modifyObject" in rule_types

    if wants_add and not cap["add"]:
        raise WriteCapabilityDenied(
            f"{object_name} 不允许新增（add=false）",
            object_type_id=object_type_id, object_type_name=object_name,
            updatable_fields=cap["updatable_fields"], action_type="add")
    if wants_delete and not cap["delete"]:
        raise WriteCapabilityDenied(
            f"{object_name} 不允许删除（delete=false）",
            object_type_id=object_type_id, object_type_name=object_name,
            updatable_fields=cap["updatable_fields"], action_type="delete")
    if wants_update:
        allowed = set(cap["updatable_fields"])
        touched: set[str] = set()
        for rule in action_def.get("rules", []):
            if rule.get("type") != "modifyObject":
                continue
            for update in rule.get("propertyUpdates", []):
                field = str(update.get("property") or "")
                # 后端自动维护的更新时间不是用户可编辑业务字段。
                if field == "updated_at" and update.get("value") == "$now":
                    continue
                if field:
                    touched.add(field)
        denied = sorted(touched - allowed)
        if not allowed or denied:
            raise WriteCapabilityDenied(
                f"{object_name} 不允许修改字段: {denied or sorted(touched)}；"
                f"可更新字段: {cap['updatable_fields']}",
                object_type_id=object_type_id, object_type_name=object_name,
                updatable_fields=cap["updatable_fields"], action_type="update",
                denied_fields=denied)


def _build_auto_parameters(object_def: Dict[str, Any], action_type: str) -> List[Dict[str, Any]]:
    """从 object_type 的 data_properties 自动推导参数列表。

    - update：参数限定为 updatable_fields 白名单 + id（id 仅作定位）。
    - add / delete：保持基于 data_properties 的输入全集。
    """
    if action_type == "update":
        cap = get_write_capability(object_def)
        allowed = set(cap["updatable_fields"]) | {"id"}
        params = []
        for prop in object_def.get("data_properties", []):
            name = prop["name"]
            if name not in allowed:
                continue
            params.append({
                "name": name,
                "type": prop.get("type", "string"),
                "required": name == "id",
            })
        return params

    params = []
    for prop in object_def.get("data_properties", []):
        name = prop["name"]
        required = (name == "id" and action_type in ("update", "delete")) or (name == "name" and action_type == "add")
        params.append({
            "name": name,
            "type": prop.get("type", "string"),
            "required": required,
        })
    return params


def _build_auto_rules(action_type: str, object_def: Dict[str, Any], input_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """从 action_type 和 input_data 自动构建 rules。"""
    rule_type = _AUTO_RULE_MAP.get(action_type)
    if not rule_type:
        raise ValidationError(f"不支持 action_type: {action_type}，可选: add / update / delete")

    target_name = object_def.get("name", "对象")

    if rule_type == "createObject":
        property_updates = []
        for key in input_data:
            property_updates.append({"property": key, "value": f"${key}"})
        obj_props = {p["name"] for p in object_def.get("data_properties", [])}
        for ts_field in ("created_at", "updated_at"):
            if ts_field in obj_props and ts_field not in input_data:
                property_updates.append({"property": ts_field, "value": "$now"})
        return [{"type": "createObject", "target": target_name, "propertyUpdates": property_updates}]

    elif rule_type == "modifyObject":
        cap = get_write_capability(object_def)
        allowed = set(cap["updatable_fields"])
        denied = [k for k in input_data
                  if k not in ("id", "created_at", "updated_at") and k not in allowed]
        if denied:
            raise WriteCapabilityDenied(
                f"{target_name} 不允许修改字段: {denied}；可更新字段: {cap['updatable_fields']}",
                object_type_id=object_def.get("id"),
                object_type_name=target_name,
                updatable_fields=cap["updatable_fields"],
                action_type="update",
                denied_fields=denied,
            )
        property_updates = []
        for key in input_data:
            if key == "id":
                continue
            if key not in allowed:
                # created_at/updated_at 等系统列由下方自动处理，不进入 SET
                continue
            property_updates.append({"property": key, "value": f"${key}"})
        obj_props = {p["name"] for p in object_def.get("data_properties", [])}
        if "updated_at" in obj_props and "updated_at" not in input_data:
            property_updates.append({"property": "updated_at", "value": "$now"})
        return [{"type": "modifyObject", "target": target_name,
                  "propertyUpdates": property_updates,
                  "where": [{"field": "id", "value": "$id"}]}]

    elif rule_type == "deleteObject":
        return [{"type": "deleteObject", "target": target_name,
                  "where": [{"field": "id", "value": "$id"}]}]

    return []


def _build_auto_criteria(action_type: str, input_data: Dict[str, Any],
                         object_def: Dict[str, Any]) -> Dict[str, Any]:
    """自动生成 submissionCriteria。"""
    conditions = []

    if action_type in ("update", "delete"):
        conditions.append({
            "field": "id", "operator": "not_empty",
            "failureMessage": f"{object_def.get('name', '对象')} ID 不能为空！",
        })

    if action_type == "add":
        if "name" in input_data:
            conditions.append({
                "field": "name", "operator": "unique",
                "failureMessage": f"{object_def.get('name', '对象')} 名称不能重复！",
            })

    if action_type == "update" and "name" in input_data:
        conditions.append({
            "field": "name", "operator": "unique",
            "failureMessage": f"{object_def.get('name', '对象')} 名称不能重复！",
            "ignoreEmpty": True,
        })

    return {"logic": "AND", "conditions": conditions}


def execute_action_auto(input_data: Dict[str, Any],
                        precondition: Optional[PreconditionSpec] = None) -> Dict[str, Any]:
    """
    __auto__ 模式：根据 object_type_id 和 action_type 自动推导参数/rules/criteria 并执行。
    FuncParams 中需包含：
      - __object_type_id__ (或 __object_type_name__): 目标对象类型
      - __action_type__: add / update / delete
      - 其余字段为业务数据
    """
    # 解析对象类型
    obj_identifier = input_data.pop("__object_type_id__", None) or input_data.pop("__object_type_name__", None)
    if not obj_identifier:
        raise ValidationError("__auto__ 模式缺少 __object_type_id__ 或 __object_type_name__")

    action_type = input_data.pop("__action_type__", None)
    if not action_type or action_type not in _AUTO_RULE_MAP:
        raise ValidationError(f"__auto__ 模式缺少有效的 __action_type__: {list(_AUTO_RULE_MAP.keys())}")

    object_type_id = _resolve_object_type_id(obj_identifier)
    object_def = load_object_definition(object_type_id)

    # 写能力门卫：不依赖前置 queryAction，直接 execute 亦生效
    cap = get_write_capability(object_def)
    obj_name = object_def.get("name", "对象")
    if action_type == "add" and not cap["add"]:
        raise WriteCapabilityDenied(
            f"{obj_name} 不允许新增（add=false）",
            object_type_id=object_type_id, object_type_name=obj_name,
            updatable_fields=cap["updatable_fields"], action_type="add")
    if action_type == "delete" and not cap["delete"]:
        raise WriteCapabilityDenied(
            f"{obj_name} 不允许删除（delete=false）",
            object_type_id=object_type_id, object_type_name=obj_name,
            updatable_fields=cap["updatable_fields"], action_type="delete")
    if action_type == "update" and not cap["updatable_fields"]:
        raise WriteCapabilityDenied(
            f"{obj_name} 没有可更新字段（updatable_fields 为空）",
            object_type_id=object_type_id, object_type_name=obj_name,
            updatable_fields=cap["updatable_fields"], action_type="update")

    # 构建虚拟 action_def
    parameters = _build_auto_parameters(object_def, action_type)
    rules = _build_auto_rules(action_type, object_def, input_data)
    criteria = _build_auto_criteria(action_type, input_data, object_def)

    action_def = {
        "action_id": "__auto__",
        "name": f"自动{action_type}_{object_def.get('name', '对象')}",
        "action_type": action_type,
        "object_type_id": object_type_id,
        "parameters": parameters,
        "rules": rules,
        "submissionCriteria": criteria,
    }

    # 复用现有执行管线
    context = bind_parameters(parameters, input_data)
    inject_system_variables(context)
    conn = get_conn()
    try:
        if precondition:
            check_precondition(conn, precondition)
        execute_submission_criteria(criteria, context, object_def, conn)
        last_result = execute_rules(conn, action_def, object_def, context)
        conn.commit()
        return {
            "success": True,
            "action_id": "__auto__",
            "action_name": action_def["name"],
            "object_type_id": object_type_id,
            "object_type_name": object_def.get("name"),
            "data": last_result,
            "context": context,
            "message": f"自动推导执行成功（{action_type}）",
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# =========================
# Runtime 主入口
# =========================

def execute_action(action_id: str, input_data: Dict[str, Any],
                   precondition: Optional[PreconditionSpec] = None) -> Dict[str, Any]:
    # ── __auto__ 模式：自动推导 ──
    if action_id == "__auto__":
        return execute_action_auto(input_data, precondition=precondition)

    # 1. 加载定义
    action_def = load_action_definition(action_id)
    object_type_id = action_def.get("object_type_id")
    if not object_type_id:
        raise ActionRuntimeError(f"action {action_id} 缺少 object_type_id")

    object_def = load_object_definition(object_type_id)

    # 不依赖模型先调用 queryAction：直接执行手写 action 也必须经过能力门卫。
    enforce_action_write_capability(action_def, object_def)

    # 2. 参数绑定
    context = bind_parameters(action_def.get("parameters", []), input_data)

    # 3. 注入系统变量
    inject_system_variables(context)

    # 4. 打开数据库连接与事务
    conn = get_conn()
    try:
        # 4.5 前置校验（与写操作同一事务）
        if precondition:
            check_precondition(conn, precondition)

        # 5. 提交前校验
        execute_submission_criteria(
            action_def.get("submissionCriteria", {}),
            context,
            object_def,
            conn
        )

        # 6. 执行 rules
        last_result = execute_rules(conn, action_def, object_def, context)

        # 7. 如果无 rules 且配置了 pythonFunc，可兜底
        if last_result is None and action_def.get("pythonFunc"):
            function_name = action_def["pythonFunc"]
            # 按 parameters 顺序取值
            args = [context.get(p["name"]) for p in action_def.get("parameters", [])]
            last_result = invoke_function(function_name, args, context)

        conn.commit()

        return {
            "success": True,
            "action_id": action_id,
            "action_name": action_def.get("name"),
            "object_type_id": object_type_id,
            "object_type_name": object_def.get("name"),
            "data": last_result,
            "context": context,
            "message": "执行成功"
        }

    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# =========================
# API 层
# =========================

@router.post("/executeAction", response_model=ActionExecuteResponse)
def execute_action_api(req: ActionExecuteRequest):
    _CURRENT_REQUEST_ID.set(req.request_id)
    _CURRENT_ACTION_ID.set(req.action_id)
    _UNDO_LOG_IDS.set([])
    try:
        result = execute_action(req.action_id, req.FuncParams, precondition=req.precondition)
        result["undo_log_ids"] = _UNDO_LOG_IDS.get() or None
        return result

    except InvalidPrecondition as e:
        return ActionExecuteResponse(
            success=False, action_id=req.action_id,
            error_code="invalid_precondition", message=str(e))

    except PreconditionFailed as e:
        return ActionExecuteResponse(
            success=False, action_id=req.action_id,
            error_code="precondition_failed", message=str(e))

    except TooManyRowsAffected as e:
        return ActionExecuteResponse(
            success=False, action_id=req.action_id,
            error_code="too_many_rows", message=str(e))

    except WriteCapabilityDenied as e:
        return ActionExecuteResponse(
            success=False, action_id=req.action_id,
            object_type_id=e.object_type_id, object_type_name=e.object_type_name,
            error_code="write_capability_denied", message=str(e),
            updatable_fields=e.updatable_fields)

    except (ActionDefinitionNotFound, ObjectDefinitionNotFound) as e:
        raise HTTPException(status_code=404, detail=str(e))

    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    except RuleExecutionError as e:
        raise HTTPException(status_code=422, detail=str(e))

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"执行失败: {str(e)}")


@router.post("/undoAction/{log_id}")
def undo_action_api(log_id: int):
    """根据 undo log 回滚一次写操作（仅允许回滚一次）。"""
    conn = get_conn()
    try:
        ensure_undo_table(conn)
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM action_undo_log WHERE id = %s FOR UPDATE", (log_id,))
            log = cursor.fetchone()
        if not log:
            raise HTTPException(status_code=404, detail=f"undo log 不存在: {log_id}")
        if log.get("undone_at"):
            raise HTTPException(status_code=409, detail=f"undo log {log_id} 已回滚过（{log['undone_at']}）")

        snapshot = json.loads(log["snapshot_json"])
        pk_cols: List[str] = snapshot.get("pk_cols") or ["id"]
        rows: List[Dict[str, Any]] = snapshot.get("rows") or []
        table = log["table_name"]
        op = log["op_type"]
        restored = 0

        with conn.cursor() as cursor:
            if op == "insert":
                # 反向删除新增行
                for row in rows:
                    where_sql = " AND ".join(f"`{c}` = %s" for c in pk_cols)
                    cursor.execute(f"DELETE FROM `{table}` WHERE {where_sql}",
                                   [row[c] for c in pk_cols])
                    restored += 1
            elif op == "delete":
                # 重新插入快照行
                for row in rows:
                    cols = list(row.keys())
                    col_sql = ", ".join(f"`{c}`" for c in cols)
                    ph = ", ".join(["%s"] * len(cols))
                    cursor.execute(f"INSERT INTO `{table}` ({col_sql}) VALUES ({ph})",
                                   [row[c] for c in cols])
                    restored += 1
            elif op == "update":
                # 按主键写回快照列
                for row in rows:
                    set_cols = [c for c in row.keys() if c not in pk_cols]
                    if not set_cols:
                        continue
                    set_sql = ", ".join(f"`{c}` = %s" for c in set_cols)
                    where_sql = " AND ".join(f"`{c}` = %s" for c in pk_cols)
                    cursor.execute(f"UPDATE `{table}` SET {set_sql} WHERE {where_sql}",
                                   [row[c] for c in set_cols] + [row[c] for c in pk_cols])
                    restored += 1
            else:
                raise HTTPException(status_code=422, detail=f"未知 op_type: {op}")

            cursor.execute("UPDATE action_undo_log SET undone_at = NOW() WHERE id = %s", (log_id,))
        conn.commit()
        return {"success": True, "log_id": log_id, "table": table,
                "op_type": op, "restored_rows": restored,
                "message": f"已回滚 {op} 操作，恢复 {restored} 行"}
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"回滚失败: {str(e)}")
    finally:
        conn.close()



