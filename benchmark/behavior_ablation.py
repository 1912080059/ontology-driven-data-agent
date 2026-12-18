"""Offline diagnostic controller factory; never imported by production code.

Call only inside behavior.run_case's serial offline sandbox. Importing this
module alone does not import the agent/runtime or mutate ExecutionControl.
"""
from __future__ import annotations


ABLATION_DISCLAIMER = (
    "反事实对照：同一组 cases、LLM 脚本和工具替身，仅在离线 sandbox 内关闭取消、"
    "deadline、工具 quota 的执行准入控制；不是实际旧版本，也不是真实生产模型准确率。"
    "两组均由独立 grader 使用基线原始 expect 判分，不为 ablation 改写期望；"
    "关闭控制后的 FAIL 是预期实验现象，但 runtime/offline/协议错误不是预期失败。"
    "确认门控、去重、结果协议及 operation 派发计数仍使用真实逻辑，每场景最多 16 次工具派发。"
    "confirmed_write_then_cancel 关闭取消后不再出现 cancelled 状态是预期，"
    "其脚本没有额外工具调用，不要求派发差额大于零。"
    "原始 transcript 中随机 confirm_token 是离线 fixture，不是真实凭据。"
)


def create_diagnostic_control(**kwargs):
    """Keep the real API/accounting, suppress only the three admission stops.

    ExecutionControl routes cancellation, deadline observation and quota checks
    through _stop_locked. Suppressing that latch lets its unmodified guard and
    operation proceed, including actual charging, in-flight registration,
    notifications and cleanup. cancel still records cancellation_requested;
    clock, configured limits and finished-request protection remain intact.
    No monkeypatch, global mode or replacement production class is installed.
    """
    from core.runtime.execution import ExecutionControl

    class DiagnosticControl(ExecutionControl):
        def _stop_locked(self, code: str, reason: str) -> bool:
            if code in {"REQUEST_CANCELLED", "DEADLINE_EXCEEDED", "TOOL_BUDGET_EXCEEDED"}:
                return False
            return super()._stop_locked(code, reason)

    return DiagnosticControl(**kwargs)