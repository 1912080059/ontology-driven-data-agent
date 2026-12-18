"""
工具执行器 —— 统一处理 skill 调用、结果格式化、错误处理

代码只负责执行，不做流程判断。
"""
from __future__ import annotations

import json
import time
from typing import Any

from core.observability.logger import setup_logger
from core.observability.trace import result_summary, summarize_params
from core.runtime.execution import ExecutionStopped
from skills.registry import SKILL_REGISTRY, get_skill_prompt

logger = setup_logger("tool_executor")

_PREVIEW_LIMIT = 600   # SSE 预览字符长度上限

# 只沿已知包装的 data 链检查状态；不能递归扫描数据行/分组字典。
_RESULT_ENVELOPE_KEYS = frozenset({
    "success", "code", "error", "error_code", "error_msg", "message",
    "data", "detail", "hint", "duration_ms", "http_status",
    "count", "handle_type", "supported", "sql", "pushdown", "source", "url",
})


def _tool_result_failure(result: Any) -> dict | None:
    """返回明确失败的包装，未声明状态的合法结果保持兼容。

    顶层 success/code/error 为状态协议，失败信号优先于 success=True。
    嵌套只识别已知包装字段组成的字典，且需 data 或错误/状态伴随字段；
    单独的 success 列、带业务列的对象、列表中的行均不当作状态。
    """
    payload = result
    seen: set[int] = set()
    failure = None
    while isinstance(payload, dict) and id(payload) not in seen:
        seen.add(id(payload))
        code = payload.get("code")
        if (("success" in payload and not payload["success"])
                or (isinstance(code, int) and code >= 400)
                or payload.get("error") or payload.get("error_msg")):
            if failure is None:
                failure = payload
            if payload.get("error") or payload.get("error_msg") or payload.get("message"):
                return payload
        nested = payload.get("data")
        if not isinstance(nested, dict) or not nested.keys() <= _RESULT_ENVELOPE_KEYS:
            break
        if not ("data" in nested or nested.get("error") or nested.get("error_msg")
                or (len(nested) > 1 and ("success" in nested or "code" in nested))):
            break
        payload = nested
    return failure


def _preview(obj: Any, limit: int = _PREVIEW_LIMIT) -> str:
    """将任意对象转为预览字符串，超长截断。"""
    try:
        text = json.dumps(obj, ensure_ascii=False)
    except Exception:
        text = str(obj)
    return text if len(text) <= limit else text[:limit] + "\u2026"


def _tool_error(tool_name: str, code: str, message: str, duration_ms: int = 0, hint: str = "") -> dict:
    return {
        "success": False,
        "error": message,
        "error_code": code,
        "detail": {"tool_name": tool_name},
        "hint": hint,
        "duration_ms": duration_ms,
    }


def _extract_graph_data(data: Any) -> dict | None:
    """从 semantic_retrieval 结果中提取前端可渲染的图结构。"""
    if not isinstance(data, dict):
        return None

    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    paths = payload.get("valid_paths") if isinstance(payload, dict) else None
    if not paths:
        return None

    nodes_map: dict[str, dict] = {}
    edges_map: dict[str, dict] = {}

    for path in paths:
        if not isinstance(path, dict):
            continue

        path_nodes = path.get("nodes") or []
        path_edges = path.get("edges") or []
        if not isinstance(path_nodes, list):
            continue

        normalized_nodes: list[dict] = []
        for node in path_nodes:
            if not isinstance(node, dict):
                continue
            name = str(node.get("name") or "").strip()
            if not name:
                continue
            normalized_nodes.append(node)
            if name not in nodes_map:
                nodes_map[name] = {
                    "id": name,
                    "label": name,
                    "properties": node.get("properties") or [],
                }

        if not isinstance(path_edges, list):
            continue

        for index, raw_edge in enumerate(path_edges):
            if index >= len(normalized_nodes) - 1:
                break
            source = str(normalized_nodes[index].get("name") or "").strip()
            target = str(normalized_nodes[index + 1].get("name") or "").strip()
            if not source or not target:
                continue
            label = raw_edge.get("name") if isinstance(raw_edge, dict) else raw_edge
            label = str(label or "关系").strip()
            edge_id = f"{source}->{label}->{target}"
            edges_map.setdefault(edge_id, {
                "id": edge_id,
                "source": source,
                "target": target,
                "label": label,
            })

    if not nodes_map:
        return None

    return {"nodes": list(nodes_map.values()), "edges": list(edges_map.values())}


