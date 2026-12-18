"""
消息与反思提示构建 Mixin —— 从 agent_loop 抽出。

负责：把 assistant/tool 消息回注历史、格式化工具结果、构建反思提示。
由 AgentLoop 多继承使用，依赖 self.messages 实例属性。
"""
from __future__ import annotations

import json

from config.llm_config import get_llm_config
from core.agent.compaction import truncate_tool_result
from core.observability.logger import setup_logger
from core.tools.tool_executor import format_tool_result

logger = setup_logger("agent")


class MessageBuilderMixin:
    """消息历史回注与反思提示拼接。"""

    def _recent_tool_names(self, limit: int = 12) -> list[str]:
        """仅提取当前用户问题的工具调用，避免上一题污染反思。"""
        from core.agent.history import is_user_turn
        names: list[str] = []
        start = next((i for i in range(len(self.messages) - 1, -1, -1)
                      if is_user_turn(self.messages[i])), 0)
        for m in self.messages[start:]:
            if m.get("role") == "assistant" and m.get("tool_calls"):
                for tc in m["tool_calls"]:
                    fn = (tc.get("function") or {}).get("name") if isinstance(tc, dict) else None
                    if fn:
                        names.append(fn)
        return names[-limit:]

    def _append_assistant_message(self, msg) -> None:
        """将 assistant 消息（含 tool_calls）加入历史。"""
        tool_calls_data = []
        for tc in msg.tool_calls:
            tool_calls_data.append({
                "id": getattr(tc, "id", tc.function.name),
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments if isinstance(tc.function.arguments, str)
                    else json.dumps(tc.function.arguments, ensure_ascii=False),
                },
            })
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": tool_calls_data,
        }
        response_output = getattr(msg, "_responses_output", None)
        if isinstance(response_output, list):
            message["_responses_output"] = response_output
        self.messages.append(message)

    def _append_tool_result(self, tool_call_id: str, func_name: str, content: str) -> None:
        """将工具结果回注到消息历史。"""
        self.messages.append({
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": content,
        })

    def _build_tool_result_message(
        self,
        tool_name: str,
        result: dict,
        extra_hint: str = "",
        global_reflection: str = "",
    ) -> str:
        """格式化工具结果，入场截断后追加轻量反思提示。"""
        result_text = format_tool_result(tool_name, result)
        # 入场截断（cache-friendly-context）：只影响写入消息历史的文本
        _cc_cfg = get_llm_config().get("context_compaction") or {}
        result_text = truncate_tool_result(
            result_text,
            max_lines=int(_cc_cfg.get("tool_result_max_lines", 2000)),
            max_bytes=int(_cc_cfg.get("tool_result_max_bytes", 51200)),
        )
        reflection = self._build_reflection_prompt(tool_name, result)

        if reflection:
            result_text += reflection
            logger.info(f"[反思注入] tool={tool_name}, success={result.get('success', True)}")
        if extra_hint:
            result_text += extra_hint
        if global_reflection:
            result_text += global_reflection
            logger.info(f"[全局反思注入] tool={tool_name}")

        return result_text

    def _build_reflection_prompt(self, tool_name: str, result: dict) -> str:
        """在工具结果后附加反思提示，引导 LLM 评估结果质量。"""
        if not result.get("success", True):
            return (
                "\n\n【反思 - 工具调用失败】\n"
                "1. 分析以上错误信息的根本原因\n"
                "2. 是否可以调整参数后重试？如果可以，调整什么？\n"
                "3. 如果无法修复，是否可以用其他工具或方式达到同样目的？\n"
                "4. 如果是参数格式错误，认真阅读错误提示中的参数说明文档并修正"
            )

        prompts = {
            "semantic_retrieval": (
                "\n\n【下一步】如果 entities 已覆盖问题实体且 field_index 包含所需字段，"
                "直接调用 query_data，并传 path_id、valid_paths=[]；"
                "不要调用 inspect_paths。仅缺少必要字段时才按节点调用 inspect_paths。"
            ),
            "query_data": (
                "\n\n【下一步】若结果非空且字段足以回答问题，直接输出最终答案；"
                "纯读查询禁止调用 query_action。仅结果为空或缺少必要字段时才调整查询。"
            ),
        }
        return prompts.get(tool_name, "")

    @staticmethod
    def _build_global_reflection_prompt(turn: int) -> str:
        """每隔固定轮次注入全局反思，避免 Agent 在低效路径上循环。"""
        return (
            f"\n\n【全局反思 - 第 {turn} 轮】\n"
            "请回顾目前已执行的操作：\n"
            "1. 到目前为止获取的信息是否足够回答用户原始问题？\n"
            "2. 如果不够，还缺少什么信息？\n"
            "3. 当前执行路径是否最高效？是否可以跳过某些步骤？\n"
            "4. 如果足够，请不要继续调用工具，直接输出最终答案。"
        )
