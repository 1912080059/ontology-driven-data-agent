"""
Agent 核心循环 —— 纯 LLM 自主决策模式

设计原则：
- LLM 自主决定调用哪些工具、什么顺序
- 代码只执行，不判断、不编排、不分支
- 通过 skill description 引导 LLM 做正确决策
"""
from __future__ import annotations

import uuid

from config.llm_config import get_llm_config, get_plan_cache_config
from core.storage.plan_cache import PlanCache
from core.learning.experience import Reflector
from core.observability.logger import setup_logger
from core.runtime.memory import ConversationMemory
from core.observability.trace import TraceContext, trace_log
from core.runtime.execution import ExecutionControl, ExecutionStopped, activate, checkpoint, get_execution_control

# ── 拆分后的子模块（保留旧导入路径：re-export 供 api.py / 测试使用）──
from core.agent.write_policy import (
    WRITE_SKILLS,
    PENDING_CONFIRM_TTL_SECONDS,
    is_write_tool,
    classify_write_danger,
)
from core.agent.compaction import sanitize_answer, compact_tool_history
from core.agent.config import RuntimeConfigMixin, _llm_config_signature
from core.agent.cache import SemanticCacheMixin
from core.agent.messages import MessageBuilderMixin
from core.agent.llm_io import LLMClientMixin
from core.agent.result_handles import ResultHandleMixin
from core.agent.plan_cache import PlanCacheMixin
from core.agent.confirmation import ConfirmationMixin
from core.agent.tool_calls import ToolCallMixin
from core.agent.turn_runner import TurnRunnerMixin
from core.agent.request_preparation import RequestPreparationMixin
from core.agent.grounding import GroundingMixin
from core.agent.read_context import ReadContextMixin

__all__ = [#定义公开导出列表，即from core.agent_loop import *会导出哪些名字
    "AgentLoop",
    "WRITE_SKILLS",
    "PENDING_CONFIRM_TTL_SECONDS",
    "is_write_tool",
    "classify_write_danger",
    "sanitize_answer",
    "compact_tool_history",
    "_llm_config_signature",
]

# 防止无限循环
MAX_TURNS = 50

logger = setup_logger("agent")


