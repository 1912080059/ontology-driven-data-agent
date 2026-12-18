"""
注册 Action 接口：动态注册增删改 action 到 SupplyChain.json。

提供：
  POST /registerAction   — 注册新 action
  GET  /objectTypes      — 列出所有可用对象类型（含属性摘要）

设计原则：
  - action_id 自动生成（UUID）
  - rules 根据 action_type 自动构建（add→createObject, update→modifyObject, delete→deleteObject）
  - parameters 若未传则从 object_type 的 data_properties 自动推导
  - submissionCriteria 自动生成基础校验（必填字段 not_empty + name 字段 unique）
"""
from __future__ import annotations

import json
import os
import uuid
from copy import deepcopy
from typing import Any, Dict, List, Optional, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()

# ── 本体文件路径 ────────────────────────────────────────────────────────
ONTOLOGY_FILE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "SupplyChain（供应链）.json",
)

# ── 动作类型 → 默认 rule type 映射 ──────────────────────────────────────
_ACTION_RULE_MAP: Dict[str, str] = {
    "add":    "createObject",
    "update": "modifyObject",
    "delete": "deleteObject",
}

# ── 提交校验模板 ────────────────────────────────────────────────────────
# add 默认校验：必填字段 + name/编号类字段唯一
# update 默认校验：id 不为空 + 变更字段唯一（ignoreEmpty）
# delete 默认校验：id 不为空


def _build_default_criteria(
    action_type: str,
    parameters: List[Dict[str, Any]],
    object_def: Dict[str, Any],
) -> Dict[str, Any]:
    """根据 action_type 和参数自动生成 submissionCriteria。"""
    conditions: List[Dict[str, Any]] = []

    if action_type in ("update", "delete"):
        # id 必填
        conditions.append({
            "field": "id",
            "operator": "not_empty",
            "failureMessage": f"{object_def.get('name', '对象')} ID 不能为空！",
        })

    if action_type == "add":
        for param in parameters:
            if param.get("required"):
                conditions.append({
                    "field": param["name"],
                    "operator": "not_empty",
                    "failureMessage": f"{param.get('display_name', param['name'])} 不能为空！",
                })
        # name 字段自动加唯一校验
        if any(p["name"] == "name" for p in parameters):
            conditions.append({
                "field": "name",
                "operator": "unique",
                "failureMessage": f"{object_def.get('name', '对象')} 名称不能重复！",
            })

    if action_type == "update":
        for param in parameters:
            if param.get("required") and param["name"] != "id":
                continue  # update 时非 id 字段不做必填校验（允许部分更新）
        # name 字段唯一校验（ignoreEmpty）
        if any(p["name"] == "name" for p in parameters):
            conditions.append({
                "field": "name",
                "operator": "unique",
                "failureMessage": f"{object_def.get('name', '对象')} 名称不能重复！",
                "ignoreEmpty": True,
            })

    return {"logic": "AND", "conditions": conditions}


