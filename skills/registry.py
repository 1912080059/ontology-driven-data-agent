"""
技能注册表 —— 纯 Agent 模式

每个技能只包含：
- tool_def: 标准 OpenAI function calling 格式（含丰富 description）
- run: 执行入口 (params: dict) -> dict

LLM 完全自主决定调用顺序，代码层不做流程编排。
"""
from __future__ import annotations

import json
import pathlib
from typing import Any

from skills.add_action.add_action import AddActionSkill
from skills.semantic_retrieval.semantic_retrieval import SemanticRetrievalSkill
from skills.query_data.query_data import QueryDataSkill
from skills.handle_data.handle_data import HandleDataSkill
from skills.query_action.query_action import QueryActionSkill
from skills.func_execute.func_execute import FuncExecuteSkill
from skills.list_entities.list_entities import ListEntitiesSkill

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  执行适配层
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _run_semantic_retrieval(params: dict) -> dict:
    return SemanticRetrievalSkill.run(params.get("entities", []))


def _run_query_data(params: dict) -> dict:
    return QueryDataSkill.run(params)


def _run_handle_data(params: dict) -> dict:
    return HandleDataSkill.run(params)


def _run_query_action(params: dict) -> dict:
    return QueryActionSkill.run(params.get("entities", []), params.get("action_type", ""))


def _run_func_execute(params: dict) -> dict:
    return FuncExecuteSkill.run(params)


def _run_list_entities(params: dict) -> dict:
    return ListEntitiesSkill.run(params)


def _run_add_action(params: dict) -> dict:
    return AddActionSkill.run(params)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  JSON Schema 子定义
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

_NODE_PROPERTY_SCHEMA = {
    "type": "object",
    "properties": {
        "field": {"type": "string", "description": "属性字段名"},
        "comment": {"type": "string", "description": "属性描述"},
        "type": {"type": "string", "description": "数据类型，如 string/decimal/datetime/date"},
    },
    "required": ["field", "comment", "type"],
}

_NODE_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "节点（实体）名称"},
        "properties": {
            "type": "array",
            "items": _NODE_PROPERTY_SCHEMA,
            "description": "该节点拥有的属性列表（必须从 semantic_retrieval 原样复制，不可省略）",
        },
    },
    "required": ["name", "properties"],
}

_VALID_PATH_SCHEMA = {
    "type": "object",
    "properties": {
        "nodes": {"type": "array", "items": _NODE_SCHEMA, "description": "路径上所有节点（含完整 properties）"},
        "edges": {"type": "array", "items": {"type": "string"}, "description": "边类型名称列表"},
        "edge_dirs": {"type": "array", "items": {"type": "string", "enum": ["forward", "backward"]}, "description": "每条边的方向"},
        "hops": {"type": "integer", "description": "路径跳数"},
        "path": {"type": "string", "description": "路径文本描述，如 企业→关系→产品"},
    },
    "required": ["nodes", "edges", "edge_dirs", "hops", "path"],
}

_WHERE_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "key": {"type": "string", "description": "过滤字段，格式：实体.字段名"},
        "operator": {
            "type": "string",
            "enum": ["=", ">", "<", "like"],
            "description": "比较运算符：= 等于，> 大于，< 小于，like 模糊匹配",
        },
        "value": {"description": "过滤值"},
    },
    "required": ["key", "operator", "value"],
}

_ORDER_BY_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "field": {"type": "string", "description": "排序字段，格式：实体.属性"},
        "direction": {"type": "string", "enum": ["asc", "desc"], "description": "排序方向"},
    },
    "required": ["field", "direction"],
}

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  SKILL_REGISTRY
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

SYSTEM_SKILL_NAMES: set[str] = set()


def _run_inspect_paths_stub(params: dict) -> dict:
    """inspect_paths 占位实现：真实逻辑在 AgentLoop 内拦截（读句柄缓存），不会走到这里。"""
    return {"success": False, "duration_ms": 0,
            "error": "inspect_paths 由 Agent 服务端处理，当前运行环境未提供句柄缓存。"}


