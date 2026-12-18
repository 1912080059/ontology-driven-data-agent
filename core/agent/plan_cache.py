"""Agent 计划缓存的短路执行与验证后沉淀。"""
from __future__ import annotations

import json
import re

from config.llm_config import get_plan_cache_config
from core.agent.compaction import sanitize_answer
from core.storage.cache import INTENT_READ, classify_intent
from core.observability.logger import setup_logger
from core.storage.plan_cache import build_plan_entry, extract_sql_literals
from core.tools.tool_executor import execute_tool
from core.runtime.execution import ExecutionStopped, checkpoint, tool_operation

logger = setup_logger("agent")


class PlanCacheMixin:
    """提供计划缓存命中执行与计划模板沉淀能力。"""

    def _verified_plan_short_circuit(self, question: str, emit, trace) -> str | None:
        """Replay one offline-verified exact query, with a safe fallback on any miss."""
        if not self._plan_request_is_standalone(question):
            return None
        from core.learning.verified_plans import find_plan
        from core.runtime.sql_safety import NotSelectOnly, assert_select_only

        plan = find_plan(question)
        if plan is None:
            return None
        try:
            sql = assert_select_only(plan.get("sql", ""))
        except NotSelectOnly:
            return None
        params = {"sql": sql}
        with tool_operation("query_data"):
            try:
                result = execute_tool("query_data", params, emit=emit, defer_skill_end=True)
            except ExecutionStopped:
                raise
            except Exception as exc:  # noqa: BLE001
                result = {"success": False, "error": str(exc), "error_code": "TOOL_EXECUTION"}
        result, rows = self._validate_plan_query_result(result)
        success = rows is not None
        evidence_result = self._register_sql_result(result) if success else result
        self._record_tool_evidence("query_data", params, evidence_result)
        trace.record_tool(0, "query_data", params, success, result["duration_ms"],
                          result.get("error"), result.get("error_code"))
        checkpoint("verified_plan_query_complete")
        if not success:
            return None
        self._last_sql = sql
        self._emit_deferred_skill_end("query_data", params, evidence_result, True,
                                      result["duration_ms"], emit)
        if len(rows) == 1 and len(rows[0]) == 1:
            answer = "查询结果：" + str(next(iter(rows[0].values())))
        elif rows and all(len(row) == 1 for row in rows):
            answer = "共 %d 条结果：\n" % len(rows) + "\n".join(
                f"{index}. {next(iter(row.values()))}"
                for index, row in enumerate(rows[:20], 1)
            )
            if len(rows) > 20:
                answer += f"\n…（仅显示前 20 条，共 {len(rows)} 条）"
        else:
            rendered = self._format_rows_answer(rows, 1.0).split("\n", 1)
            answer = rendered[1] if len(rendered) > 1 else rendered[0]
        trace.record_cache_hit(kind="verified_plan", direct=True)
        emit({"type": "answer_cached", "text": answer,
              "cache": {"kind": "verified_plan", "plan_id": plan["id"]}})
        return answer

    def _plan_request_is_standalone(self, question: str) -> bool:
        """没有 resolved task state：仅自动复用/沉淀无历史的独立首轮。

        调用点已追加当前 user；沉淀时可能已有本轮 assistant/tool。任何更早的
        对话、具名上下文、持久化摘要或旧 system 摘要都拒绝，不靠词法猜上下文。
        经验等注入改变当前原文时也保守 miss；storage 独立复用不受此限制。
        """
        if re.search(r"它|这些|那些|这个|那个|上述|刚才|之前|同上|第二|不对|不是|说错|纠正|\b(it|those|these|previous|instead|wrong)\b", question, re.I):
            return False
        memory = getattr(self, "memory", None)
        if getattr(memory, "has_summary", False) or getattr(memory, "_summary", ""):
            return False
        messages = getattr(self, "messages", None)
        if not isinstance(messages, list):
            return False
        found_current = False
        for message in messages:
            if not isinstance(message, dict):
                return False
            role = message.get("role")
            content = message.get("content")
            if message.get("name") == "conversation_memory":
                return False
            if role in ("system", "developer"):
                if found_current or (isinstance(content, str) and "=== 历史对话摘要 ===" in content):
                    return False
                continue
            if role == "user":
                if found_current or message.get("name") or content != question:
                    return False
                found_current = True
            elif not found_current or role not in ("assistant", "tool"):
                return False
        return found_current

    @staticmethod
    def _validate_plan_query_result(result) -> tuple[dict, list | None]:
        """独立验证 query_data 两层协议；错误/未知 shape 绝不转换成零行。

        不依赖通用 success helper（外层 success=True 可能掩盖内层 SQL 错误）。
        返回分离的失败信封供 trace/evidence 使用，保留原始 payload，不改上游对象。
        """
        outer = result if isinstance(result, dict) else {}
        data = outer.get("data")
        rows = data.get("data") if isinstance(data, dict) else None
        error = None
        error_code = "PLAN_QUERY_INVALID_RESULT"
        for envelope in (outer, data):
            if not isinstance(envelope, dict):
                continue
            if ("success" in envelope and envelope["success"] is not True
                    or envelope.get("code") not in (None, 200)
                    or envelope.get("status") not in (None, "success", "ok")
                    or envelope.get("error") or envelope.get("error_code")
                    or envelope.get("error_msg")):
                error = envelope.get("error") or envelope.get("error_msg") or "query_data 返回失败或不明确的成功状态"
                error_code = envelope.get("error_code") or "PLAN_QUERY_FAILED"
                break
            if (envelope.get("truncated") or envelope.get("partial")
                    or "total_count" in envelope and (
                        not isinstance(rows, list)
                        or type(envelope["total_count"]) is not int
                        or envelope["total_count"] != len(rows)
                    )):
                error = "query_data 返回截断/预览数据，不能作为完整结果回答"
                break
        if error is None and (
            not isinstance(result, dict)
            or not (outer.get("success") is True or outer.get("code") == 200)
            or not isinstance(rows, list)
            or not all(isinstance(row, dict) for row in rows)
        ):
            error = "query_data 返回非法结构或缺少明确成功状态，不能判定为空结果"
        duration = outer.get("duration_ms", 0)
        duration_ms = duration if type(duration) is int and duration >= 0 else 0
        if error is not None:
            return {
                **outer, "success": False, "status": "failed", "error": str(error),
                "error_code": str(error_code), "duration_ms": duration_ms,
                "data": data if isinstance(result, dict) else result,
            }, None
        return {**outer, "success": True, "status": "success", "duration_ms": duration_ms}, rows

    @staticmethod
    def _format_rows_answer(rows: list, similarity: float) -> str:
        head = f"（命中历史查询计划 similarity={similarity}，已跳过 LLM 推理直接执行）\n"
        if not rows:
            return head + "查询结果为空。"
        lines = [f"共 {len(rows)} 条结果："]
        for index, row in enumerate(rows[:20], 1):
            if isinstance(row, dict):
                body = "，".join(f"{key}={value}" for key, value in row.items())
            else:
                body = str(row)
            lines.append(f"{index}. {body}")
        if len(rows) > 20:
            lines.append(f"…（仅显示前 20 条，共 {len(rows)} 条）")
        return head + "\n".join(lines)

    def _phrase_rows_with_llm(self, question: str, rows: list) -> str | None:
        # Never ask the model to answer a full-result question from a partial table.
        # Large results use the deterministic formatter with the actual row count.
        if len(rows) > 20:
            return None
        try:
            checkpoint("before_plan_answer_llm")
            payload = json.dumps(rows, ensure_ascii=False)
            response = self._create_completion(self.client,
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": "你是数据问答助手。根据给定查询结果直接回答用户问题，简洁准确，不要编造。",
                    },
                    {"role": "user", "content": f"问题：{question}\n查询结果(JSON)：{payload}"},
                ],
            )
            return sanitize_answer(response.choices[0].message.content or "")
        except ExecutionStopped:
            raise
        except Exception:  # noqa: BLE001
            logger.warning("[计划缓存] LLM 表述失败，回退结构化答案", exc_info=True)
            return None

    def _plan_cache_short_circuit(
        self,
        session_id: str,
        question: str,
        embedding: list[float] | None,
        emit,
        trace,
    ) -> str | None:
        if (not self.plan_cache.enabled or not embedding
            or not self._plan_request_is_standalone(question)):
            return None
        plan = self.plan_cache.get(
            session_id, embedding, self._ontology_signature(), question
        )
        if plan is None or plan.intent != INTENT_READ:
            return None
        params = {"sql": plan.sql}
        with tool_operation("query_data"):
            try:
                result = execute_tool("query_data", params, emit=emit, defer_skill_end=True)
            except ExecutionStopped:
                raise
            except Exception as exc:  # noqa: BLE001 — read-only fast path falls back
                result = {"success": False, "error": str(exc), "error_code": "TOOL_EXECUTION"}
        result, rows = self._validate_plan_query_result(result)
        success = rows is not None
        evidence_result = self._register_sql_result(result) if success else result
        if hasattr(self, "_record_tool_evidence"):
            self._record_tool_evidence("query_data", params, evidence_result)
        trace.record_tool(
            turn=0, tool="query_data", params=params,
            success=success,
            duration_ms=result["duration_ms"],
            error_code=result.get("error_code"), error_msg=result.get("error"),
        )
        if success:
            self._emit_deferred_skill_end(
                "query_data", params, evidence_result, True, result["duration_ms"], emit,
            )
        else:
            # Invalid payloads need not be JSON-serializable. Do not render them as rows.
            emit({
                "type": "skill_end", "skill": "query_data", "success": False,
                "duration_ms": result["duration_ms"], "result_preview": "",
                "params_preview": json.dumps(params, ensure_ascii=False)[:600],
                "error_code": result["error_code"], "error_msg": result["error"],
            })
        checkpoint("plan_query_complete")
        if rows is None:
            self.plan_cache.misses += 1
            return None
        # rows comes from the original validated payload, never the handle preview.
        answer = None
        if bool((get_plan_cache_config() or {}).get("answer_llm", False)):
            answer = self._phrase_rows_with_llm(question, rows)
        if not answer:
            answer = self._format_rows_answer(rows, plan.similarity)
        checkpoint("plan_answer_complete")
        trace.record_cache_hit(kind="plan", similarity=plan.similarity, direct=True)
        emit({
            "type": "answer_cached",
            "text": answer,
            "cache": {"kind": "plan", "similarity": plan.similarity},
        })
        return answer

    def _sink_plan(
        self, session_id: str, question: str, embedding: list[float] | None
    ) -> None:
        if (not self.plan_cache.enabled or not embedding
            or not self._plan_request_is_standalone(question)):
            return
        if classify_intent(question) != INTENT_READ:
            return
        if not self._last_sql or self._last_valid_paths is None:
            return
        literals = extract_sql_literals(self._last_sql)
        slot_values = [
            value
            for value in dict.fromkeys(literals)
            if value and question.count(value) == 1
        ]
        if not slot_values:
            return
        entry = build_plan_entry(
            question=question,
            embedding=embedding,
            valid_paths=self._last_valid_paths,
            sql=self._last_sql,
            slot_values=slot_values,
            schema_signature=self._ontology_signature(),
        )
        if entry is not None:
            self.plan_cache.set(session_id, entry)
