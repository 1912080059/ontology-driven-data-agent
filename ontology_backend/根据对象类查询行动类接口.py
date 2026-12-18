import json
import pathlib
from copy import deepcopy
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional

router = APIRouter()


# 1. 请求模型保持不变（接收名字列表）
class QueryRequest(BaseModel):
    entities: List[str]
    action_type: Optional[str] = ""  # 改为可选，默认空字符串


class ActionTypeOut(BaseModel):
    action_id: str
    name: str
    object_type_id: str
    condition: Optional[Dict] = {}  # 改为可选，默认空字典
    pythonFunc: Optional[str] = ""  # 改为可选，默认空字符串
    action_type: Optional[str] = ""  # 改为可选，默认空字符串
    parameters: Optional[Any] = {}  # 支持dict或list，兼容原始数据
    submissionCriteria: Dict[str, Any] = Field(default_factory=dict)
    effects: List[Dict[str, Any]] = Field(default_factory=list)



# 3. 数据加载与预处理
DATA_FILE_PATH = pathlib.Path(__file__).resolve().with_name("SupplyChain（供应链）.json")
GLOBAL_DATA = None
NAME_TO_ID_MAP = {}  # 全局映射表：名字 -> ID
ID_TO_NAME_MAP = {}  # 新增：全局映射表：ID -> 名字 (用于反向查找)


def load_data():
    global NAME_TO_ID_MAP, ID_TO_NAME_MAP
    NAME_TO_ID_MAP = {}
    ID_TO_NAME_MAP = {}
    with open(DATA_FILE_PATH, 'r', encoding='utf-8') as f:
        data = json.load(f)

        # --- 关键步骤：构建名字到ID的映射 ---
        # 遍历 object_types，建立 {name: id} 和 {id: name} 的���典
        for obj_type in data.get('object_types', []):
            name = obj_type.get('name')
            obj_id = obj_type.get('id')
            if name and obj_id:
                NAME_TO_ID_MAP[name] = obj_id
                ID_TO_NAME_MAP[obj_id] = name  # 建立反向映射

        return data


# 初始化加载
GLOBAL_DATA = load_data()


# --- 写能力声明 → __auto__ 候选合成辅助 ---

# 手写 action_type 归一化：modify 与 update 视为同一写语义
_UPDATE_ALIASES = {"update", "modify"}
_ACTION_TYPE_LABEL = {"add": "新增", "update": "修改", "delete": "删除"}


def _normalize_action_type(action_type: Optional[str]) -> str:
    at = (action_type or "").strip()
    return "update" if at in _UPDATE_ALIASES else at


def _get_write_capability(obj: Dict[str, Any]) -> Dict[str, Any]:
    """读取对象写能力声明；缺省安全默认（默认拒绝）。"""
    cap = obj.get("write_capability") or {}
    fields = cap.get("updatable_fields") or []
    if not isinstance(fields, list):
        fields = []
    return {
        "add": bool(cap.get("add", False)),
        "delete": bool(cap.get("delete", False)),
        "updatable_fields": [str(f) for f in fields],
    }


def _synth_auto_parameters(obj: Dict[str, Any], action_type: str) -> List[Dict[str, Any]]:
    """为合成的 __auto__ 候选推导参数名，供 Agent 知晓需填字段。"""
    props = obj.get("data_properties", [])
    if action_type == "delete":
        return [{"name": "id", "type": "string", "required": True}]
    if action_type == "update":
        cap = _get_write_capability(obj)
        allowed = set(cap["updatable_fields"]) | {"id"}
        return [{"name": p["name"], "type": p.get("type", "string"),
                 "required": p["name"] == "id"}
                for p in props if p["name"] in allowed]
    # add：输入全集，name 必填
    return [{"name": p["name"], "type": p.get("type", "string"),
             "required": p["name"] == "name"} for p in props]


@router.post("/queryAction")
async def query_by_object_type(request: QueryRequest):
    global GLOBAL_DATA
    GLOBAL_DATA = load_data()

    # --- 第一步：名字转ID ---
    # 存储转换后的 ID 列表
    target_ids = []
    for entity_name in request.entities:
        if entity_name in NAME_TO_ID_MAP:
            target_ids.append(NAME_TO_ID_MAP[entity_name])
        else:
            # 可选：如果某个名字找不到ID，可以记录日志或忽略
            print(f"警告：未找到实体 '{entity_name}' 对应的 ID")

    if not target_ids:
        return {"message": "传入的实体名称在本体中未找到对应ID", "data": []}

    # --- 第二步：根据ID和action_type查询行为（手写 action 优先） ---
    action_types = GLOBAL_DATA.get('action_types', [])
    if request.action_type:
        req_norm = _normalize_action_type(request.action_type)
        result = [item for item in action_types
                  if item.get('object_type_id') in target_ids
                  and _normalize_action_type(item.get('action_type')) == req_norm]
    else:
        result = [item for item in action_types if item.get('object_type_id') in target_ids]

    # --- 第三步：数据后处理（手写 action 的 condition 归一化）---
    processed_result = []
    for item in result:
        item_copy = deepcopy(item)
        item_copy['effects'] = [
            {"type": rule.get("type"), "target": rule.get("target"),
             "fields": [p.get("property") for p in rule.get("propertyUpdates", [])]}
            for rule in item_copy.get("rules", [])
        ]
        condition = item_copy.get('condition', {})
        if isinstance(condition, dict) and 'object_type_id' in condition:
            obj_id = condition['object_type_id']
            obj_name = ID_TO_NAME_MAP.get(obj_id, obj_id)
            condition['entity'] = obj_name
            del condition['object_type_id']
            item_copy['condition'] = condition
        processed_result.append(item_copy)

    # --- 第四步：无手写 action 时依写能力声明合成 __auto__ 候选 ---
    # 手写优先：仅对未被手写覆盖的 (对象, 动作) 补充合成候选，不覆盖已存在手写定义。
    covered: Dict[str, set] = {}
    for item in result:
        covered.setdefault(item.get('object_type_id'), set()).add(
            _normalize_action_type(item.get('action_type')))

    obj_by_id = {o.get('id'): o for o in GLOBAL_DATA.get('object_types', [])}
    requested_norm = _normalize_action_type(request.action_type) if request.action_type else None
    synthesized = []
    for oid in target_ids:
        obj = obj_by_id.get(oid)
        if not obj:
            continue
        cap = _get_write_capability(obj)
        cov = covered.get(oid, set())
        candidate_types = []
        if cap['add']:
            candidate_types.append('add')
        if cap['updatable_fields']:
            candidate_types.append('update')
        if cap['delete']:
            candidate_types.append('delete')
        for at in candidate_types:
            if at in cov:
                continue  # 手写优先，不覆盖
            if requested_norm and at != requested_norm:
                continue
            synthesized.append({
                "action_id": "__auto__",
                "name": f"自动{_ACTION_TYPE_LABEL[at]}_{obj.get('name')}",
                "object_type_id": oid,
                "condition": {},
                "pythonFunc": "",
                "action_type": at,
                "parameters": _synth_auto_parameters(obj, at),
            })

    processed_result.extend(synthesized)

    if not processed_result:
        return {"message": "未找到匹配的行为数据", "data": []}

    # --- 第五步：序列化并返回 ---
    filtered_result = [ActionTypeOut(**item) for item in processed_result]

    return {"message": "查询成功", "data": filtered_result}