def _build_default_rules(
    action_type: str,
    parameters: List[Dict[str, Any]],
    object_def: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """根据 action_type 和参数自动生成 rules。"""
    rule_type = _ACTION_RULE_MAP.get(action_type)
    if not rule_type:
        raise ValueError(f"不支持 action_type: {action_type}，可选: add / update / delete")

    target_name = object_def.get("name", "对象")

    if rule_type == "createObject":
        property_updates = []
        for param in parameters:
            property_updates.append({
                "property": param["name"],
                "value": f"${param['name']}",
            })
        # 自动补时间戳字段（如果对象有这些字段的话）
        obj_props = {p["name"] for p in object_def.get("data_properties", [])}
        for ts_field in ("created_at", "updated_at"):
            if ts_field in obj_props and not any(u["property"] == ts_field for u in property_updates):
                property_updates.append({"property": ts_field, "value": "$now"})

        return [{
            "type": "createObject",
            "target": target_name,
            "propertyUpdates": property_updates,
        }]

    elif rule_type == "modifyObject":
        property_updates = []
        for param in parameters:
            if param["name"] == "id":
                continue  # id 在 where 里
            property_updates.append({
                "property": param["name"],
                "value": f"${param['name']}",
            })
        # 自动补 updated_at
        obj_props = {p["name"] for p in object_def.get("data_properties", [])}
        if "updated_at" in obj_props and not any(u["property"] == "updated_at" for u in property_updates):
            property_updates.append({"property": "updated_at", "value": "$now"})

        return [{
            "type": "modifyObject",
            "target": target_name,
            "propertyUpdates": property_updates,
            "where": [{"field": "id", "value": "$id"}],
        }]

    elif rule_type == "deleteObject":
        return [{
            "type": "deleteObject",
            "target": target_name,
            "where": [{"field": "id", "value": "$id"}],
        }]

    return []


# ── JSON 读写 ────────────────────────────────────────────────────────────

def _load_ontology() -> Dict[str, Any]:
    """加载本体 JSON 文件。"""
    if not os.path.exists(ONTOLOGY_FILE_PATH):
        raise FileNotFoundError(f"本体文件未找到: {ONTOLOGY_FILE_PATH}")
    with open(ONTOLOGY_FILE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_ontology(data: Dict[str, Any]) -> None:
    """保存本体 JSON 文件（原子写入：先写临时文件再替换）。"""
    tmp_path = ONTOLOGY_FILE_PATH + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, ONTOLOGY_FILE_PATH)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


# ── 请求 / 响应模型 ──────────────────────────────────────────────────────

class ParameterDef(BaseModel):
    name: str = Field(..., description="参数名（必须与 data_properties 中的 name 一致）")
    type: str = Field("string", description="参数类型：string / decimal / datetime / int")
    required: bool = Field(True, description="是否必填")
    display_name: Optional[str] = Field(None, description="显示名")


class ConditionDef(BaseModel):
    model_config = {"extra": "forbid"}
    field: str = Field(..., description="校验字段名")
    operator: Literal["not_empty", "unique", "exist", "==", "!="]
    value: Any = Field(None, description="比较值；支持 $参数名 引用")
    object_type_id: Optional[str] = Field(None, description="exist 校验的目标对象类型")
    failureMessage: str = Field("", description="校验失败提示")
    ignoreEmpty: Optional[bool] = Field(None, description="值为空时跳过校验")


class CriteriaDef(BaseModel):
    model_config = {"extra": "forbid"}
    logic: Literal["AND", "OR"] = "AND"
    conditions: List[ConditionDef] = Field(default_factory=list)


class RegisterActionRequest(BaseModel):
    name: str = Field(..., description="action 名称，如'新增产业信息'")
    action_type: str = Field(..., description="动作类型：add / update / delete")
    object_type_id: str = Field(..., description="目标对象类型 ID（来自 object_types）")
    parameters: Optional[List[ParameterDef]] = Field(None, description="参数定义列表，不传则自动从 data_properties 推导")
    submissionCriteria: Optional[CriteriaDef] = Field(None, description="提交校验规则，不传则自动生成")


class RegisterActionResponse(BaseModel):
    success: bool
    action_id: str
    action_name: str
    message: str
    auto_generated_fields: List[str] = Field(default_factory=list)


# ── API ───────────────────────────────────────────────────────────────────

@router.post("/registerAction", response_model=RegisterActionResponse)
def register_action(req: RegisterActionRequest):
    """
    注册一个新的业务 action。

    - 自动生成 action_id
    - 若未传 parameters，自动从 object_type 的 data_properties 推导
    - 若未传 submissionCriteria，自动生成基础校验规则
    - 根据 action_type 自动生成 rules（add→createObject, update→modifyObject, delete→deleteObject）
    """
    # 1. 加载本体
    ontology = _load_ontology()
    object_types = ontology.get("object_types", [])

    # 2. 校验 object_type_id 存在
    object_def = None
    for obj in object_types:
        if obj.get("id") == req.object_type_id:
            object_def = obj
            break
    if object_def is None:
        valid_ids = [f"{o.get('name')} ({o.get('id')})" for o in object_types[:20]]
        raise HTTPException(
            status_code=400,
            detail=f"object_type_id '{req.object_type_id}' 不存在。可用: {valid_ids}",
        )

    # 3. 校验 action_type 合法
    if req.action_type not in _ACTION_RULE_MAP:
        raise HTTPException(
            status_code=400,
            detail=f"action_type 必须为: {list(_ACTION_RULE_MAP.keys())}",
        )

    # 注册 action 本身不能扩大对象的写权限；缺省能力一律拒绝。
    capability = object_def.get("write_capability") or {}
    updatable_fields = {
        str(field) for field in (capability.get("updatable_fields") or [])
    }
    if req.action_type == "add" and not bool(capability.get("add", False)):
        raise HTTPException(status_code=403, detail="该对象未开放新增能力")
    if req.action_type == "delete" and not bool(capability.get("delete", False)):
        raise HTTPException(status_code=403, detail="该对象未开放删除能力")
    if req.action_type == "update" and not updatable_fields:
        raise HTTPException(status_code=403, detail="该对象未开放任何可更新字段")

    auto_fields: List[str] = []

    # 4. 自动推导 parameters（如果未传）
    if req.parameters is None:
        derived_params = []
        for prop in object_def.get("data_properties", []):
            if req.action_type == "update" and prop["name"] not in updatable_fields | {"id"}:
                continue
            if req.action_type == "delete" and prop["name"] != "id":
                continue
            derived_params.append(ParameterDef(
                name=prop["name"],
                type=prop.get("type", "string"),
                required=prop["name"] == "name" or prop["name"] == "id",
                display_name=prop.get("display_name", prop["name"]),
            ))
        req.parameters = derived_params
        auto_fields.append("parameters")

    # 5. 校验 parameters 中的字段在 data_properties 中存在
    valid_fields = {p["name"] for p in object_def.get("data_properties", [])}
    valid_fields.add("id")  # id 是隐式字段

    for param in req.parameters:
        if param.name not in valid_fields:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"参数 '{param.name}' 不在对象 '{object_def.get('name')}' "
                    f"的 data_properties 中。可用字段: {sorted(valid_fields)}"
                ),
            )
        if (req.action_type == "update" and param.name != "id"
                and param.name not in updatable_fields):
            raise HTTPException(
                status_code=403,
                detail=(f"字段 '{param.name}' 不在对象允许更新的字段中。"
                        f"可更新字段: {sorted(updatable_fields)}"),
            )
        if req.action_type == "delete" and param.name != "id":
            raise HTTPException(
                status_code=400,
                detail="删除 action 只允许声明 id 定位参数",
            )

    # 6. 自动推导 submissionCriteria（如果未传）
    if req.submissionCriteria is None:
        criteria_dict = _build_default_criteria(
            req.action_type,
            [p.model_dump() for p in req.parameters],
            object_def,
        )
        req.submissionCriteria = CriteriaDef(**criteria_dict)
        auto_fields.append("submissionCriteria")

    # 校验规则必须引用声明参数；禁止静默保存执行不了的规则。
    parameter_names = {p.name for p in req.parameters}
    if len(parameter_names) != len(req.parameters):
        raise HTTPException(status_code=400, detail="Action 参数名不能重复")
    if req.action_type in {"update", "delete"} and "id" not in parameter_names:
        raise HTTPException(status_code=400, detail="修改/删除 Action 必须声明 id 定位参数")
    if req.submissionCriteria.logic == "OR" and not req.submissionCriteria.conditions:
        raise HTTPException(status_code=400, detail="OR 条件组不能为空")
    for condition in req.submissionCriteria.conditions:
        if condition.field not in parameter_names:
            raise HTTPException(status_code=400, detail=f"规则字段 {condition.field} 未声明为参数")
        if condition.operator in {"==", "!="} and "value" not in condition.model_fields_set:
            raise HTTPException(status_code=400, detail="比较规则必须显式提供 value")
        if isinstance(condition.value, str) and condition.value.startswith("$"):
            if condition.value[1:] not in parameter_names | {"now", "uuid"}:
                raise HTTPException(status_code=400, detail="规则引用了未声明的参数")
        if condition.object_type_id and condition.object_type_id not in {o["id"] for o in object_types}:
            raise HTTPException(status_code=400, detail="规则引用的目标对象不存在")

    # 7. 自动生成 rules
    rules = _build_default_rules(
        req.action_type,
        [p.model_dump() for p in req.parameters],
        object_def,
    )
    auto_fields.append("rules")

    # 8. 生成 action_id
    action_id = str(uuid.uuid4()).replace("-", "")[:20]

    # 9. 构建 action 定义
    action_def = {
        "action_id": action_id,
        "name": req.name,
        "action_type": req.action_type,
        "pythonFunc": f"auto_{req.action_type}_{object_def.get('name', 'object')}",
        "object_type_id": req.object_type_id,
        "parameters": [p.model_dump(exclude_none=True) for p in req.parameters],
        "rules": rules,
        "submissionCriteria": req.submissionCriteria.model_dump(exclude_unset=True),
    }

    # 10. 写入 JSON
    if "action_types" not in ontology:
        ontology["action_types"] = []
    ontology["action_types"].append(action_def)
    _save_ontology(ontology)

    return RegisterActionResponse(
        success=True,
        action_id=action_id,
        action_name=req.name,
        message=f"已注册 action: {req.name}（{req.action_type}），action_id={action_id}",
        auto_generated_fields=auto_fields,
    )


# ── 对象类型查询 ──────────────────────────────────────────────────────────

class ObjectTypeSummary(BaseModel):
    id: str
    name: str
    table_name: Optional[str] = None
    property_count: int
    properties: List[Dict[str, Any]]  # [{name, type, display_name}]


@router.get("/objectTypes", response_model=List[ObjectTypeSummary])
def list_object_types():
    """
    列出所有可用对象类型及其属性摘要。

    供 Agent 了解可操作的对象，用于：
    - 注册 action 时选择 object_type_id
    - __auto__ 模式自动推导参数
    """
    ontology = _load_ontology()
    result = []
    for obj in ontology.get("object_types", []):
        props = []
        for p in obj.get("data_properties", []):
            props.append({
                "name": p.get("name"),
                "type": p.get("type", "string"),
                "display_name": p.get("display_name", p.get("name")),
            })
        result.append(ObjectTypeSummary(
            id=obj.get("id", ""),
            name=obj.get("name", ""),
            table_name=obj.get("data_source", {}).get("name"),
            property_count=len(props),
            properties=props,
        ))
    return result
