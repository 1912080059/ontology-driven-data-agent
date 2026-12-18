"""进入 LLM 轮询前的请求准备与缓存短路。"""
from __future__ import annotations

from core.learning.experience import build_experience_injection
from core.observability.logger import setup_logger
from core.observability.trace import trace_log
from core.storage.cache import INTENT_READ, INTENT_WRITE, classify_intent
from core.runtime.execution import checkpoint

logger = setup_logger("agent")


class RequestPreparationMixin:
    """注入经验、记录输入，并执行各级缓存检查。"""

    def _prepare_request(
        self,
        user_question: str,
        session_id: str,
        request_id: str,
        resume_from_confirm: bool,
        injected_exp_ids: list[str],
        emit,
        emit_summary,
        trace,
    ) -> tuple[str | None, list[float] | None]:
        checkpoint("request_preparation")
        experience_section = (
            "" if resume_from_confirm else self._inject_experience(
                user_question, request_id, injected_exp_ids
            )
        )
        self._reflect_user_correction(user_question, emit)
        checkpoint("experience_ready")
        if not resume_from_confirm:
            self._active_experience_section = experience_section
            self.messages.append({"role": "user", "content": user_question})
            trace.record_user_input()
        trace_log(logger, "info", request_id, f"[用户问题] {user_question}")

        # Cache hits must not bypass history maintenance indefinitely.
        self._compress_initial_history(request_id, emit)

        cached_answer = (
            None if resume_from_confirm else self._check_recent_answer(user_question)
        )
        if cached_answer:
            trace_log(logger, "info", request_id, "[上下文缓存] 命中，跳过所有工具调用")
            trace.record_cache_hit(kind="exact")
            emit({"type": "answer_cached", "text": cached_answer})
            emit_summary("cache_hit", cache_hit=True, answer_preview=cached_answer)
            return cached_answer, None

        if not resume_from_confirm:
            plan_answer = self._verified_plan_short_circuit(user_question, emit, trace)
            if plan_answer is not None:
                self.messages.append({"role": "assistant", "content": plan_answer})
                emit_summary("cache_hit", cache_hit=True, answer_preview=plan_answer)
                return plan_answer, None

        semantic_embedding, semantic_match, question_intent = self._semantic_lookup(
            user_question, session_id, resume_from_confirm, request_id
        )
        checkpoint("semantic_lookup_complete")
        if semantic_match:
            direct_answer = self._apply_semantic_match(
                semantic_match, request_id, emit, emit_summary, trace
            )
            if direct_answer is not None:
                return direct_answer, semantic_embedding

        if not resume_from_confirm and question_intent == INTENT_READ:
            plan_answer = self._plan_cache_short_circuit(
                session_id, user_question, semantic_embedding, emit, trace
            )
            if plan_answer is not None:
                self.messages.append({"role": "assistant", "content": plan_answer})
                trace_log(logger, "info", request_id, "[计划缓存] 命中短路，跳过 LLM 主循环")
                emit_summary("cache_hit", cache_hit=True, answer_preview=plan_answer)
                return plan_answer, semantic_embedding

        return None, semantic_embedding

    @staticmethod
    def _load_experience(user_question):
        try:
            return build_experience_injection(user_question)
        except Exception:  # noqa: BLE001
            logger.warning("[经验记忆] 构建注入区块失败，跳过", exc_info=True)
            return "", []

    def _inject_experience(self, user_question, request_id, injected_exp_ids):
        section, experience_ids = self._load_experience(user_question)
        injected_exp_ids.extend(experience_ids)
        if section:
            trace_log(
                logger,
                "info",
                request_id,
                f"[经验记忆] 已构建历史经验区块（{len(section)} 字符），将随本轮用户消息注入",
            )
        return section

    def _reflect_user_correction(self, user_question, emit) -> None:
        previous_assistant = next(
            (
                message.get("content") or ""
                for message in reversed(self.messages)
                if message.get("role") == "assistant" and message.get("content")
            ),
            "",
        )
        if not self.reflector.is_user_correction(previous_assistant, user_question):
            return
        lesson = self.reflector.reflect(
            self.client,
            self.model,
            user_question,
            signal="user_corrected",
            trace_id=getattr(self, "_grounding_request_id", ""),
            detail=f"上轮回复：{previous_assistant[:200]}",
        )
        if lesson:
            self.messages.append({"role": "user", "content": f"[实时反思教训] {lesson}"})
            emit({"type": "reflection", "signal": "user_corrected", "lesson": lesson})

    def _semantic_lookup(
        self, user_question, session_id, resume_from_confirm, request_id
    ):
        question_intent = classify_intent(user_question)
        if resume_from_confirm:
            return None, None, question_intent
        if question_intent == INTENT_WRITE:
            if self.semantic_cache.enabled:
                trace_log(logger, "info", request_id, "[语义缓存] 写意图问题，跳过缓存")
            return None, None, question_intent
        embedding = self._semantic_embedding(user_question)
        match = self._semantic_cache_match(session_id, user_question, embedding)
        return embedding, match, question_intent

    def _apply_semantic_match(
        self, semantic_match, request_id, emit, emit_summary, trace
    ) -> str | None:
        similarity = float(semantic_match.get("similarity", 0) or 0)
        if semantic_match.get("direct"):
            answer = str(semantic_match.get("answer") or "")
            trace_log(logger, "info", request_id, f"[语义缓存] 直接命中 similarity={similarity}")
            trace.record_cache_hit(kind="semantic", similarity=similarity, direct=True)
            emit({
                "type": "answer_cached",
                "text": answer,
                "cache": {"kind": "semantic", "similarity": similarity},
            })
            emit_summary("cache_hit", cache_hit=True, answer_preview=answer)
            return answer

        trace_log(logger, "info", request_id, f"[语义缓存] partial 命中 similarity={similarity}")
        trace.record_cache_hit(kind="semantic_partial", similarity=similarity, direct=False)
        self.messages[-1]["content"] += (
            "\n\n[历史相似问题参考]\n"
            f"相似问题：{semantic_match.get('cached_question', '')}\n"
            f"历史回答：{semantic_match.get('answer', '')}\n"
            "如果当前问题仍需实时数据，请继续调用工具；否则可以基于该参考直接回答。"
        )
        return None

    def _compress_initial_history(self, request_id, emit) -> None:
        if (self._get_llm_config().get("memory") or {}).get("history_policy", "full") == "full":
            # Full transcript remains the source of model context. Capacity-based
            # conservative compaction still runs before each model dispatch.
            self._model_history_prefix = None
            self._model_history_start = 0
            return
        if getattr(self.memory, "summary_mode", "llm") == "extractive" or self.memory.should_compress(self.messages):
            # Keep the UI transcript (including full tables) intact. The model
            # sees a compact projection plus only newly appended turn messages.
            view = self.memory.compress(self.messages, self.client, self.model,
                                        force=getattr(self.memory, "summary_mode", "llm") == "extractive")
            self._model_history_prefix = list(view)
            self._model_history_start = len(self.messages)
            emit({"type": "memory_compressed", "old_count": len(self.messages), "new_count": len(view)})
            return
