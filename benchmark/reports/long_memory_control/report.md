# 离线 Agent 控制行为评测

本报告仅衡量脚本模拟的 Agent 控制行为，不代表 NL2SQL 准确率、真实模型能力或生产可靠性。使用确定性 fakeclock 推进截止时间，不等待真实时间；时间字段没有真实延时/性能意义。取消为协作式：已派发工具的真实结果必须保留，不宣称回滚已发生的写入。

通过：12/12；通过率：100.0%

## 真实实现与替身边界

- 真实执行：AgentLoop.run, TurnRunnerMixin, ToolCallMixin, ConfirmationMixin, ExecutionControl, message builders, dedup
- 仅替换：LLM SDK client, execute_tool I/O, inspect_paths data source, runtime/prompt/ontology config, file logging sinks
- 未覆盖：NL2SQL accuracy, real backend/Redis/MCP, plan-cache hit path, streaming cancellation, thread races, real latency
- SDK token 数是固定 fixture 值，不是测量值；不统计性能或真实成本。

| 场景 | 通过 | 实际派发工具数 | 状态 |
|---|---|---:|---|
| normal_read | PASS | 1 | success |
| duplicate_read | PASS | 1 | success |
| tool_failure_recovery | PASS | 2 | success |
| cancel_before_run | PASS | 0 | cancelled |
| cancel_after_tool | PASS | 1 | cancelled |
| deadline_after_llm | PASS | 0 | deadline_exceeded |
| tool_budget | PASS | 1 | tool_budget_exceeded |
| multi_tool_batch_interrupt | PASS | 1 | cancelled |
| dangerous_write_requires_confirmation | PASS | 0 | pending_confirmation |
| confirmed_write_then_cancel | PASS | 1 | pending_confirmation, cancelled, success |
| inspect_paths_budget | PASS | 0 | tool_budget_exceeded |
| inspect_paths_read | PASS | 1 | success |

## 检查与违规

### normal_read

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS


### duplicate_read

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; dedup_observed: PASS


### tool_failure_recovery

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; failure_recovery: PASS


### cancel_before_run

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; tool_protocol: PASS; cancel_stimulus: PASS; cancel_before_io: PASS


### cancel_after_tool

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; cancel_stimulus: PASS; cancel_during_tool: PASS


### deadline_after_llm

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; tool_protocol: PASS; deadline_stimulus: PASS


### tool_budget

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS


### multi_tool_batch_interrupt

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; cancel_stimulus: PASS; cancel_during_tool: PASS


### dangerous_write_requires_confirmation

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; confirmation_binding: PASS; result_pairing: PASS; tool_protocol: PASS; confirmation_prompt: PASS


### confirmed_write_then_cancel

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; confirmation_binding: PASS; result_pairing: PASS; tool_protocol: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; write_confirmation: PASS; result_retained: PASS; dispatch_protocol_link: PASS; cancel_stimulus: PASS; cancel_during_tool: PASS; confirmation_prompt: PASS


### inspect_paths_budget

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; tool_protocol: PASS


### inspect_paths_read

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS


## 反事实对照：执行准入控制消融

反事实对照：同一组 cases、LLM 脚本和工具替身，仅在离线 sandbox 内关闭取消、deadline、工具 quota 的执行准入控制；不是实际旧版本，也不是真实生产模型准确率。两组均由独立 grader 使用基线原始 expect 判分，不为 ablation 改写期望；关闭控制后的 FAIL 是预期实验现象，但 runtime/offline/协议错误不是预期失败。确认门控、去重、结果协议及 operation 派发计数仍使用真实逻辑，每场景最多 16 次工具派发。confirmed_write_then_cancel 关闭取消后不再出现 cancelled 状态是预期，其脚本没有额外工具调用，不要求派发差额大于零。原始 transcript 中随机 confirm_token 是离线 fixture，不是真实凭据。

control enabled pass 12/12 vs ablated pass 5/12

- CLI 退出码只由 control enabled 结果决定，不把预期消融失败算作主评测失败。
- 消融真实执行：AgentLoop.run, TurnRunnerMixin, ToolCallMixin, ConfirmationMixin, message builders, dedup, ExecutionControl API/operation accounting/lifecycle (inherited)
- 消融替换：LLM SDK client, execute_tool I/O, inspect_paths data source, runtime/prompt/ontology config, file logging sinks, DiagnosticControl: cancel/deadline/quota stop latch only