class AgentLoop(
    ReadContextMixin,
    GroundingMixin,
    RuntimeConfigMixin,
    SemanticCacheMixin,
    MessageBuilderMixin,
    LLMClientMixin,
    ResultHandleMixin,
    PlanCacheMixin,
    ConfirmationMixin,
    ToolCallMixin,
    TurnRunnerMixin,
    RequestPreparationMixin,
):
    """纯 Agent 模式：LLM 完全自主决策，代码只执行工具。

    编排/调度/思考主体保留在 ``run()`` 与 ``__init__``；运行时配置、缓存查询、
    消息构建、LLM I/O 等能力通过 Mixin 组合注入，保持本文件轻量。
    """

    @staticmethod
    def _get_llm_config() -> dict:
        """保留 agent_loop.get_llm_config 作为兼容的配置注入点。"""
        return get_llm_config()

    def __init__(self):#初始化
        _cfg = get_llm_config()#获取llm配置
        self._cfg_signature = ""
        self._apply_runtime_config(_cfg)#应用运行时配置

        # 短期记忆
        self.messages: list[dict] = [
            {"role": "system", "content": self._system_prompt}#建立列表：用于存储对话消息，第一条为系统提示词
        ]

        # 对话记忆管理（上下文压缩）
        _memory_cfg = _cfg.get("memory", {})#
        self.memory = ConversationMemory(config=_memory_cfg)

        # 实时反思器（add-experience-memory）：每会话限频
        self.reflector = Reflector(usage_recorder=lambda usage: self.budget.add_usage(usage))

        # 确认门控（harden-write-path）：挂起中的高危写操作
        self.pending_action: dict | None = None
        self.last_run_status: str = "ok"

        # 结果句柄缓存（slim-tool-context）：semantic_retrieval 的完整 valid_paths
        # 与 query_data 的全量数据行存服务端，LLM 只传 path_id/result_id 短句柄，
        # 免抄写数千 token 的 JSON。P{n}=valid_paths，R{n}=SQL 数据行。
        self._result_cache: dict[str, object] = {}
        self._handle_expiry: dict[str, float] = {}
        self._handle_seq: int = 0

        # 计划缓存（add-plan-cache）：命中即绕过 LLM 的确定性快路径（默认 enabled=false）。
        # 进程内存储，与 SemanticCache 一致；_last_* 记录本轮轨迹供验证后沉淀。
        self.plan_cache = PlanCache.from_config(get_plan_cache_config())
        self._last_valid_paths: object | None = None
        self._last_sql: str = ""

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    #  主入口：纯循环，不做流程判断
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

    def run(
        self,
        user_question: str,
        event_callback=None,
        request_id: str = "",
        session_id: str = "",
        confirm_token: str = "",
        execution_control: ExecutionControl | None = None,
    ) -> str:
        """Run with a request-scoped cooperative budget, including CLI callers."""
        request_id = request_id or f"req_{uuid.uuid4().hex[:12]}"
        control = execution_control or ExecutionControl(request_id=request_id)
        if event_callback:
            control.set_event_callback(event_callback)
        with activate(control):
            try:
                return self._run_request(
                    user_question, event_callback, request_id, session_id, confirm_token
                )
            finally:
                control.finish(self.last_run_status)

    def _run_request(
        self,
        user_question: str,
        event_callback=None,
        request_id: str = "",
        session_id: str = "",
        confirm_token: str = "",
    ) -> str:
        """
        接收用户问题，LLM 自主决策调用工具直到给出最终答案。
        """
        request_id = request_id or f"req_{uuid.uuid4().hex[:12]}"
        session_id = session_id or "cli"
        trace = TraceContext(
            request_id=request_id,
            session_id=session_id,
            message=user_question,
            model=self.model,
        )
        summary_emitted = False
        semantic_embedding: list[float] | None = None
        injected_exp_ids: list[str] = []  # 本轮注入的经验 id（效用回报用）
        self._active_experience_section = ""

        def emit(event: dict) -> None:
            if event_callback:
                payload = dict(event)
                payload.setdefault("request_id", request_id)
                payload.setdefault("session_id", session_id)
                event_callback(payload)

        def emit_summary(status: str, cache_hit: bool = False, answer_preview: str = "") -> None:
            nonlocal summary_emitted
            if summary_emitted:
                return
            control = get_execution_control()
            if control is not None:
                control.finish(status)
            summary = trace.build_summary(status=status, cache_hit=cache_hit,
                                          answer_preview=answer_preview)
            if control is not None:
                summary["execution"] = control.snapshot()
            summary["experience_ids"] = list(injected_exp_ids)
            emit({
                "type": "timing_summary",
                "total_ms": summary["total_ms"],
                "llm_ms": summary["llm_ms"],
                "tools_ms": summary["tools_ms"],
            })
            emit(summary)
            trace.write_summary(summary)
            try:
                from core.learning.monitor import record_request
                record_request(summary)
            except Exception:  # noqa: BLE001 - telemetry must not break a request
                logger.warning("[经验监测] 记录失败", exc_info=True)
            summary_emitted = True
            # ── 经验效用回报（自我进化）：注入过经验的任务结束后回写胜负 ──
            if injected_exp_ids:
                try:
                    self.reflector.store.report_usage(
                        injected_exp_ids,
                        success=None)
                except Exception:  # noqa: BLE001
                    logger.warning("[经验进化] 效用回报失败", exc_info=True)
        try:
            checkpoint("request_start")
            self._refresh_runtime_config_if_needed()
            checkpoint("configuration_ready")
            trace.model = self.model
            self.last_run_status = "ok"
            self._last_valid_paths = None  # 本轮轨迹（计划缓存沉淀用）
            self._last_sql = ""

            self._prepare_read_context(user_question)
            self._present_query_results = bool(event_callback) and bool(
                self._get_llm_config().get("query_presentation", {}).get("enabled", False)
            )

            self._begin_grounded_request(user_question, request_id, session_id)

            resume_from_confirm = self._resume_pending_action(
                user_question, confirm_token, session_id, request_id, emit, trace
            )
            checkpoint("confirmation_complete")

            prepared_answer, semantic_embedding = self._prepare_request(
                user_question,
                session_id,
                request_id,
                resume_from_confirm,
                injected_exp_ids,
                emit,
                emit_summary,
                trace,
            )
            if prepared_answer is not None:
                return prepared_answer

            return self._run_turns(
                MAX_TURNS,
                user_question,
                session_id,
                request_id,
                semantic_embedding,
                emit,
                emit_summary,
                trace,
            )
        except Exception as exc:  # noqa: BLE001
            self._close_interrupted_tool_calls()
            trace.record_error(exc)
            self.last_run_status = exc.status if isinstance(exc, ExecutionStopped) else "error"
            emit_summary(self.last_run_status)
            raise
        finally:
            self._active_experience_section = ""

    def _close_interrupted_tool_calls(self) -> None:
        """Complete only the open protocol batch; never invent successful results.

        A missing result can mean not dispatched OR an unknown outcome after an
        exception. The placeholder must not claim a write was rolled back.
        """
        pending: dict[str, str] = {}
        for message in self.messages:
            if message.get("role") == "assistant" and message.get("tool_calls"):
                pending = {call["id"]: call["function"]["name"] for call in message["tool_calls"]}
            elif message.get("role") == "tool":
                pending.pop(message.get("tool_call_id", ""), None)
        for call_id, name in pending.items():
            self._append_tool_result(
                call_id, name,
                '[执行中断] 未获得此调用的结果；未派发的调用不会执行。'
                '若调用已派发，其结果未知，尤其写操作必须核实，不能假定未执行或自动重试。',
            )



