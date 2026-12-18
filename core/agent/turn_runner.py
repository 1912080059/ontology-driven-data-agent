"""Agent 的预算受控 LLM 多轮执行器。"""
from __future__ import annotations

import time
import json

from config.llm_config import get_llm_config
from core.agent.compaction import compact_reusable_history, context_input_budget, sanitize_answer
from core.observability.logger import setup_logger
from core.observability.trace import trace_log
from core.runtime.budget import estimate_tokens_from_messages, estimate_tokens_from_text
from core.runtime.exceptions import BudgetError
from core.runtime.execution import ExecutionStopped, checkpoint

logger = setup_logger("agent")


class TurnRunnerMixin:
    """执行 LLM 决策轮次，直到生成答案、挂起写操作或达到上限。"""

    def _run_turns(
        self,
        max_turns: int,
        user_question: str,
        session_id: str,
        request_id: str,
        semantic_embedding: list[float] | None,
        emit,
        emit_summary,
        trace,
    ) -> str:
        error_history: dict[str, int] = {}
        call_results: dict[str, dict] = {}
        last_prompt_tokens = 0

        for turn in range(max_turns):
            checkpoint("before_turn")
            budget_result = self._check_turn_budget(user_question, emit, trace)
            last_prompt_tokens = self._compact_turn_history(
                last_prompt_tokens, request_id, emit
            )
            message, usage, finish_reason, llm_ms = self._request_turn(emit, trace)
            last_prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
            self._record_turn_usage(usage)

            tool_calls = list(self._message_tool_calls(message) or [])
            display_turn = turn + 1
            decisions = self._tool_decisions(tool_calls)
            trace.record_llm(
                turn=display_turn,
                model=self.model,
                duration_ms=llm_ms,
                tool_calls=[decision["tool"] for decision in decisions],
                usage=usage,
                finish_reason=finish_reason,
            )
            trace.record_budget(
                budget_result.status, self.budget.total_tokens, self.budget.limits()
            )
            checkpoint("after_llm")
            emit({
                "type": "llm_thinking",
                "turn": display_turn,
                "duration_ms": llm_ms,
                "decisions": decisions,
            })

            if not tool_calls:
                return self._finish_answer(
                    message,
                    user_question,
                    session_id,
                    request_id,
                    semantic_embedding,
                    emit,
                    emit_summary,
                    trace,
                )

            self._append_assistant_message(message)
            pending_answer = self._execute_tool_calls(
                tool_calls,
                display_turn,
                user_question,
                session_id,
                request_id,
                call_results,
                error_history,
                emit,
                emit_summary,
                trace,
            )
            if pending_answer is not None:
                return pending_answer

        answer = "[Agent] 已达到最大轮数限制，任务未完成。"
        trace.record_error(answer)
        emit_summary("max_turns", answer_preview=answer)
        return answer

    def _check_turn_budget(self, user_question, emit, trace):
        budget_result = self.budget.check(self.model)
        trace.record_budget(
            budget_result.status, self.budget.total_tokens, self.budget.limits()
        )
        if budget_result.status == "blocked":
            raise BudgetError(
                budget_result.message,
                detail={
                    "total_tokens": self.budget.total_tokens,
                    "limits": self.budget.limits(),
                },
            )
        if budget_result.status in {"warning", "downgraded"}:
            emit({
                "type": "budget_warning",
                "status": budget_result.status,
                "message": budget_result.message,
                "total_tokens": self.budget.total_tokens,
                "limits": self.budget.limits(),
            })
            if ((self._get_llm_config().get("read_optimization") or {}).get("budget_reflection", False)
                    and self.reflector.can_reflect()):
                lesson = self.reflector.reflect(
                    self.client,
                    self.model,
                    user_question,
                    signal="budget_warning",
                    trace_id=getattr(self, "_grounding_request_id", ""),
                    tool_seq=self._recent_tool_names(),
                    detail=str(budget_result.message or ""),
                )
                if lesson:
                    self.messages.append({
                        "role": "user",
                        "content": f"[实时反思教训] {lesson}",
                    })
                    emit({
                        "type": "reflection",
                        "signal": "budget_warning",
                        "lesson": lesson,
                    })
        if budget_result.status == "downgraded" and budget_result.model:
            self.model = budget_result.model
            if self._model_chain:
                self._model_chain[0] = {
                    **self._model_chain[0],
                    "model": budget_result.model,
                }
        return budget_result

    def _compact_turn_history(self, last_prompt_tokens, request_id, emit) -> int:
        config = get_llm_config().get("context_compaction") or {}
        limits = context_input_budget(config, self.model) if config.get("enabled", True) else None
        if limits is not None:
            trigger, available = limits
            estimated = estimate_tokens_from_messages(
                self._messages_with_evidence() if hasattr(self, "_messages_with_evidence") else self.messages
            ) + estimate_tokens_from_text(
                json.dumps(getattr(self, "_tools", []), ensure_ascii=False, separators=(",", ":"))
            )
            previous = getattr(self, "_last_context_estimate", None)
            self._last_context_estimate = estimated
            if previous is not None and last_prompt_tokens > 0:
                # Calibrate the tokenizer approximation using the last actual
                # usage, then add newly appended tools/results before dispatch.
                estimated = max(estimated, last_prompt_tokens + estimated - previous)
            should_compact = estimated >= trigger
        else:
            should_compact = False
        if not should_compact:
            return last_prompt_tokens

        messages = self._context_messages() if hasattr(self, "_context_messages") else self.messages
        old_count = len(messages)
        compacted = compact_reusable_history(
            messages,
            keep_recent_rounds=int(config.get("keep_recent_rounds", 2)),
            reusable_paths={key for key in list(getattr(self, "_result_cache", {}))
                            if key.startswith("P") and self._cache_get(key) is not None},
        )
        # Emergency compaction never rewrites the durable transcript, including
        # sessions whose cross-request memory mode is not extractive.
        self._model_history_prefix = compacted
        self._model_history_start = len(self.messages)
        self._last_context_estimate = estimate_tokens_from_messages(
            self._messages_with_evidence() if hasattr(self, "_messages_with_evidence") else self.messages
        ) + estimate_tokens_from_text(json.dumps(getattr(self, "_tools", []), ensure_ascii=False, separators=(",", ":")))
        after_estimate = self._last_context_estimate
        if compacted != messages:
            trace_log(
                logger,
                "info",
                request_id,
                f"[上下文压缩] 消息数 {old_count} → {len(compacted)}",
            )
            emit({
                "type": "context_compacted",
                "old_count": old_count,
                "new_count": len(compacted),
                "estimated_tokens_before": estimated,
                "estimated_tokens_after": after_estimate,
                "trigger_tokens": trigger,
            })
        # Keep actual-token calibration after rewriting the projection. Otherwise
        # the pre-compaction usage would be counted against it on the next turn.
        before_estimate = estimate_tokens_from_messages(messages)
        saved = max(0, before_estimate - estimate_tokens_from_messages(compacted))
        if max(after_estimate, estimated - saved) >= available:
            emit({"type": "context_capacity_warning", "input_budget": available,
                  "estimated_tokens": max(after_estimate, estimated - saved),
                  "message": "上下文接近容量；已保留任务条件、工具参数、错误和结果，无法安全进一步压缩。"})
        return max(0, last_prompt_tokens - saved)

    def _request_turn(self, emit, trace):
        started = time.time()
        message, usage, finish_reason = self._call_llm()
        duration_ms = int((time.time() - started) * 1000)
        trace.record_model_fallback(self._last_model_attempts)
        self._emit_model_fallback_if_needed(emit)
        trace.model = self.model
        return message, usage, finish_reason, duration_ms

    def _record_turn_usage(self, usage) -> None:
        usage_tokens = int(usage.get("total_tokens", 0) or 0)
        if usage_tokens <= 0 and self.budget.estimate_when_usage_missing:
            self.budget.add_tokens(estimate_tokens_from_messages(self.messages))
        else:
            self.budget.add_usage(usage)

    def _tool_decisions(self, tool_calls) -> list[dict]:
        decisions = []
        for tool_call in tool_calls:
            func_name = tool_call.function.name
            try:
                decisions.append({
                    "tool": func_name,
                    "params": self._parse_arguments(tool_call.function.arguments),
                })
            except Exception:  # noqa: BLE001
                decisions.append({"tool": func_name, "params": {}})
        return decisions

    def _finish_answer(
        self,
        message,
        user_question,
        session_id,
        request_id,
        semantic_embedding,
        emit,
        emit_summary,
        trace,
    ) -> str:
        checkpoint("before_answer")
        started = time.time()
        non_stream = sanitize_answer(self._message_content(message) or "")
        stream_generated = False
        if non_stream:
            answer = non_stream
            emit({"type": "answer_chunk", "text": answer})
        else:
            stream_generated = True
            try:
                answer = self._call_llm_stream(emit)
            except ExecutionStopped:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("[流式答案] 生成失败，回退到非流式结果", exc_info=True)
                answer = self._message_content(message) or ""
                if answer:
                    emit({"type": "answer_chunk", "text": answer})
            answer = sanitize_answer(answer)

        checkpoint("answer_complete")

        stream_ms = int((time.time() - started) * 1000)
        stream_tokens = (
            estimate_tokens_from_text(answer)
            if stream_generated and self.budget.estimate_when_usage_missing
            else 0
        )
        self.budget.add_tokens(stream_tokens)
        trace.record_budget(
            self.budget.check(self.model).status,
            self.budget.total_tokens,
            self.budget.limits(),
        )
        if stream_generated:
            trace.record_answer_stream(stream_ms)
        self.messages.append(self._attach_query_tables({"role": "assistant", "content": answer}))
        trace_log(logger, "info", request_id, f"[最终答案] {answer}")
        self._store_semantic_cache(
            session_id, user_question, answer, semantic_embedding
        )
        self._sink_plan(session_id, user_question, semantic_embedding)
        emit_summary("success", answer_preview=answer)
        return answer