SKILL_REGISTRY: dict[str, dict[str, Any]] = {
    "list_entities": {
        "tool_def": {
            "type": "function",
            "function": {
                "name": "list_entities",
                "description": (
                    "列出所有可用对象类型及其属性：返回本体中所有 entity 的 id、name、table_name、"
                    "property_count 和 properties 列表。"
                    "适用场景："
                    "  - add_action 注册前确认目标 object_type_id"
                    "  - __auto__ 模式执行前确认对象字段"
                    "  - 用户问'有哪些实体/表/对象类型'时"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "可选，本体实体类型接口地址。不传则使用默认 /objectTypes。",
                        },
                        "timeout": {
                            "type": "integer",
                            "description": "可选，请求超时时间，单位秒。",
                        },
                    },
                    "additionalProperties": False,
                },
            },
        },
        "run": _run_list_entities,
    },

    "semantic_retrieval": {
        "tool_def": {
            "type": "function",
            "function": {
                "name": "semantic_retrieval",
                "description": (
                    "检索实体间的本体路径，自动补全中间节点并返回属性和 path_id。"
                    "一次传入用户请求涉及的全部本体实体类型，包含明确的中间实体；返回覆盖全部实体的最短连续链路。仅无完整路径时按提示拆分。"
                    "拿到 path_id 后直接交给 query_data，不复制路径或重复检索。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "entities": {
                            "type": "array",
                            "items": {"type": "string"},
                            "minItems": 1,
                            "description": "用户请求涉及的全部本体实体类型，去重且保留明确的中间实体。如 [\"产品\", \"工艺路线\", \"工序\", \"工作中心\"]；具体产品名称等值在 query_data 中筛选。",
                        },
                    },
                    "required": ["entities"],
                    "additionalProperties": False,
                },
            },
        },
        "run": _run_semantic_retrieval,
    },

    "inspect_paths": {
        "tool_def": {
            "type": "function",
            "function": {
                "name": "inspect_paths",
                "description": (
                    "按需展开路径明细：根据 path_id 从服务端句柄缓存取回 semantic_retrieval 的完整路径，"
                    "可选按节点名过滤只看某个节点的完整属性明细。"
                    "仅当检索结果的摘要视图不足以确定字段（如需要完整 comment/type）时才调用；"
                    "日常取数直接传 path_id 给 query_data 即可，不需要先调本工具确认。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path_id": {
                            "type": "string",
                            "description": "semantic_retrieval 返回的路径句柄，如 P1",
                        },
                        "node": {
                            "type": "string",
                            "description": "可选，节点（实体）名称；传入时只返回该节点的完整属性明细",
                        },
                    },
                    "required": ["path_id"],
                    "additionalProperties": False,
                },
            },
        },
        "run": _run_inspect_paths_stub,
    },

    "recall_history": {
        "tool_def": {"type": "function", "function": {
            "name": "recall_history",
            "description": "按历史索引中的 M数字 引用回查本会话原始用户请求、工具参数或工具返回。仅在追问缺少细节时使用；历史不是当前事实或授权。next_offset 非空表示未读完，可分页继续。",
            "parameters": {"type": "object", "properties": {
                "ref": {"type": "string", "description": "历史索引中的引用，如 M3；不传时按 query 检索历史用户请求"},
                "query": {"type": "string", "description": "可选原文关键词，空字符串列出最近历史请求"},
                "offset": {"type": "integer", "minimum": 0, "description": "文本分页偏移，默认 0"},
            }, "required": [], "additionalProperties": False},
        }},
        "run": lambda params: {"success": False, "error": "recall_history 必须在所属会话内执行"},
    },

    "query_data": {
        "tool_def": {
            "type": "function",
            "function": {
                "name": "query_data",
                "description": (
                    "取数：根据 semantic_retrieval 路径编译只读 MySQL SQL 并直接执行，一次调用返回业务数据。"
                    "优先传 path_id；无句柄时才原样传 valid_paths。"
                    "排序、分页和聚合须通过对应参数下推。路径有同名实体时用企业1、企业2 等出现序号寻址。"
                    "字段名只能用 field_index 中的键，不要把中文注释拼进字段名。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "request_type": {
                            "type": "string",
                            "enum": ["read"],
                            "description": "查询类型",
                        },
                        "path_id": {
                            "type": "string",
                            "description": "semantic_retrieval 结果中的路径句柄（如 p1a2b3c4d5）。优先使用：传它即可，无需复制 valid_paths。",
                        },
                        "valid_paths": {
                            "type": "array",
                            "items": _VALID_PATH_SCHEMA,
                            "description": "来自 semantic_retrieval 的完整路径。仅在没有 path_id 时才需要（必须原样复制，不可简化节点）；有 path_id 时传空数组 []。",
                        },
                        "where": {
                            "type": "array",
                            "items": _WHERE_ITEM_SCHEMA,
                            "description": "过滤条件，无条件时传空数组 []",
                        },
                        "output": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "需要返回的属性列表，格式：实体.属性。只放回答问题所必需的列：问题问几个要素就输出几列，"
                                "不多不少；用于筛选的字段不要再放进 output。不要额外输出主键/外键 id，"
                                "除非问题明确问编号/单号（如 document_no、invoice_no、id）。"
                                "问是谁/哪家/哪款时输出 name；需要聚合时只放聚合字段，不要重复进 output。"
                                "路径中同名实体出现多次时用序号区分，如 企业1.name（第1个）、企业2.name（第2个）。"
                            ),
                        },
                        "order_by": {
                            "type": "array",
                            "items": _ORDER_BY_ITEM_SCHEMA,
                            "description": "排序字段（可选）",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "返回条数限制（可选）",
                        },
                        "offset": {
                            "type": "integer",
                            "description": "偏移量（可选）",
                        },
                        "page": {
                            "type": "integer",
                            "description": "页码（可选，与 page_size 配合）",
                        },
                        "page_size": {
                            "type": "integer",
                            "description": "每页条数（可选）",
                        },
                        "group_by": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "分组字段（可选），格式：实体.属性；与 aggregations 配合使用，对应 SQL GROUP BY",
                        },
                        "aggregations": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "func": {
                                        "type": "string",
                                        "enum": ["count", "sum", "avg", "max", "min"],
                                        "description": "聚合函数",
                                    },
                                    "field": {
                                        "type": "string",
                                        "description": "聚合字段，格式：实体.属性；count 可省略表示 COUNT(*)",
                                    },
                                    "alias": {
                                        "type": "string",
                                        "description": "结果列别名（可选）",
                                    },
                                },
                                "required": ["func"],
                            },
                            "description": "聚合计算（可选），如求和/计数/平均；有统计意图时必须使用，不要交给 handle_data",
                        },
                        "include_synthetic": {
                            "type": "boolean",
                            "description": "是否包含 syn_ 前缀的合成演示数据，默认 false；仅调试演示数据时开启",
                        },
                    },
                    "required": ["request_type", "where", "output"],
                    "additionalProperties": False,
                },
            },
        },
        "run": _run_query_data,
    },

    "handle_data": {
        "tool_def": {
            "type": "function",
            "function": {
                "name": "handle_data",
                "description": (
                    "轻量数据后处理：对 query_data 返回的数据做补充整理。"
                    "适用场景（仅限以下情况）："
                    "  - query_data 返回后，需要额外处理（如去重、分组、简单计算）"
                    "  - 用户要求的数据格式与 SQL 返回不一致"
                    "⚠️ 排序和分页应优先在 query_data 的 order_by/limit 完成，不要用此工具。"
                    "⚠️ 此工具是兜底方案，优先让 SQL 层完成数据处理。"
                    "✅ 数据传递：优先传 query_data 结果中的 result_id（服务端持有全量数据，"
                    "只传这一个短字符串）；仅当没有 result_id 时才复制数据行到 list。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "handle_type": {
                            "type": "string",
                            "enum": ["asc", "desc", "filter", "dedup", "paginate", "sum", "max", "min", "avg", "group", "range", "add", "subtract"],
                            "description": "处理类型",
                        },
                        "attributes": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "需要处理的字段名列表",
                        },
                        "result_id": {
                            "type": "string",
                            "description": "query_data 结果中的 result_id 句柄（如 \"R1\"）。优先使用：服务端会自动展开为全量数据行，此时 list 传空数组 []。",
                        },
                        "list": {
                            "type": "array",
                            "items": {"type": "object"},
                            "description": "待处理的数据列表（来自 query_data 的 data）。仅在没有 result_id 时才需要；有 result_id 时传空数组 []。",
                        },
                    },
                    "required": ["handle_type", "attributes"],
                    "additionalProperties": False,
                },
            },
        },
        "run": _run_handle_data,
    },

    "query_action": {
        "tool_def": {
            "type": "function",
            "function": {
                "name": "query_action",
                "description": (
                    "查询写操作定义：仅为新增、修改、删除数据查找可执行 action。"
                    "适用场景："
                    "  - 用户明确要求新增、修改或删除数据"
                    "  - 调用 func_execute 前获取 action_id 和参数定义"
                    "禁止场景：纯查询、统计、列表、关联分析，以及 query_data 成功之后。"
                    "纯读任务不得调用本工具。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "entities": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "本次查询涉及的实体名称列表",
                        },
                        "action_type": {
                            "type": "string",
                            "enum": ["add", "update", "delete"],
                            "description": (
                                "查询的规则类型。新增/新建/创建/添加必须传 add；"
                                "修改/更新传 update；删除传 delete。"
                                "禁止传 create、insert、new、modify、edit、remove、query、select。"
                            ),
                        },
                    },
                    "required": ["entities"],
                    "additionalProperties": False,
                },
            },
        },
        "run": _run_query_action,
    },

    "func_execute": {
        "tool_def": {
            "type": "function",
            "function": {
                "name": "func_execute",
                "description": (
                    "执行业务动作：当需要新增、删除、修改数据时调用。"
                    "适用场景："
                    "  - 用户明确要求'新增XX'、'删除XX'、'修改XX'"
                    "触发条件：调用 query_action 获取对应 action。"
                    "query_action 会返回手写 action，或在写能力声明允许时返回 action_id='__auto__' 的合成候选；"
                    "选中 '__auto__' 候选时需在 FuncParams 额外补充 __object_type_id__ 与 __action_type__（取候选同名字段）。"
                    "⚠️ 必须将用户提供的业务参数填入 FuncParams，"
                    "FuncParams 的 key 名参考 query_action 返回的 parameters 数组中每项的 name 字段，"
                    "value 从用户输入中提取。"
                    "⚠️ 此工具执行后应返回操作结果给用户。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action_id": {
                            "type": "string",
                            "description": "来自 query_action 返回的 action_id；选中 query_action 合成的 '__auto__' 候选时传 '__auto__'。",
                        },
                        "FuncParams": {
                            "type": "object",
                            "description": (
                                "业务函数的实际执行参数。key 必须与 query_action 返回的 parameters 数组中每项的 name 一一对应，"
                                "value 从用户输入中提取。"
                                "若 action_id='__auto__'，还须额外补充 __object_type_id__（取候选 object_type_id）"
                                "与 __action_type__（取候选 action_type）。"
                                "示例：query_action 返回 parameters: [{\"name\":\"name\",\"type\":\"string\",\"required\":true}, {\"name\":\"legal_person_id\",...}]，"
                                "用户说'新建企业aaa 法人PER001 行业IND001'，"
                                "则 FuncParams 应为 {\"name\":\"aaa\", \"legal_person_id\":\"PER001\", \"industry_id\":\"IND001\"}"
                            ),
                            "additionalProperties": True,
                        },
                        "precondition": {
                            "type": "object",
                            "description": (
                                "可选。条件写操作的原子前置校验（与写操作同一事务内执行）。"
                                "当写操作带有前提条件（如'如果没有未完成订单就删除XX'）时必须使用，"
                                "禁止先查询再决定是否写（非原子）。"
                                "sql 必须是单条 SELECT；expect='empty' 表示查询结果为空才执行，"
                                "'non_empty' 表示非空才执行。"
                            ),
                            "properties": {
                                "sql": {"type": "string", "description": "单条 SELECT 校验语句"},
                                "expect": {"type": "string", "enum": ["empty", "non_empty"]},
                            },
                            "required": ["sql", "expect"],
                            "additionalProperties": False,
                        },
                    },
                    "required": ["action_id", "FuncParams"],
                    "additionalProperties": False,
                },
            },
        },
        "run": _run_func_execute,
    },

    "add_action": {
        "tool_def": {
            "type": "function",
            "function": {
                "name": "add_action",
                "description": (
                    "注册新的业务动作规则：当需要为某个实体新增可复用的增删改 action 时调用。"
                    "触发场景：query_action 返回空，但你希望通过注册 action 让后续调用可复用。"
                    "注意：普通'新增一条数据'不是注册 action，用 func_execute（优先 query_action，无结果时用 __auto__ 兜底）；"
                    "只有'给产业实体配置新增功能'这类能力配置请求才调用此工具。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "action 名称，如 新增产业信息"},
                        "action_type": {
                            "type": "string",
                            "enum": ["add", "update", "delete"],
                            "description": "动作类型：add / update / delete。",
                        },
                        "object_type_id": {
                            "type": "string",
                            "description": "目标对象类型 ID，从 list_entities 返回结果中获取。",
                        },
                        "parameters": {
                            "type": "array",
                            "description": "可选，动作执行参数定义列表。不传则后端自动从 data_properties 推导。",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string", "description": "参数字段名（必须与目标对象 data_properties 一致）"},
                                    "type": {"type": "string", "description": "参数类型，如 string/decimal/date"},
                                    "required": {"type": "boolean", "description": "是否必填"},
                                },
                                "required": ["name", "type", "required"],
                                "additionalProperties": True,
                            },
                        },
                        "submissionCriteria": {
                            "type": "object",
                            "description": "可选，由后端执行的提交校验。格式 {logic: AND或OR, conditions: [{field: 已声明参数名, operator: not_empty/unique/exist/==/!=, value: 比较值, failureMessage: 失败说明}]}。==/!= 必须提供 value，可引用 $参数名；exist 可指定 object_type_id。输入参数规则不等于数据库当前状态前置条件。",
                            "additionalProperties": True,
                        },
                    },
                    "required": ["name", "action_type", "object_type_id"],
                    "additionalProperties": False,
                },
            },
        },
        "run": _run_add_action,
    },
}


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  公共 API
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def get_tools_list(include_system: bool = False) -> list[dict]:
    """返回所有可供 LLM 使用的 tools 定义列表（用于 API 的 tools 参数）。"""
    return [
        info["tool_def"]
        for name, info in SKILL_REGISTRY.items()
        if include_system or name not in SYSTEM_SKILL_NAMES
    ]


