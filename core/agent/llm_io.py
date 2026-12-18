"""
LLM 调用与响应解析 Mixin —— 从 agent_loop 抽出。

负责：function-calling 调用与模型降级、流式生成、模型降级事件、响应对象解析。
由 AgentLoop 多继承使用，依赖 self.client/self.model/self.messages 等实例属性。
"""
from __future__ import annotations

import json
import time
from contextlib import nullcontext
from typing import Any

from config.llm_config import create_llm_client
from core.agent.compaction import sanitize_answer
from core.runtime.exceptions import LLMError, classify_llm_exception
from core.observability.logger import setup_logger
from core.runtime.model_fallback import ModelAttempt, build_model_chain, should_fallback
from core.observability.trace import extract_usage
from core.runtime.execution import ExecutionStopped, checkpoint, get_execution_control
from core.tools.tool_executor import _tool_result_failure

logger = setup_logger("agent")

# 句柄类参数每次检索都会重新分配，不能参与防重指纹
_VOLATILE_KEYS = frozenset({"path_id", "result_id"})

# 仅此现有契约具有集合语义；不能把所有同名字段或所有 list 都排序。
_SET_LIKE_PARAMS = {"semantic_retrieval": frozenset({"entities"})}


class LLMClientMixin:
    """LLM 请求发送、模型降级链路与响应对象解析。"""

    @staticmethod
    def _create_completion(client, **kwargs):
        control = get_execution_control()
        scope = control.operation(str(kwargs.get("model", "llm")), kind="llm") if control else nullcontext()
        with scope:
            return client.chat.completions.create(**kwargs)

    def _call_llm(self):
        """调用 LLM，使用原生 function calling 模式。"""
        attempts: list[dict] = []
        errors: list[LLMError] = []
        chain = self._model_chain or build_model_chain(self._runtime_cfg)

        for index, model_cfg in enumerate(chain):
            checkpoint("before_llm_attempt")
            model_name = str(model_cfg.get("model") or self.model)
            started = time.time()
            try:
                client = self.client if index == 0 else create_llm_client(model_cfg)
                response = self._create_completion(client,
                    model=model_name,
                    messages=(self._messages_with_evidence() if hasattr(self, "_messages_with_evidence") else self.messages),
                    tools=self._tools,
                    tool_choice="auto",
                )
                duration_ms = int((time.time() - started) * 1000)
                attempts.append(ModelAttempt(
                    index=index,
                    provider=str(model_cfg.get("provider", "")),
                    model=model_name,
                    base_url=str(model_cfg.get("base_url") or ""),
                    status="success",
                    duration_ms=duration_ms,
                ).to_dict())
                if index > 0:
                    self.client = client
                    self.model = model_name
                    self._model_chain = [model_cfg, *chain[index + 1:]]
                self._last_model_attempts = attempts
                choice = self._extract_first_choice(response)
                message = self._get_obj_value(choice, "message")
                finish_reason = str(self._get_obj_value(choice, "finish_reason", "") or "")
                return message, extract_usage(response), finish_reason
            except ExecutionStopped:
                raise
            except Exception as exc:  # noqa: BLE001
                checkpoint("llm_attempt_failed")
                classified = classify_llm_exception(exc, model=model_name)
                errors.append(classified)
                duration_ms = int((time.time() - started) * 1000)
                attempts.append(ModelAttempt(
                    index=index,
                    provider=str(model_cfg.get("provider", "")),
                    model=model_name,
                    base_url=str(model_cfg.get("base_url") or ""),
                    status="failed",
                    code=classified.code,
                    message=str(classified),
                    duration_ms=duration_ms,
                ).to_dict())
                if not should_fallback(classified, model_cfg, chain[index + 1:]):
                    self._last_model_attempts = attempts
                    raise classified

        self._last_model_attempts = attempts
        raise LLMError(
            "所有模型均失败",
            code="LLM_ALL_FALLBACKS_FAILED",
            detail={"attempts": attempts, "errors": [error.code for error in errors]},
        )

    def _call_llm_stream(self, emit) -> str:
        """流式生成最终答案，并逐 chunk 推送给前端。"""
        try:
            # 传入 tools + tool_choice="none"：让 DeepSeek 知晓工具协议但禁止调用，
            # 从根源上抑制其以 DSML 纯文本形式输出工具调用（否则只能靠 sanitize 兜底截断）
            response_stream = self._create_completion(self.client,
                model=self.model,
                messages=(self._messages_with_evidence() if hasattr(self, "_messages_with_evidence") else self.messages),
                tools=self._tools,
                tool_choice="none",
                stream=True,
            )
        except ExecutionStopped:
            raise
        except Exception as exc:  # noqa: BLE001
            raise classify_llm_exception(exc, model=self.model) from exc

        try:
            control = get_execution_control()
            scope = control.operation("answer_stream", kind="llm") if control else nullcontext()
            with scope:
                return self._consume_answer_stream(response_stream, emit)
        finally:
            close = getattr(response_stream, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    logger.warning("[流式答案] 关闭流失败", exc_info=True)

    def _consume_answer_stream(self, response_stream, emit) -> str:
        checkpoint("stream_ready")

        if not hasattr(response_stream, "__iter__"):
            content = self._extract_response_message_content(response_stream)
            if content:
                emit({"type": "answer_chunk", "text": content})
            return content or ""

        full_content = ""
        for chunk in response_stream:
            checkpoint("answer_stream_chunk")
            delta_content = self._extract_stream_delta_content(chunk)
            if not delta_content:
                continue
            candidate = full_content + delta_content
            sanitized = sanitize_answer(candidate)
            if len(sanitized) < len(candidate):
                # 检测到 DSML 协议标记：推送截断前的增量后停止流式
                remainder = sanitized[len(full_content):]
                if remainder:
                    emit({"type": "answer_chunk", "text": remainder})
                full_content = sanitized
                logger.warning("[流式答案] 检测到 DSML 工具调用文本，已截断")
                break
            full_content = candidate
            emit({"type": "answer_chunk", "text": delta_content})
        return full_content

    def _emit_model_fallback_if_needed(self, emit) -> None:
        attempts = self._last_model_attempts or []
        success = next((item for item in attempts if item.get("index", 0) > 0 and item.get("status") == "success"), None)
        failed = next((item for item in attempts if item.get("status") == "failed"), None)
        if not success or not failed:
            return
        emit({
            "type": "model_downgraded",
            "from": failed.get("model", ""),
            "to": success.get("model", ""),
            "reason": failed.get("code", ""),
            "attempt": success.get("index", 0),
        })

    # ── 响应对象解析（兼容 dict 与 SDK 对象两种形态）──

    @staticmethod
    def _get_obj_value(obj: Any, key: str, default: Any = None) -> Any:
        if obj is None:
            return default
        if isinstance(obj, dict):
            return obj.get(key, default)
        return getattr(obj, key, default)

    @classmethod
    def _extract_first_choice(cls, response: Any) -> Any:
        choices = cls._get_obj_value(response, "choices", [])
        return choices[0] if choices else None

    @classmethod
    def _message_tool_calls(cls, msg: Any) -> list | None:
        return cls._get_obj_value(msg, "tool_calls")

    @classmethod
    def _message_content(cls, msg: Any) -> str | None:
        return cls._get_obj_value(msg, "content")

    @staticmethod
    def _parse_arguments(arguments) -> dict:
        """解析 tool_call 的 arguments 为 dict。"""
        if isinstance(arguments, str):
            try:
                return json.loads(arguments)
            except (json.JSONDecodeError, TypeError):
                return {}
        return arguments or {}

    @staticmethod
    def _tool_call_fingerprint(func_name: str, params: dict) -> str:
        """工具调用指纹：键排序，列表默认保序，仅白名单顶层字段按集合比较。

        attributes、区间端点、路径边和排序优先级等序列的顺序影响语义。
        semantic_retrieval.entities 保留已有的交换顺序去重契约。
        """
        # 句柄 ID 每次检索都会重新分配，同参调用会因此穿透防重
        stable = {k: v for k, v in (params or {}).items() if k not in _VOLATILE_KEYS}
        for key in _SET_LIKE_PARAMS.get(func_name, ()):
            value = stable.get(key)
            if isinstance(value, list) and all(isinstance(item, str) for item in value):
                stable[key] = sorted(value)
        try:
            canon = json.dumps(stable, ensure_ascii=False,
                               sort_keys=True, default=str)
        except (TypeError, ValueError):
            canon = str(stable)
        return f"{func_name}::{canon}"

    @staticmethod
    def _tool_result_success(result: dict) -> bool:
        """与执行器共用状态契约；成功标志不能覆盖同层/嵌套的明确失败。"""
        return _tool_result_failure(result) is None

    @staticmethod
    def _extract_stream_delta_content(chunk: Any) -> str:
        choices = getattr(chunk, "choices", None)
        if choices is None and isinstance(chunk, dict):
            choices = chunk.get("choices")
        if not choices:
            return ""

        choice = choices[0]
        delta = getattr(choice, "delta", None)
        if delta is None and isinstance(choice, dict):
            delta = choice.get("delta")
        if not delta:
            return ""

        if isinstance(delta, dict):
            return delta.get("content") or ""
        return getattr(delta, "content", None) or ""

    @staticmethod
    def _extract_response_message_content(response: Any) -> str | None:
        choices = getattr(response, "choices", None)
        if choices is None and isinstance(response, dict):
            choices = response.get("choices")
        if not choices:
            return None

        choice = choices[0]
        message = getattr(choice, "message", None)
        if message is None and isinstance(choice, dict):
            message = choice.get("message")
        if not message:
            return None

        if isinstance(message, dict):
            return message.get("content")
        return getattr(message, "content", None)
