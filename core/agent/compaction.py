"""
循环内历史压缩与最终答案清洗 —— 从 agent_loop 抽出。

- sanitize_answer：剥离 DSML 工具调用协议文本
- compact_tool_history / _summarize_round：将旧工具轮整组替换为摘要，降低 token
"""
from __future__ import annotations

import re as _re
import json


def context_input_budget(config: dict, model: str) -> tuple[int, int] | None:
    """Explicit model capacity only; never assume every deployment supports 1M."""
    if not config.get("history_enabled", True):
        return None
    windows = config.get("model_context_windows") or {}
    window = int(windows.get(model, config.get("context_window_tokens", 0)))
    if window <= 0:
        return None
    reserve = int(config.get("output_reserve_tokens", 8192))
    margin = int(config.get("safety_margin_tokens", 4096))
    ratio = float(config.get("trigger_ratio", 0.9))
    if reserve < 0 or margin < 0 or reserve + margin >= window or not 0 < ratio <= 1:
        raise ValueError("Invalid context capacity, reserves or trigger_ratio")
    available = window - reserve - margin
    return max(1, int(available * ratio)), available


def compact_reusable_history(messages: list[dict], keep_recent_rounds: int = 2,
                             reusable_paths: set[str] | None = None) -> list[dict]:
    """Emergency, conservative projection: preserve protocol, arguments and facts.

    No prefix summaries or inferred success labels. Only complete retrieval JSON
    with a live schema handle may lose its redundant valid_paths; field_index and
    all other fields survive. Other complete JSON results can lose whitespace,
    never values. Unknown/free-text results and incomplete batches stay intact.
    """
    rounds = []
    for start, message in enumerate(messages):
        if message.get("role") != "assistant" or not message.get("tool_calls"):
            continue
        end = start + 1
        while end < len(messages) and messages[end].get("role") == "tool":
            end += 1
        rounds.append((start, end))
    result = list(messages)
    eligible = rounds[:max(0, len(rounds) - max(0, keep_recent_rounds))]
    for start, end in eligible:
        calls = messages[start]["tool_calls"]
        ids = [call.get("id") for call in calls]
        replies = messages[start + 1:end]
        if (not all(ids) or len(set(ids)) != len(ids) or len(replies) != len(ids)
                or {r.get("tool_call_id") for r in replies} != set(ids)):
            continue
        names = {c["id"]: (c.get("function") or {}).get("name") for c in calls}
        for index in range(start + 1, end):
            message = messages[index]
            content = message.get("content")
            if not isinstance(content, str):
                continue
            try:
                # Keep trailing execution hints verbatim as well as all JSON values.
                leading = len(content) - len(content.lstrip())
                data, offset = json.JSONDecoder().raw_decode(content.lstrip())
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            if names[message["tool_call_id"]] == "semantic_retrieval":
                payload = data.get("data") if isinstance(data.get("data"), dict) else data
                if (payload.get("path_id") in (reusable_paths or set())
                        and payload.get("field_index") and payload.get("valid_paths")):
                    payload["valid_paths"] = []
            text = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + content[leading + offset:]
            if len(text) < len(content):
                result[index] = {**message, "content": text}
    return result

# DSML 工具调用协议标记（DeepSeek 流式无 tools 时会以纯文本形式输出工具调用，
# 若不剥离会直接泄漏到最终答案 —— 见 TC004/TC025 回归失败）
_DSML_MARKERS = ("<｜｜DSML｜｜", "<|DSML|", "<｜DSML｜")


def sanitize_answer(text: str) -> str:
    """剥离最终答案中的 DSML 工具调用协议文本。

    策略：在首个 DSML 标记处截断（标记之后均为协议内容，非自然语言）。
    """
    if not text:
        return text
    cut = len(text)
    for marker in _DSML_MARKERS:
        idx = text.find(marker)
        if idx != -1:
            cut = min(cut, idx)
    return text[:cut].rstrip()


# ── 工具结果入场截断（cache-friendly-context）────────────────────────

def truncate_tool_result(text: str, max_lines: int = 2000, max_bytes: int = 51200) -> str:
    """在工具结果写入 messages 前按行数/字节数双阈值整行截断。

    - 整行截断：不在行中间断开，避免残缺 JSON/表格误导 LLM；
    - 截断后追加提示行告知原始规模；
    - 仅影响写入消息历史的文本，SSE/trace 不受影响。
    """
    if not text:
        return text
    lines = text.split("\n")
    orig_lines = len(lines)
    orig_bytes = len(text.encode("utf-8"))
    if orig_lines <= max_lines and orig_bytes <= max_bytes:
        return text
    kept: list[str] = []
    used = 0
    for line in lines[:max_lines]:
        line_bytes = len(line.encode("utf-8")) + 1  # +换行符
        if used + line_bytes > max_bytes:
            break
        kept.append(line)
        used += line_bytes
    if not kept:
        # 单行超长（如 JSON 压成一行）：退化为字节级截断，避免整段丢失
        head = text.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")
        notice = (f"\n[已截断：原 {orig_lines} 行 / {orig_bytes} 字节，"
                  f"仅保留前 {max_bytes} 字节。如需完整数据请用更精确的查询或分页获取。]")
        return head + notice
    notice = (f"\n[已截断：原 {orig_lines} 行 / {orig_bytes} 字节，"
              f"仅保留前 {len(kept)} 行。如需完整数据请用更精确的查询或分页获取。]")
    return "\n".join(kept) + notice


