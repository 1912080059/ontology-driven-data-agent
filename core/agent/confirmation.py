"""高危写操作的确认恢复状态机。"""
from __future__ import annotations

import time

from core.agent.write_policy import is_write_tool, validate_write_intent
from core.observability.logger import setup_logger
from core.observability.trace import trace_log
from core.tools.tool_executor import execute_tool
from core.runtime.execution import checkpoint, tool_operation

logger = setup_logger("agent")


def extract_write_denied(result: dict) -> dict | None:
    """提取写能力门卫拒绝的后端响应体。"""
    if not isinstance(result, dict):
        return None
    body = result.get("data")
    if isinstance(body, dict) and body.get("error_code") == "write_capability_denied":
        return body
    return None


class ConfirmationMixin:
    """处理跨请求持久化的高危写操作确认。"""

    def _resume_pending_action(
        self,
        user_question: str,
        confirm_token: str,
        session_id: str,
        request_id: str,
        emit,
        trace,
    ) -> bool:
        if not self.pending_action:
            return False

        pending = self.pending_action
        if time.time() > float(pending.get("expires_at", 0)):
            self.pending_action = None
            self.messages.append({
                "role": "user",
                "content": "[确认门控] 挂起的写操作确认已过期，已自动取消。",
            })
            emit({"type": "confirmation_expired"})
            trace_log(logger, "info", request_id, "[确认门控] 挂起确认已过期，取消挂起操作")
            return False

        # A token authorizes the stored plan, not amended natural-language params.
        # UI sends an explicit short acknowledgement; corrections require a new plan.
        acknowledgement = user_question.strip().rstrip("。.!！")
        if (not confirm_token or confirm_token != pending.get("token")
            or acknowledgement not in {"确认", "确认执行", "确认写操作", "是", "同意", "执行", "confirm", "yes"}):
            self._reject_pending_action(user_question, request_id, emit, pending)
            return False

        func_name = str(pending.get("func_name") or "")
        params = pending.get("params") or {}
        denial = validate_write_intent(
            str(pending.get("question") or ""), func_name, params,
        )
        if denial:
            self.pending_action = None
            emit({"type": "write_denied", "tool": func_name, "reason": denial})
            trace_log(logger, "warning", request_id, f"[确认恢复拒绝] {func_name}: {denial}")
            self.messages.append({
                "role": "user",
                "content": f"[确认门控] 后端重新校验未通过，写操作未执行：{denial}",
            })
            return False
        trace_log(logger, "info", request_id, f"[确认门控] 用户确认，执行挂起工具 {func_name}")
        with tool_operation(func_name, is_write=is_write_tool(func_name, params)):
            # Consume only after admission, but before dispatch: never replay an
            # admitted write if cancellation arrives while its I/O is running.
            self.pending_action = None
            write = is_write_tool(func_name, params)
            if write:
                self._grounding_session_id = session_id
                cleared = self._before_grounded_write()
                if cleared:
                    emit({"type": "cache_invalidate", "tool": func_name, "cleared": cleared})
            try:
                result = execute_tool(func_name, params, emit=emit)
            except Exception:
                self._record_tool_evidence(func_name, params, None, is_write=write)
                raise
        self._record_tool_evidence(func_name, params, result, is_write=write)
        success = self._tool_result_success(result)

        trace.record_tool(
            turn=0,
            tool=func_name,
            params=params,
            success=success,
            duration_ms=int(result.get("duration_ms", 0) or 0),
            error_msg=result.get("error") or result.get("error_msg"),
            error_code=result.get("error_code"),
        )
        denied = extract_write_denied(result)
        if denied:
            trace.record_write_denied(
                turn=0,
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

        result_text = self._build_tool_result_message(func_name, result)
        self.messages.append({
            "role": "user",
            "content": (
                f"[系统] 用户已确认执行高危写操作，工具 {func_name} 已执行。结果：\n"
                f"{result_text}\n请基于该结果回答用户原始问题：{pending.get('question', '')}"
            ),
        })
        trace.record_user_input()
        checkpoint("confirmed_result_persisted")
        return True

    def _reject_pending_action(self, user_question, request_id, emit, pending) -> None:
        self.pending_action = None
        emit({"type": "confirmation_rejected"})
        trace_log(logger, "info", request_id, "[确认门控] 用户未确认/拒绝，取消挂起操作")
        self.messages.append({
            "role": "user",
            "content": "[确认门控] 用户拒绝了挂起的高危写操作，已取消执行。不要再尝试该操作。",
        })
        if not self.reflector.can_reflect():
            return
        lesson = self.reflector.reflect(
            self.client,
            self.model,
            user_question,
            signal="user_corrected",
            detail=f"用户拒绝了高危写操作：{pending.get('plan', '')[:200]}",
        )
        if lesson:
            self.messages.append({"role": "user", "content": f"[实时反思教训] {lesson}"})
            emit({"type": "reflection", "signal": "user_corrected", "lesson": lesson})
