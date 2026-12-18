"""
写操作策略 —— 判定工具调用是否为写、以及写危险级别。

从 agent_loop 抽出（拆分 1000 行巨文件），保持纯函数无副作用。
"""
from __future__ import annotations

import json
import pathlib
import re
from typing import Any

# 写类技能（补丁 C）：执行成功后需清空本会话语义缓存。
# func_execute 执行业务 action（可能含写副作用），保守起见视为写。
WRITE_SKILLS: set[str] = {"func_execute", "add_action"}

_WRITE_SQL_PREFIXES = ("insert", "update", "delete", "replace", "truncate", "drop", "alter", "create")

# 确认门控（harden-write-path）：高危写操作挂起等待用户确认
PENDING_CONFIRM_TTL_SECONDS = 600  # 10 分钟过期
_HIGH_DANGER_SQL_PREFIXES = ("update", "delete", "replace", "truncate", "drop", "alter", "create")


def is_write_tool(func_name: str, params: dict | None = None) -> bool:
    """判定工具调用是否为写操作：静态集合 + 直传 SQL 时按语句前缀动态判定。"""
    if func_name in WRITE_SKILLS:
        return True
    if func_name == "query_data":
        sql = str((params or {}).get("sql") or "").strip().lower()
        return sql.startswith(_WRITE_SQL_PREFIXES)
    return False


def classify_write_danger(func_name: str, params: dict | None = None) -> str | None:
    """写工具危险级别：'high' / 'low' / None（非写）。默认高危，INSERT 类白名单低危。"""
    if func_name == "func_execute":
        action_type = resolve_write_action_type(func_name, params)
        if action_type == "add":
            return "low"  # 新增对象：INSERT 类白名单
        return "high"  # update/delete/不可判定 → 默认高危
    if func_name == "add_action":
        return "low"  # 注册 action 定义，INSERT 类
    if func_name == "query_data":
        sql = str((params or {}).get("sql") or "").strip().lower()
        if sql.startswith("insert"):
            return "low"
        if sql.startswith(_HIGH_DANGER_SQL_PREFIXES):
            return "high"
        return None
    return None


# ── 确认卡片自然语言化：把 action_id / 内部字段 id 解析成人话执行计划 ──
_ONTOLOGY_FILE = pathlib.Path(__file__).parents[2] / "ontology_backend" / "SupplyChain（供应链）.json"
_ACTION_VERB = {"add": "新增", "insert": "新增", "update": "修改", "modify": "修改", "delete": "删除"}

_ACTION_TYPE_ALIASES = {
    "add": "add", "insert": "add", "create": "add", "new": "add",
    "update": "update", "modify": "update", "edit": "update",
    "delete": "delete", "remove": "delete",
}
_USER_ACTION_PATTERNS = {
    "add": re.compile(r"新增|添加|新建|创建|录入|登记|增加|\b(?:add|create|insert)\b", re.I),
    "update": re.compile(r"修改|更新|变更|编辑|调整|改成|设为|设置为|标记为|\b(?:update|modify|edit|set)\b", re.I),
    "delete": re.compile(r"删除|删掉|移除|清除|注销|\b(?:delete|remove)\b", re.I),
}
_META_ACTION_PATTERN = re.compile(r"action|动作|功能|能力|规则", re.I)
_REGISTER_PATTERN = re.compile(r"注册|配置|定义|创建|新增|添加|\b(?:register|configure|define|create|add)\b", re.I)
_CONDITIONAL_PATTERN = re.compile(
    r"(?:如果|若|仅当|前提|条件|unless|provided\s+that|\bif\b).{0,100}"
    r"(?:没有|不存在|存在|状态|库存|余额|数量|订单|记录|等于|大于|小于|为空|非空|"
    r"not\s+exist|exists?|status|stock|balance|count|empty)",
    re.I | re.S,
)