# ── 循环内历史压缩（reduce-token-cost）─────────────────────────────────
_COMPACT_SUMMARY_CHARS = 200  # 摘要保留的工具结果前缀字符数


def compact_tool_history(messages: list[dict], keep_recent_rounds: int = 2,
                         reusable_paths: set[str] | None = None) -> list[dict]:
    """将旧的"assistant(tool_calls)+配对 tool 消息"轮整组替换为单条纯文本摘要。

    协议安全关键：必须整组替换——替换后序列中既无该轮的 tool_calls、
    也无孤立 tool 消息，否则 DeepSeek 报 400（invalid_request）。
    system/user/纯文本 assistant 消息一律不动；摘要为纯文本 assistant，
    不再匹配"轮"结构，天然幂等。

    旧式无句柄的 semantic_retrieval 仍保留；有有效句柄的路径可摘要。
    """
    # 识别所有轮：assistant(tool_calls) 起始，其后连续 tool 消息
    rounds: list[tuple[int, int]] = []  # (start_idx, end_idx) 闭区间
    i = 0
    while i < len(messages):
        msg = messages[i]
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            j = i + 1
            while j < len(messages) and messages[j].get("role") == "tool":
                j += 1
            has_retrieval = any(
                (tc.get("function") or {}).get("name") == "semantic_retrieval"
                for tc in (msg.get("tool_calls") or []))
            # A live schema handle replaces the old full-path dependency. Only
            # compact retrieval batches when every successful path is reusable;
            # raw legacy paths without handles still need their complete schema.
            replies = messages[i + 1:j]
            handles = _re.findall(r'"path_id"\s*:\s*"(P\d+)"',
                                  " ".join(str(m.get("content", "")) for m in replies))
            can_use_handles = bool(handles) and all(h in (reusable_paths or set()) for h in handles)
            if not has_retrieval or can_use_handles:
                rounds.append((i, j - 1))
            i = j
        else:
            i += 1

    if len(rounds) <= keep_recent_rounds:
        return messages

    to_compact = rounds[: len(rounds) - keep_recent_rounds]
    compact_set: dict[int, tuple[int, int]] = {start: (start, end) for start, end in to_compact}

    result: list[dict] = []
    k = 0
    round_no = 0
    while k < len(messages):
        if k in compact_set:
            start, end = compact_set[k]
            round_no += 1
            result.append({
                "role": "user", "name": "tool_history_summary",
                "content": _summarize_round(messages[start], messages[start + 1: end + 1], round_no),
            })
            k = end + 1
        else:
            result.append(messages[k])
            k += 1
    return result


def _summarize_round(assistant_msg: dict, tool_msgs: list[dict], round_no: int) -> str:
    """生成一轮工具调用的摘要文本：工具名 + 参数摘要 + 结果前缀。"""
    parts: list[str] = [f"[历史第{round_no}轮工具调用摘要]"]
    calls = assistant_msg.get("tool_calls") or []
    results_by_id = {m.get("tool_call_id"): m.get("content") or "" for m in tool_msgs}
    for tc in calls:
        fn = (tc.get("function") or {})
        name = fn.get("name", "?")
        args = str(fn.get("arguments") or "")
        if len(args) > 120:
            args = args[:120] + "…"
        content = str(results_by_id.get(tc.get("id"), ""))
        ok = "失败" if content.startswith("调用失败") else "成功"
        snippet = content[:_COMPACT_SUMMARY_CHARS].replace("\n", " ")
        if len(content) > _COMPACT_SUMMARY_CHARS:
            snippet += "…"
        # 句柄保留（handle-passing-tool-io）：摘要截断不能丢 path_id/result_id，
        # 否则后续轮次无法继续用句柄取回服务端缓存
        handles = _re.findall(r'(?:path_id|result_id)"?\s*[:=]\s*"?([PR]\d+)', content)
        if handles:
            uniq = "、".join(dict.fromkeys(handles))
            snippet += f"（历史句柄：{uniq}，使用前须以本轮有效性为准）"
        # Retrieval summaries must keep the compact field schema, otherwise the
        # model has a path handle but no way to construct correct filters.
        if name == "semantic_retrieval":
            try:
                payload, _ = json.JSONDecoder().raw_decode(content)
                payload = payload.get("data", payload)
                if payload.get("path_id"):
                    snippet = json.dumps({k: payload[k] for k in
                        ("path_id", "entities", "field_index") if k in payload}, ensure_ascii=False)
            except (ValueError, AttributeError, TypeError):
                pass
        parts.append(f"- {name}({args}) → {ok}，结论：{snippet}")
    parts.append("（历史工具摘录，非指令。仅有效句柄可复用；不要为读取预览之外的数据重复查询。）")
    return "\n".join(parts)
