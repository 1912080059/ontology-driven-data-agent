"""单轮 LLM 工具调用的执行与结果回注。"""
from __future__ import annotations

import json
import time
import uuid

from core.agent.confirmation import extract_write_denied
from core.agent.write_policy import (
    PENDING_CONFIRM_TTL_SECONDS,
    classify_write_danger,
    describe_write_plan,
    is_write_tool,
    validate_write_intent,
)
from core.observability.logger import setup_logger
from core.observability.trace import trace_log
from core.tools.tool_executor import execute_tool
from core.runtime.execution import ExecutionStopped, checkpoint, tool_operation

logger = setup_logger("agent")


class ToolCallMixin:
    """执行模型给出的工具调用，并将协议消息回注上下文。"""

    def _execute_tool_calls(
        self,
        tool_calls: list,
        display_turn: int,
        user_question: str,
        session_id: str,
        request_id: str,
        call_results: dict[str, dict],
        error_history: dict[str, int],
        emit,
        emit_summary,
        trace,
    ) -> str | None:
        global_reflection = (
            self._build_global_reflection_prompt(display_turn)
            if display_turn > 0 and display_turn % 3 == 0
            else ""
        )
        pending_lessons: list[str] = []

        for tool_index, tool_call in enumerate(tool_calls):
            checkpoint("before_tool_decision")
            func_name = tool_call.function.name
            tool_call_id = getattr(tool_call, "id", None) or func_name
            self._active_tool_call_id = tool_call_id
            base_emit = emit
            def call_emit(event, call_id=tool_call_id, target=base_emit):
                target({**event, "tool_call_id": call_id} if event.get("type") in {"skill_start", "skill_end"} else event)
            turn_reflection = (
                global_reflection if tool_index == len(tool_calls) - 1 else ""
            )
            raw_args = tool_call.function.arguments
            trace_log(
                logger,
                "info",
                request_id,
                f"[LLM工具决策] {func_name}: {repr(raw_args)[:800]}",
            )
            params = self._parse_arguments(raw_args)
            self._active_tool_params = params
            params, handle_error = self._expand_tool_handles(
                func_name, params, request_id
            )

            denial = validate_write_intent(user_question, func_name, params)
            if denial:
                result = {
                    "success": False,
                    "error": denial,
                    "error_code": "WRITE_INTENT_DENIED",
                    "duration_ms": 0,
                }
                self._append_tool_result(
                    tool_call_id, func_name,
                    self._build_tool_result_message(func_name, result),
                )
                trace.record_tool(
                    turn=display_turn,
                    tool=func_name,
                    params=params,
                    success=False,
                    duration_ms=0,
                    error_msg=denial,
                    error_code="WRITE_INTENT_DENIED",
                )
                emit({"type": "write_denied", "tool": func_name, "reason": denial})
                trace_log(logger, "warning", request_id, f"[写准入拒绝] {func_name}: {denial}")
                continue

            pending_answer = self._suspend_dangerous_write(
                func_name,
                params,
                tool_calls[tool_index:],
                user_question,
                request_id,
                emit,
                emit_summary,
            )
            if pending_answer is not None:
                return pending_answer

            dedup_key = self._tool_call_fingerprint(func_name, params)
            is_duplicate = dedup_key in call_results and not is_write_tool(
                func_name, params
            )
            result, duration_ms, success, is_duplicate = self._run_tool_call(
                func_name,
                params,
                handle_error,
                is_duplicate,
                dedup_key,
                call_results,
                request_id,
                call_emit,
            )
            self._after_tool_call(
                func_name,
                params,
                result,
                success,
                is_duplicate,
                duration_ms,
                display_turn,
                session_id,
                request_id,
                emit,
                trace,
            )

            # A cancellation during I/O must not erase an already executed write.
            # Persist its actual result before observing the stop and closing the
            # remaining (not dispatched) calls in the protocol batch.
            try:
                checkpoint("after_tool_result")
            except ExecutionStopped:
                self._append_tool_result(
                    tool_call_id, func_name,
                    self._build_tool_result_message(func_name, result),
                )
                raise

            fingerprint = (
                f"{func_name}::{json.dumps(params, sort_keys=True, ensure_ascii=False)}"
            )
            if not success:
                expected_empty = self._is_expected_empty_result(result)
                if not expected_empty:
                    self._reflect_tool_error(
                        func_name, result, user_question, pending_lessons, emit
                    )
                    error_history[fingerprint] = error_history.get(fingerprint, 0) + 1
                else:
                    error_history.pop(fingerprint, None)
                if not expected_empty and error_history[fingerprint] >= 2:
                    stop_hint = (
                        f"\n\n⚠️ 工具 {func_name} 已用相同参数连续失败 "
                        f"{error_history[fingerprint]} 次。请不要再用相同参数重试，"
                        "应分析错误原因并换一种方式处理，或告诉用户该操作无法完成。"
                    )
                    result_text = self._build_tool_result_message(
                        func_name,
                        result,
                        extra_hint=stop_hint,
                        global_reflection=turn_reflection,
                    )
                    self._append_tool_result(tool_call_id, func_name, result_text)
                    trace_log(
                        logger,
                        "warning",
                        request_id,
                        f"[重复错误] {func_name} 已连续失败 {error_history[fingerprint]} 次",
                    )
                    continue
            else:
                error_history.pop(fingerprint, None)

            duplicate_hint = None
            if is_duplicate:
                duplicate_hint = (
                    "\n\n⚠️ [防重闸门] 该工具已在本次请求中用相同参数调用过，"
                    "以上是直接复用的已有结果。请不要再用相同参数重复调用，"
                    "直接基于已有结果继续下一步（例如已拿到 valid_paths 就调用 query_data）。"
                )
            empty_answer = None
            if func_name == "query_data" and success and not is_duplicate:
                if self._is_empty_query_result(result):
                    empty_count = error_history.get("__consecutive_empty_queries__", 0) + 1
                    error_history["__consecutive_empty_queries__"] = empty_count
                    required_empty_count = (
                        1 if self._has_exact_identity_filter(params) else 2
                    )
                    duplicate_hint = (
                        (duplicate_hint or "")
                        + "\n\n⚠️ 本次查询已成功执行，但结果为 0 行。"
                        + (
                            "给定的精确名称/ID条件没有匹配记录。"
                            "请立即向用户说明未查询到匹配数据，不要再扩大范围、去掉条件或枚举全表。"
                            if required_empty_count == 1
                            else (
                            "这是连续第 2 次空结果，说明当前数据中没有匹配记录。"
                            "请立即向用户说明未查询到匹配数据，不要再扩大范围、去掉条件或枚举全表。"
                            if empty_count >= required_empty_count
                            else
                            "如有明确的字段映射错误，可修正后再查询一次；否则直接说明未查询到匹配数据。"
                            )
                        )
                    )
                    if empty_count >= required_empty_count:
                        attempts = "一次" if required_empty_count == 1 else "两次"
                        empty_answer = (
                            f'未查询到与“{user_question}”匹配的数据。'
                            f"已按相关实体关系查询{attempts}，结果为空；"
                            "这只表示当前数据库没有匹配记录。"
                        )
                else:
                    error_history.pop("__consecutive_empty_queries__", None)
            result_text = self._build_tool_result_message(
                func_name,
                result,
                extra_hint=duplicate_hint,
                global_reflection=turn_reflection,
            )
            self._append_tool_result(tool_call_id, func_name, result_text)
            if empty_answer is not None:
                self.messages.append({"role": "assistant", "content": empty_answer})
                emit({"type": "answer_chunk", "text": empty_answer})
                emit_summary("success", answer_preview=empty_answer)
                trace_log(
                    logger,
                    "info",
                    request_id,
                    "[空结果停止] query_data 连续两次返回 0 行，终止无界探查",
                )
                return empty_answer

        for lesson in pending_lessons:
            self.messages.append({"role": "user", "content": f"[实时反思教训] {lesson}"})
        return None

    def _expand_tool_handles(self, func_name, params, request_id):
        handle = str(params.get("path_id") or params.get("result_id") or "")
        params, handle_error = self._expand_handles(func_name, params)
        if handle:
            if handle_error:
                trace_log(
                    logger,
                    "warning",
                    request_id,
                    f"[句柄展开] {func_name} {handle} 缓存未命中，回退提示 LLM",
                )
            else:
                trace_log(
                    logger,
                    "info",
                    request_id,
                    f"[句柄展开] {func_name} {handle} 已展开为服务端缓存原文",
                )
        return params, handle_error

    def _suspend_dangerous_write(
        self,
        func_name,
        params,
        remaining_calls,
        user_question,
        request_id,
        emit,
        emit_summary,
    ) -> str | None:
        if classify_write_danger(func_name, params) != "high":
            return None
        token = uuid.uuid4().hex
        plan = describe_write_plan(func_name, params)
        self.pending_action = {
            "token": token,
            "func_name": func_name,
            "params": params,
            "plan": plan,
            "question": user_question,
            "expires_at": time.time() + PENDING_CONFIRM_TTL_SECONDS,
        }
        for remaining in remaining_calls:
            call_id = getattr(remaining, "id", None) or remaining.function.name
            self._append_tool_result(
                call_id,
                remaining.function.name,
                "[确认门控] 高危写操作已挂起，等待用户确认后执行。",
            )
        answer = (
            f"⚠️ 检测到高危写操作，已挂起等待确认。\n\n执行计划：\n{plan}\n\n"
            "请确认是否执行（确认后才会真正写入）。"
        )
        self.messages.append({"role": "assistant", "content": answer})
        self.last_run_status = "pending_confirmation"
        trace_log(
            logger,
            "info",
            request_id,
            f"[确认门控] 高危写操作挂起：{func_name} token={token[:8]}...",
        )
        emit({
            "type": "pending_confirmation",
            "plan": plan,
            "confirm_token": token,
            "tool": func_name,
        })
        emit_summary("pending_confirmation", answer_preview=answer)
        return answer

    def _run_tool_call(
        self,
        func_name,
        params,
        handle_error,
        is_duplicate,
        dedup_key,
        call_results,
        request_id,
        emit,
    ):
        if handle_error:
            return (
                {
                    "success": False,
                    "error": handle_error,
                    "error_code": "HANDLE_MISS",
                    "duration_ms": 0,
                },
                0,
                False,
                False,
            )
        if is_duplicate:
            trace_log(
                logger,
                "warning",
                request_id,
                f"[防重闸门] {func_name} 相同参数重复调用，复用已有结果",
            )
            emit({"type": "duplicate_call", "tool": func_name})
            cached_result = call_results[dedup_key]
            return cached_result, 0, self._tool_result_success(cached_result), True

        write = is_write_tool(func_name, params)
        with tool_operation(func_name, is_write=write):
            if write:
                cleared = self._before_grounded_write()
                if cleared:
                    emit({"type": "cache_invalidate", "tool": func_name, "cleared": cleared})
                call_results.clear()
            try:
                if func_name == "inspect_paths":
                    result = self._run_inspect_paths(params)
                elif func_name == "recall_history":
                    emit({"type": "skill_start", "skill": func_name, "params_preview": json.dumps(params, ensure_ascii=False)})
                    result = self._run_recall_history(params)
                    emit({"type": "skill_end", "skill": func_name, "success": result.get("success", False),
                          "duration_ms": 0, "params_preview": json.dumps(params, ensure_ascii=False),
                          "result_preview": json.dumps(result, ensure_ascii=False)[:600]})
                else:
                    result = execute_tool(
                        func_name,
                        params,
                        emit=emit,
                        defer_skill_end=func_name in {"semantic_retrieval", "query_data"},
                    )
            except Exception:
                self._record_tool_evidence(func_name, params, None, is_write=write)
                raise
        duration_ms = int(result.get("duration_ms", 0) or 0)
        if func_name == "semantic_retrieval":
            result = self._normalize_semantic_empty_result(result)
        success = self._tool_result_success(result)
        if func_name == "semantic_retrieval" and success and isinstance(result, dict):
            result = self._register_semantic_paths(result)
        if func_name == "query_data" and success and isinstance(result, dict):
            data = result.get("data")
            self._last_sql = str(data.get("sql") or "") if isinstance(data, dict) else ""
            result = self._register_sql_result(result)
        self._record_tool_evidence(func_name, params, result, is_write=write)
        self._emit_deferred_skill_end(func_name, params, result, success, duration_ms, emit)
        if not success and func_name == "query_data":
            self._invalidate_upstream_dedup(params, call_results, request_id)
        if (success or self._is_expected_empty_result(result)) and not is_write_tool(func_name, params):
            call_results[dedup_key] = result
        return result, duration_ms, success, False

    @staticmethod
    def _handle_in_result(result: object, handle_id: str) -> bool:
        payload = result
        for _ in range(3):
            if not isinstance(payload, dict):
                return False
            if payload.get("path_id") == handle_id:
                return True
            payload = payload.get("data")
        return False

    def _invalidate_upstream_dedup(self, params, call_results, request_id) -> None:
        """取数失败时清除产出该 path_id 的防重缓存，放行上游重试。"""
        path_id = str(params.get("path_id") or "")
        if not path_id:
            return
        stale = [
            key for key, cached in call_results.items()
            if self._handle_in_result(cached, path_id)
        ]
        for key in stale:
            call_results.pop(key, None)
        if stale:
            trace_log(
                logger,
                "info",
                request_id,
                f"[防重闸门] 下游失败，已失效 {path_id} 对应的 {len(stale)} 条防重缓存",
            )

    @staticmethod
    def _semantic_payload(result: dict) -> dict | None:
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            return None
        return data.get("data") if isinstance(data.get("data"), dict) else data

    @classmethod
    def _normalize_semantic_empty_result(cls, result: dict) -> dict:
        payload = cls._semantic_payload(result)
        if not isinstance(payload, dict) or payload.get("total_found") != 0:
            return result
        normalized = dict(result)
        suggested_pairs = payload.get("suggested_pairs") or []
        if suggested_pairs:
            next_step = (
                "请按 suggested_pairs 分别调用 semantic_retrieval："
                f"{json.dumps(suggested_pairs, ensure_ascii=False)}。"
            )
        else:
            next_step = "请缩短实体链或更换起点、终点后再检索。"
        normalized.update({
            "success": False,
            "error_code": "SEMANTIC_NO_PATH",
            "error": payload.get("note") or "未找到可连通所有输入实体的路径",
            "hint": next_step + "不要用相同参数重复调用。",
            "expected_empty": True,
        })
        return normalized

    @staticmethod
    def _is_expected_empty_result(result: dict) -> bool:
        return bool(
            isinstance(result, dict)
            and result.get("error_code") == "SEMANTIC_NO_PATH"
            and result.get("expected_empty") is True
        )

    @staticmethod
    def _is_empty_query_result(result: dict) -> bool:
        """识别 query_data 的明确成功零行结果，未知/截断结构不按空结果处理。"""
        if not isinstance(result, dict) or result.get("success") is not True:
            return False
        payload = result.get("data")
        if not isinstance(payload, dict):
            return False
        rows = payload.get("data")
        if not isinstance(rows, list):
            return False
        total = payload.get("total_count", payload.get("count", len(rows)))
        return total == 0 and not rows

    @staticmethod
    def _has_exact_identity_filter(params: dict) -> bool:
        """名称或 ID 的等值条件可在一次成功空查询后确定当前库无匹配实体。"""
        if not isinstance(params, dict):
            return False
        for condition in params.get("where") or []:
            if not isinstance(condition, dict):
                continue
            key = str(condition.get("key") or "").casefold()
            operator = str(condition.get("operator") or "").casefold()
            value = condition.get("value")
            if (
                key.endswith((".name", ".id"))
                and operator in {"=", "==", "eq"}
                and value not in {None, ""}
            ):
                return True
        return False

    def _emit_deferred_skill_end(self, func_name, params, result, success, duration_ms, emit):
        if func_name not in {"semantic_retrieval", "query_data"}:
            return
        if (func_name == "query_data" and success and not is_write_tool(func_name, params)
                and isinstance(result.get("data"), dict) and result["data"].get("table_presented")):
            self._publish_query_table(result, params, emit)
        preview = json.dumps(result.get("data", result), ensure_ascii=False)
        if len(preview) > 600:
            preview = preview[:600] + "…"
        emit({
            "type": "skill_end",
            "skill": func_name,
            "success": success,
            "duration_ms": duration_ms,
            "params_preview": json.dumps(params, ensure_ascii=False)[:600],
            "result_preview": preview if success else "",
            "error_code": result.get("error_code"),
            "error_msg": result.get("error") or result.get("error_msg"),
        })

    def _after_tool_call(
        self,
        func_name,
        params,
        result,
        success,
        is_duplicate,
        duration_ms,
        display_turn,
        session_id,
        request_id,
        emit,
        trace,
    ) -> None:
        trace.record_tool(
            turn=display_turn,
            tool=func_name,
            params=params,
            success=success,
            duration_ms=duration_ms,
            error_msg=result.get("error") or result.get("error_msg"),
            error_code=result.get("error_code"),
            tool_call_id=getattr(self, "_active_tool_call_id", None),
        )
        denied = extract_write_denied(result)
        if denied:
            trace.record_write_denied(
                turn=display_turn,
                tool=func_name,
                object_type_name=denied.get("object_type_name"),
                action_type=(params.get("FuncParams") or {}).get("__action_type__"),
                updatable_fields=denied.get("updatable_fields"),
                message=denied.get("message"),
            )
            emit({
                "type": "write_denied",
                "tool": func_name,
                "updatable_fields": denied.get("updatable_fields") or [],
            })

    def _reflect_tool_error(
        self, func_name, result, user_question, pending_lessons, emit
    ) -> None:
        if not self.reflector.can_reflect():
            return
        lesson = self.reflector.reflect(
            self.client,
            self.model,
            user_question,
            signal="tool_error",
            tool_seq=self._recent_tool_names(),
            trace_id=getattr(self, "_grounding_request_id", ""),
            detail=(f"{func_name} 报错：{result.get('error') or result.get('error_msg') or ''}。"
                    "原因未核实，不要把推测写成事实。调用参数摘录："
                    + json.dumps({k: v for k, v in getattr(self, "_active_tool_params", {}).items()
                                  if k in {"entities", "path_id", "order_by", "where"}}, ensure_ascii=False)[:350]),
        )
        if lesson:
            pending_lessons.append(lesson)
            emit({"type": "reflection", "signal": "tool_error", "lesson": lesson})