def execute_tool(tool_name: str, params: dict, emit=None, defer_skill_end: bool = False) -> dict:
    """
    执行指定工具并返回结构化结果。

    :param tool_name: 工具名称
    :param params: 工具参数
    :param emit: SSE 事件回调
    :return: {"success": bool, "data": Any} 或 {"success": False, "error": str, "hint": str}
    """
    if emit:
        emit({"type": "skill_start", "skill": tool_name,
              "params_preview": _preview(params)})

    if tool_name not in SKILL_REGISTRY:
        error_msg = f"未知工具：{tool_name}，可用工具：{list(SKILL_REGISTRY.keys())}"
        logger.error(f"[工具执行] {error_msg}")
        if emit:
            emit({"type": "skill_end", "skill": tool_name, "success": False,
                  "duration_ms": 0, "params_preview": _preview(params),
                  "error_code": "TOOL_NOT_FOUND", "error_msg": error_msg})
        return _tool_error(tool_name, "TOOL_NOT_FOUND", error_msg)

    logger.info(f"[工具执行] {tool_name} 参数摘要: {summarize_params(tool_name, params)}")
    logger.debug(f"[工具执行详情] {tool_name} 参数: {json.dumps(params, ensure_ascii=False)}")

    t0 = time.time()
    try:
        result = SKILL_REGISTRY[tool_name]["run"](params)
        duration_ms = int((time.time() - t0) * 1000)
        logger.info(f"[工具结果] {tool_name} ({duration_ms}ms): {result_summary(result)}")
        logger.debug(f"[工具结果详情] {tool_name} ({duration_ms}ms): {json.dumps(result, ensure_ascii=False)}")
        failure = _tool_result_failure(result)
        if failure is not None:
            error = (failure.get("error") or failure.get("error_msg")
                     or failure.get("message") or f"工具 {tool_name} 返回业务失败")
            code = failure.get("error_code") or "TOOL_BUSINESS_ERROR"
            normalized = {
                "success": False, "data": result, "duration_ms": duration_ms,
                "error": error, "error_code": code,
                "hint": failure.get("hint") or "",
            }
            if emit and not defer_skill_end:
                emit({"type": "skill_end", "skill": tool_name, "success": False,
                      "duration_ms": duration_ms, "params_preview": _preview(params),
                      "error_code": code, "error_msg": error})
            return normalized
        if emit and not defer_skill_end:
            emit({"type": "skill_end", "skill": tool_name, "success": True,
                  "duration_ms": duration_ms,
                  "params_preview": _preview(params),
                  "result_preview": _preview(result)})
        if emit:
            if tool_name == "semantic_retrieval":
                graph_data = _extract_graph_data(result)
                if graph_data:
                    logger.info(
                        f"[图谱事件] graph_update nodes={len(graph_data['nodes'])}, "
                        f"edges={len(graph_data['edges'])}"
                    )
                    emit({"type": "graph_update", "data": graph_data})
        return {"success": True, "data": result, "duration_ms": duration_ms}

    except ExecutionStopped:
        # Request termination is not a retryable tool failure. In particular,
        # MCP checkpoints must preserve the original stop code across layers.
        raise
    except Exception as e:
        duration_ms = int((time.time() - t0) * 1000)
        error_msg = str(e)
        logger.error(f"[工具失败] {tool_name} ({duration_ms}ms): {error_msg}")
        if emit and not defer_skill_end:
            emit({"type": "skill_end", "skill": tool_name, "success": False,
                  "duration_ms": duration_ms,
                  "params_preview": _preview(params),
                  "error_code": "TOOL_EXECUTION",
                  "error_msg": error_msg})
        hint = get_skill_prompt(tool_name)
        return _tool_error(tool_name, "TOOL_EXECUTION", error_msg, duration_ms=duration_ms, hint=hint)