def _load_ontology() -> dict:
    try:
        with open(_ONTOLOGY_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _normalize_action_type(value: Any) -> str | None:
    return _ACTION_TYPE_ALIASES.get(str(value or "").strip().lower())


def resolve_write_action_type(func_name: str, params: dict | None = None) -> str | None:
    """从可信 action 元数据解析操作类型，不采信模型对手写 action 的类型提示。"""
    params = params or {}
    if func_name == "add_action":
        return _normalize_action_type(params.get("action_type"))
    if func_name != "func_execute":
        return None

    action_id = str(params.get("action_id") or "").strip()
    if action_id == "__auto__":
        fp = params.get("FuncParams") or {}
        return _normalize_action_type(fp.get("__action_type__")) if isinstance(fp, dict) else None
    if not action_id:
        return None
    for action in _load_ontology().get("action_types", []):
        if str(action.get("action_id") or "") == action_id:
            return _normalize_action_type(action.get("action_type"))
    return None


def validate_write_intent(
    user_question: str, func_name: str, params: dict | None = None,
) -> str | None:
    """服务端写准入：校验用户显式意图、CRUD 类型和条件写原子性。"""
    if not is_write_tool(func_name, params):
        return None

    question = str(user_question or "").strip()
    if func_name == "add_action":
        if not (_META_ACTION_PATTERN.search(question) and _REGISTER_PATTERN.search(question)):
            return "用户没有明确要求注册或配置 action，禁止修改本体动作定义"
    else:
        requested = {
            action_type for action_type, pattern in _USER_ACTION_PATTERNS.items()
            if pattern.search(question)
        }
        if not requested:
            return "当前用户请求没有明确的新增、修改或删除意图，禁止执行写操作"
        actual = resolve_write_action_type(func_name, params)
        if actual is None:
            return "无法从后端 action 定义确定写操作类型，按高危未知写拒绝"
        if actual not in requested:
            return f"用户请求的操作类型为 {sorted(requested)}，但 action 实际类型为 {actual}"

    if func_name == "func_execute" and _CONDITIONAL_PATTERN.search(question):
        if not isinstance((params or {}).get("precondition"), dict):
            return "检测到条件写请求，但调用未携带与写操作同事务执行的 precondition"
    return None


def _object_by_id(onto: dict, oid: Any) -> dict | None:
    for obj in onto.get("object_types", []):
        if obj.get("id") == oid:
            return obj
    return None


def _object_by_name(onto: dict, name: Any) -> dict | None:
    for obj in onto.get("object_types", []):
        if obj.get("name") == name:
            return obj
    return None


def _field_label(obj: dict | None, field: str) -> str:
    """字段名 → 中文标签（属性 comment），如 legal_person_id → 法人代表ID（legal_person_id）。"""
    if obj:
        for p in obj.get("data_properties", []):
            if p.get("name") == field:
                comment = str(p.get("comment") or "").strip()
                return f"{comment}（{field}）" if comment else field
    return field


def _raw_plan(func_name: str, params: dict) -> str:
    return (f"工具：{func_name}\n参数："
            f"{json.dumps(params, ensure_ascii=False, default=str)[:600]}")


def describe_write_plan(func_name: str, params: dict | None) -> str:
    """把写工具调用解析成中文自然语言执行计划，供高危确认卡片展示。

    无法解析（非 func_execute / 本体缺失）时回退到原始工具名+参数摘要。
    """
    params = params or {}
    if func_name != "func_execute":
        return _raw_plan(func_name, params)

    onto = _load_ontology()
    if not onto:
        return _raw_plan(func_name, params)

    action_id = str(params.get("action_id") or "")
    fp = dict(params.get("FuncParams") or {})

    obj: dict | None = None
    action_type = ""
    action_name = ""
    if action_id and action_id != "__auto__":
        for a in onto.get("action_types", []):
            if a.get("action_id") == action_id:
                action_type = str(a.get("action_type") or "").lower()
                action_name = str(a.get("name") or "")
                obj = _object_by_id(onto, a.get("object_type_id"))
                break
    if obj is None:  # __auto__ 或未命中手写 action：从内部控制字段推断
        action_type = str(fp.get("__action_type__") or action_type).lower()
        ident = fp.get("__object_type_id__") or fp.get("__object_type_name__")
        if ident:
            obj = _object_by_id(onto, ident) or _object_by_name(onto, ident)

    obj_name = str((obj or {}).get("name") or "记录")
    verb = _ACTION_VERB.get(action_type, action_type or "写入")
    fields = {k: v for k, v in fp.items() if not str(k).startswith("__")}

    header = f"操作：{verb}【{obj_name}】"
    if action_name:
        header += f"（{action_name}）"
    lines = [header]

    if action_type in ("update", "modify"):
        loc = fields.pop("id", None)
        if loc is not None:
            lines.append(f"定位：{_field_label(obj, 'id')} = {loc}")
        if fields:
            lines.append("变更字段：")
            lines.extend(f"  - {_field_label(obj, k)} → {v}" for k, v in fields.items())
    elif action_type == "delete":
        if fields:
            lines.extend(f"删除条件：{_field_label(obj, k)} = {v}" for k, v in fields.items())
        else:
            lines.append("删除条件：（未指定）")
        lines.append("注意：该记录将被永久删除。")
    else:  # add / 其它
        if fields:
            lines.append("字段：")
            lines.extend(f"  - {_field_label(obj, k)}：{v}" for k, v in fields.items())

    return "\n".join(lines)