def get_skills_section() -> str:
    """生成供 LLM 系统提示阅读的技能摘要文本。"""
    lines = []
    for name, info in SKILL_REGISTRY.items():
        if name in SYSTEM_SKILL_NAMES:
            continue
        func_def = info["tool_def"]["function"]
        lines.append(f"- **{name}**：{func_def['description']}")
    return "\n".join(lines)


def get_react_skills_section() -> str:
    """生成 ReAct 模式下供 LLM 阅读的工具说明。"""
    lines = []
    for name, info in SKILL_REGISTRY.items():
        func_def = info["tool_def"]["function"]
        schema = func_def.get("parameters", {})
        lines.append(
            f"### {name}\n"
            f"说明：{func_def['description']}\n"
            f"Action Input JSON Schema:\n"
            f"{json.dumps(schema, ensure_ascii=False, indent=2)}"
        )
    return "\n\n".join(lines)


# ── 技能层文档：按需加载各技能的 md 说明（参数出错时注入） ──────────────── #

_SKILLS_ROOT = pathlib.Path(__file__).parent

_SKILL_MD_PATHS: dict[str, pathlib.Path] = {
    "list_entities":      _SKILLS_ROOT / "list_entities"      / "list_entities.md",
    "semantic_retrieval": _SKILLS_ROOT / "semantic_retrieval" / "semantic_retrieval.md",
    "inspect_paths":     _SKILLS_ROOT / "inspect_paths"     / "inspect_paths.md",
    "query_data":        _SKILLS_ROOT / "query_data"        / "query_data.md",
    "handle_data":       _SKILLS_ROOT / "handle_data"       / "handle_data.md",
    "query_action":      _SKILLS_ROOT / "query_action"      / "query_action.md",
    "func_execute":      _SKILLS_ROOT / "func_execute"      / "func_execute.md",
    "add_action":        _SKILLS_ROOT / "add_action"        / "add_action.md",
}


def get_skill_prompt(skill_name: str) -> str:
    """按需加载指定技能的 md 文档，用于参数出错时动态注入纠错。"""
    path = _SKILL_MD_PATHS.get(skill_name)
    if path and path.exists():
        return path.read_text(encoding="utf-8")
    return f"（未找到技能 {skill_name} 的参数说明文件）"
