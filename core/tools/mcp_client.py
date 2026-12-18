"""
MCP 客户端适配层（stdio）。

职责：
- 从 llm.yaml 读取 mcp 配置
- 拉取 MCP tools 并转换为 OpenAI tools 结构
- 调用 MCP tool 并尽量还原为结构化结果
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import math
from contextvars import copy_context
from typing import Any

from config.llm_config import get_llm_config
from core.runtime.execution import checkpoint

# 独立线程池，用于在新事件循环中安全运行 MCP 的 anyio 代码
_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="mcp")


def _run_async(coro):
    """在线程中协作执行，等待协程、transport 和事件循环完成清理。

    不对 Future 设置硬等待期限：取消/超时必须先 unwind，调用方才能
    释放 session 锁和 in-flight 状态。阻塞或不响应取消的代码可能超期。
    请求取消只阻止后续派发，不中断已派发 I/O，也不抹掉其真实结果。
    """
    context = copy_context()

    async def _execute():
        try:
            # 在线程池排队期间发生的取消/截止时间也必须在执行前观察到。
            checkpoint("mcp.worker")
        except BaseException:
            coro.close()  # 尚未 await，避免泄漏未启动的协程。
            raise
        return await coro

    def _worker():
        # 包括 pending tasks、async generators 和本次 loop 的默认 executor。
        # 不 shutdown 所有调用共享的模块级 _executor。
        return asyncio.run(_execute())

    try:
        future = _executor.submit(context.run, _worker)
    except BaseException:
        coro.close()
        raise
    return future.result()


def is_mcp_enabled() -> bool:
    cfg = get_llm_config() or {}
    return str(cfg.get("tool_backend", "local")).lower() == "mcp"


def _get_mcp_cfg() -> dict:
    cfg = get_llm_config() or {}
    mcp = cfg.get("mcp") or {}
    command = str(mcp.get("command") or "python")
    args = mcp.get("args") or []
    env = mcp.get("env") or None
    timeout = mcp.get("timeout", 30)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise TypeError("mcp.timeout must be a positive finite number")
    try:
        timeout_sec = float(timeout)
    except OverflowError as exc:
        raise ValueError("mcp.timeout must be a positive finite number") from exc
    if not math.isfinite(timeout_sec) or timeout_sec <= 0:
        raise ValueError("mcp.timeout must be a positive finite number")
    return {
        "command": command,
        "args": args,
        "env": env,
        "timeout_sec": timeout_sec,
    }


def _to_dict(obj: Any) -> dict:
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        try:
            return obj.model_dump()
        except Exception:
            pass
    if hasattr(obj, "dict"):
        try:
            return obj.dict()
        except Exception:
            pass
    if hasattr(obj, "__dict__"):
        return dict(obj.__dict__)
    return {"value": str(obj)}


def _enrich_mcp_tool_definition(tool_def: dict) -> dict:
    """补强 MCP tool schema，避免外部工具描述过短导致 LLM 参数误填。"""
    fn = tool_def.get("function") or {}
    tool_name = fn.get("name")
    if tool_name == "func_execute":
        fn["description"] = (
            "执行业务动作：根据 action_id 和 FuncParams 执行增删改操作。"
            "优先使用 query_action 返回的 action_id；如果 query_action 返回空，"
            "但用户明确要求新增/删除/修改数据，且 semantic_retrieval 返回了目标实体 properties，"
            "可以将 action_id 设为 '__auto__'，FuncParams 使用 properties[].field 对应的字段名。"
            "缺少字段值时必须先追问用户，不要编造。"
        )
        parameters = fn.setdefault("parameters", {"type": "object", "properties": {}})
        properties = parameters.setdefault("properties", {})
        action_id_schema = properties.setdefault("action_id", {"type": "string"})
        action_id_schema["description"] = "query_action 返回的 action_id；自动推导兜底时传 '__auto__'。"
        func_params_schema = properties.setdefault("FuncParams", {"type": "object"})
        func_params_schema["description"] = (
            "业务执行参数。正常模式下 key 来自 query_action 返回的 parameters[].name；"
            "action_id='__auto__' 时 key 来自 semantic_retrieval 返回的目标实体 properties[].field。"
        )
        parameters["required"] = ["action_id", "FuncParams"]
        parameters["additionalProperties"] = False
        return tool_def

    if tool_name != "query_action":
        return tool_def

    fn["description"] = (
        "查询业务动作规则：根据实体和动作类型查找可触发 action。"
        "action_type 必须使用后端枚举值，不能把中文意图直译成其他英文词。"
        "映射规则：新增/新建/创建/添加/录入/插入 => add；"
        "修改/更新/变更/编辑 => update；"
        "删除/移除/注销 => delete；"
        "查询/查看/检索/列表/搜索 => read。"
        "例如用户说'新建企业'或'创建企业'时，必须传 action_type='add'，禁止传 create。"
    )

    parameters = fn.setdefault("parameters", {"type": "object", "properties": {}})
    properties = parameters.setdefault("properties", {})
    entities_schema = properties.setdefault("entities", {"type": "array", "items": {"type": "string"}})
    entities_schema["description"] = "本体实体名称列表，例如 ['企业']；不要传实体实例值。"

    action_type_schema = properties.setdefault("action_type", {"type": "string"})
    action_type_schema.update({
        "type": "string",
        "enum": ["add", "update", "delete", "read"],
        "description": (
            "规则类型枚举。新增/新建/创建/添加必须传 add；"
            "修改/更新传 update；删除传 delete；查询/列表传 read。"
            "禁止传 create、insert、new、modify、edit、remove、query、select。"
        ),
    })
    parameters["additionalProperties"] = False
    return tool_def


async def _list_tools_async() -> list[dict]:
    checkpoint("mcp.list.entry")
    mcp_cfg = _get_mcp_cfg()

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server_params = StdioServerParameters(
        command=mcp_cfg["command"],
        args=mcp_cfg["args"],
        env=mcp_cfg["env"],
    )

    # timeout 必须在 transport 外层，异常只在 session/transport unwind 后返回。
    async with asyncio.timeout(mcp_cfg["timeout_sec"]), stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            checkpoint("mcp.initialize")
            await session.initialize()
            checkpoint("mcp.list.dispatch")
            result = await session.list_tools()
            result_dict = _to_dict(result)
            tools = result_dict.get("tools")
            if tools is None and hasattr(result, "tools"):
                tools = getattr(result, "tools")
            tools = tools or []

            converted = []
            for t in tools:
                td = _to_dict(t)
                name = td.get("name")
                if not name:
                    continue
                description = td.get("description", "")
                schema = td.get("inputSchema") or td.get("input_schema")
                if not schema:
                    schema = {"type": "object", "properties": {}}
                converted.append(_enrich_mcp_tool_definition({
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": description,
                        "parameters": schema,
                    },
                }))
            return converted


def get_mcp_tools_list() -> list[dict]:
    checkpoint("mcp.list.entry")
    return _run_async(_list_tools_async())


def _parse_tool_result_payload(result_obj: Any) -> Any:
    def _unwrap_result(value: Any) -> Any:
        current = value
        while isinstance(current, dict) and isinstance(current.get("result"), str):
            try:
                current = json.loads(current["result"])
            except Exception:
                break
        return current

    rd = _to_dict(result_obj)
    if "result" in rd and isinstance(rd.get("result"), str):
        try:
            parsed = json.loads(rd["result"])
            return _unwrap_result(parsed)
        except Exception:
            pass

    if rd.get("structuredContent") is not None:
        return _unwrap_result(rd["structuredContent"])
    if rd.get("structured_content") is not None:
        return _unwrap_result(rd["structured_content"])

    content = rd.get("content") or []
    if not isinstance(content, list):
        return _unwrap_result(rd)

    text_chunks: list[str] = []
    json_chunks: list[Any] = []
    for item in content:
        item_dict = _to_dict(item)
        item_type = item_dict.get("type")
        if item_type == "text":
            text_chunks.append(str(item_dict.get("text", "")))
        elif item_type in ("json", "resource"):
            if "json" in item_dict:
                json_chunks.append(item_dict["json"])

    if json_chunks:
        return json_chunks[0] if len(json_chunks) == 1 else json_chunks
    if text_chunks:
        text = "\n".join([t for t in text_chunks if t])
        try:
            parsed = json.loads(text)
            return _unwrap_result(parsed)
        except Exception:
            return {"text": text}

    return _unwrap_result(rd)


async def _call_tool_async(tool_name: str, params: dict) -> Any:
    checkpoint("mcp.call.entry")
    mcp_cfg = _get_mcp_cfg()

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server_params = StdioServerParameters(
        command=mcp_cfg["command"],
        args=mcp_cfg["args"],
        env=mcp_cfg["env"],
    )

    # 协作式超时而非硬超时，清理可超过 timeout_sec。超时可能发生在远程
    # 写入已提交但响应未收到时：结果未知，不代表回滚，禁止在此自动重试。
    async with asyncio.timeout(mcp_cfg["timeout_sec"]), stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            checkpoint("mcp.initialize")
            await session.initialize()
            checkpoint("mcp.call.dispatch")
            result = await session.call_tool(tool_name, params or {})
            # 不再 checkpoint：真实写入结果必须先交还上层持久化。
            rd = _to_dict(result)
            if rd.get("isError") or rd.get("is_error"):
                payload = _parse_tool_result_payload(result)
                raise RuntimeError(f"MCP tool 调用失败: {tool_name}, detail={payload}")
            return _parse_tool_result_payload(result)


def call_mcp_tool(tool_name: str, params: dict) -> Any:
    checkpoint("mcp.call.entry")
    return _run_async(_call_tool_async(tool_name, params))
