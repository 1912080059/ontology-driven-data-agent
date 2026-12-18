# Core 目录结构

- `agent/`：AgentLoop 及其阶段组件；`request_preparation.py` 负责请求准备，`turn_runner.py` 负责 LLM 轮询，`tool_calls.py` 负责工具执行，`confirmation.py` 负责高危写确认。
- `runtime/`：预算、异常、对话记忆和模型降级。
- `observability/`：日志、Trace 和 LLM 调用录制。
- `storage/`：语义缓存、计划缓存和会话存储。
- `learning/`：经验反思与学习技能。
- `tools/`：工具执行器与 MCP 客户端。

`core.agent_loop` 是稳定兼容入口；完整实现位于 `core.agent.loop`。新增代码应放入对应职责子包，避免继续堆积在 `core/` 根目录。

根目录的 `experience`、`learned_skills`、`plan_cache`、`session_store`、`tool_executor` 也仅保留兼容入口，分别指向 `learning`、`storage`、`tools` 中的唯一实现。它们直接共享模块对象（包括内部状态与测试补丁），不再维护平行实现。新代码请直接导入职责子包。