def format_tool_result(tool_name: str, result: dict) -> str:
    """
    将工具执行结果格式化为回注给 LLM 的文本。

    reduce-token-cost：按 context_compaction 配置裁剪喂给 LLM 的文本
    （trace/前端仍拿到原始 result，本函数只影响 LLM 上下文）。
    """
    if result["success"]:
        data = result["data"]
        cfg = _compaction_cfg()
        trimmed_note = ""
        if cfg.get("enabled", True):
            data, trimmed_note = _trim_tool_data(tool_name, data, cfg)
        text = json.dumps(data, ensure_ascii=False)

        # 通用字符上限（豁免：semantic_retrieval 的 valid_paths 协议不容中途截断；
        # query_data 已由行级预览（_register_sql_result）限幅，字符截断会截在 JSON 中间）
        if cfg.get("enabled", True) and tool_name not in ("semantic_retrieval", "query_data", "recall_history"):
            max_chars = int(cfg.get("tool_result_max_chars", 4000))
            if len(text) > max_chars:
                text = text[:max_chars] + f"\n…（已截断，原文 {len(text)} 字符）"

        if trimmed_note:
            text += f"\n{trimmed_note}"

        # semantic_retrieval 成功后附加句柄优先指引
        if tool_name == "semantic_retrieval" and isinstance(data, dict):
            payload = data.get("data") if isinstance(data.get("data"), dict) else data
            raw_paths = payload.get("valid_paths") if isinstance(payload, dict) else None
            if raw_paths:
                pid = payload.get("path_id") if isinstance(payload, dict) else None
                if pid:
                    text += (
                        f"\n\n✅ 调用 query_data 时优先传 path_id=\"{pid}\""
                        "（服务端会自动展开为完整 valid_paths，与后端返回逐字一致），"
                        "此时 valid_paths 传空数组 []。"
                        "仅当结果中没有 path_id 时，才将 valid_paths 原封不动完整复制到参数中。"
                    )
                else:
                    text += (
                        "\n\n⚠️ 结果中无 path_id 句柄：调用 query_data 时请将以上 valid_paths "
                        "原封不动完整复制到参数中，不得简化节点或修改字段。"
                    )

        return text
    else:
        code = result.get("error_code")
        prefix = f"[{code}] " if code else ""
        error_text = f"调用失败：{prefix}{result['error']}"
        if result.get("hint"):
            error_text += f"\n\n以下是 **{tool_name}** 的详细参数说明，请修正后重试：\n\n{result['hint']}"
        return error_text


def _compaction_cfg() -> dict:
    """读取 context_compaction 配置（每次读取，支持热更新与测试 monkeypatch）。"""
    try:
        from config.llm_config import get_llm_config
        return dict(get_llm_config().get("context_compaction") or {})
    except Exception:  # noqa: BLE001
        return {}


def _trim_tool_data(tool_name: str, data: Any, cfg: dict) -> tuple[Any, str]:
    """按工具类型裁剪回注数据，返回 (裁剪后数据, 裁剪标注)。原数据不被修改。"""
    if tool_name == "semantic_retrieval" and isinstance(data, dict):
        top_n = int(cfg.get("retrieval_top_paths", 5))
        payload = data.get("data") if isinstance(data.get("data"), dict) else data
        paths = payload.get("valid_paths") if isinstance(payload, dict) else None
        if isinstance(paths, list) and len(paths) > top_n:
            # 仅裁路径条数；保留节点 properties（query_data 需要原样复制）
            new_payload = {**payload, "valid_paths": paths[:top_n]}
            new_data = {**data, "data": new_payload} if payload is not data else new_payload
            return new_data, f"（已裁剪：原 {len(paths)} 条路径，保留相关度最高的前 {top_n} 条）"
        return data, ""

    if tool_name == "query_data" and isinstance(data, dict):
        max_rows = int(cfg.get("sql_max_rows", 30))
        rows = data.get("data")
        if isinstance(rows, list) and len(rows) > max_rows:
            new_data = {**data, "data": rows[:max_rows]}
            return new_data, f"（已截断：结果共 {len(rows)} 行，仅显示前 {max_rows} 行）"
        return data, ""

    return data, ""