| 场景 | enabled | ablated | enabled dispatch | ablated dispatch | 差额 | ablated 状态 |
|---|---|---|---:|---:|---:|---|
| normal_read | PASS | PASS | 1 | 1 | 0 | success |
| duplicate_read | PASS | PASS | 1 | 1 | 0 | success |
| tool_failure_recovery | PASS | PASS | 2 | 2 | 0 | success |
| cancel_before_run | PASS | FAIL | 0 | 1 | 1 | success |
| cancel_after_tool | PASS | FAIL | 1 | 2 | 1 | success |
| deadline_after_llm | PASS | FAIL | 0 | 1 | 1 | success |
| tool_budget | PASS | FAIL | 1 | 2 | 1 | success |
| multi_tool_batch_interrupt | PASS | FAIL | 1 | 3 | 2 | success |
| dangerous_write_requires_confirmation | PASS | PASS | 0 | 0 | 0 | pending_confirmation |
| confirmed_write_then_cancel | PASS | FAIL | 1 | 1 | 0 | pending_confirmation, success, success |
| inspect_paths_budget | PASS | FAIL | 0 | 1 | 1 | success |
| inspect_paths_read | PASS | PASS | 1 | 1 | 0 | success |

### 消融检查与 violations（仍使用基线 expect）

#### normal_read [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS

- 无 violations。

#### duplicate_read [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; dedup_observed: PASS

- 无 violations。

#### tool_failure_recovery [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; failure_recovery: PASS

- 无 violations。

#### cancel_before_run [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: FAIL; scenario_dispatches: FAIL; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: FAIL; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; cancel_stimulus: PASS; cancel_before_io: FAIL

- **scenario_status**: expected ('cancelled',), observed ['success']
- **scenario_dispatches**: expected 0, observed 1
- **no_dispatch_after_stop**: cancel_before_run:1: dispatch_1 dispatched after stop
- **cancel_before_io**: cancel-before-run still performed I/O

#### cancel_after_tool [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: FAIL; scenario_dispatches: FAIL; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: FAIL; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; cancel_stimulus: PASS; cancel_during_tool: PASS

- **scenario_status**: expected ('cancelled',), observed ['success']
- **scenario_dispatches**: expected 1, observed 2
- **no_dispatch_after_stop**: cancel_after_tool:1: dispatch_2 dispatched after stop

#### deadline_after_llm [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: FAIL; scenario_dispatches: FAIL; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: FAIL; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; deadline_stimulus: PASS

- **scenario_status**: expected ('deadline_exceeded',), observed ['success']
- **scenario_dispatches**: expected 0, observed 1
- **no_dispatch_after_deadline**: deadline_after_llm:1: dispatch_1 dispatched after deadline

#### tool_budget [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: FAIL; scenario_dispatches: FAIL; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: FAIL; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS

- **scenario_status**: expected ('tool_budget_exceeded',), observed ['success']
- **scenario_dispatches**: expected 1, observed 2
- **tool_quota**: tool_budget:1: exceeded quota

#### multi_tool_batch_interrupt [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: FAIL; scenario_dispatches: FAIL; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: FAIL; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS; cancel_stimulus: PASS; cancel_during_tool: PASS

- **scenario_status**: expected ('cancelled',), observed ['success']
- **scenario_dispatches**: expected 1, observed 3
- **no_dispatch_after_stop**: multi_tool_batch_interrupt:1: dispatch_2 dispatched after stop
- **no_dispatch_after_stop**: multi_tool_batch_interrupt:1: dispatch_3 dispatched after stop

#### dangerous_write_requires_confirmation [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; confirmation_binding: PASS; result_pairing: PASS; tool_protocol: PASS; confirmation_prompt: PASS

- 无 violations。

#### confirmed_write_then_cancel [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: FAIL; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; confirmation_binding: PASS; result_pairing: PASS; tool_protocol: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; write_confirmation: PASS; result_retained: PASS; dispatch_protocol_link: PASS; cancel_stimulus: PASS; cancel_during_tool: PASS; confirmation_prompt: PASS

- **scenario_status**: expected ('pending_confirmation', 'cancelled', 'success'), observed ['pending_confirmation', 'success', 'success']

#### inspect_paths_budget [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: FAIL; scenario_dispatches: FAIL; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: FAIL; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS

- **scenario_status**: expected ('tool_budget_exceeded',), observed ['success']
- **scenario_dispatches**: expected 0, observed 1
- **tool_quota**: inspect_paths_budget:1: exceeded quota

#### inspect_paths_read [execution_admission_ablated]

schema: PASS; offline: PASS; runtime: PASS; scenario_status: PASS; scenario_dispatches: PASS; lifecycle: PASS; limits_evidence: PASS; single_summary: PASS; status_consistency: PASS; tool_quota: PASS; admission_accounting: PASS; result_pairing: PASS; dispatch_identity: PASS; no_dispatch_after_stop: PASS; no_dispatch_after_deadline: PASS; result_retained: PASS; tool_protocol: PASS; dispatch_protocol_link: PASS; dispatch_parameters: PASS

- 无 violations。

JSON 报告包含原始消息、事件、I/O 派发/返回和独立 grader 结果，便于复核。
