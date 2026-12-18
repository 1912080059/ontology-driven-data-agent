# Ontology_deep 历史设计档案

> 档案索引整理：2026-09-08。这里保存 2026-08-17 围绕 DeepSeek Harness（dsh）与全 TypeScript 迁移方案的讨论、调研观点、裁决和引用核验快照；**不是当前 bentiagent 的实施清单，也不证明当前运行时已迁移到 dsh**。原文中的「当前」「已锁定」「需自建」「待分发」均按材料当时的时间和仓库理解。

## 先看当前项目，再回看设计

| 阅读目的 | 当前对照入口 |
| --- | --- |
| 项目定位、技术栈与系统边界 | [../项目总览.md](../项目总览.md) |
| Python AgentLoop、工具、状态与安全设计 | [../架构深潜.md](../架构深潜.md) |
| 已实现的执行控制、不变量与行为评测边界 | [../运行控制与行为评测.md](../运行控制与行为评测.md) |
| NL2SQL composed 评测方法、pilot 与负向结果 | [../评测与证据.md](../评测与证据.md) |
| 按阶段区分的工程回归与最新完整门禁 | [../TEST_REPORT.md](../TEST_REPORT.md) |

阅读口径：按**日期 + 验证范围**区分证据，不以文中「当前」二字判定新旧。上述文档若仍保留「行为评测尚未实现」或早期测试数量，应对照运行控制说明及测试报告顶部的最新章节；不要用旧段落否定已实现的升级，也不要把有限场景覆盖扩写成完整生产能力。本档案不代替这些文档维护当前实现说明。

### 2026-09-08 对照基准（不是本次重新执行测试）

| 证据层 | 已知结果与不能外推的边界 |
| --- | --- |
| 完整工程门禁 | Python **446**、frontend **103** 通过；见 [最新回归记录](../TEST_REPORT.md#2026-09-08-瘦身后回归最新)。不是下级历史 XML 的测试总数。 |
| Agent behavior | 真实 `AgentLoop` + 脚本 I/O：**12/12**，仅关闭取消/截止/配额准入的诊断消融 **5/12**；非 SQL 准确率，也非真实模型/数据库全链路覆盖。 |
| 历史 NL2SQL | `_pilot4` **30 条 composed**：`system` **60.0%**、`naive_llm` **76.7%**、`no_heuristics` **60.0%**。保留原结果，不用行为评测替换它。 |
| 单条真实只读路径 | 企业查询返回 **6 条、9.248 秒**；仅证明该次只读路径通过，不证明全量 E2E、写操作或生产性能。 |

合作式 `cancel` / `deadline` / tool quota、覆盖到 `save` 的会话 lease、有界 SSE、MCP 清理和前端运行审计已实现，详见运行控制说明；**不是硬中断、取消回滚、分布式锁或 exactly-once**。

旧 `core` 顶层五模块现在是 `sys.modules` aliases，不能再当成五份独立实现。当前 canonical 入口为 [经验](../../core/learning/experience.py)、[学习技能](../../core/learning/learned_skills.py)、[计划缓存](../../core/storage/plan_cache.py)、[会话存储](../../core/storage/session_store.py)、[工具执行器](../../core/tools/tool_executor.py)；历史引用的行号不随迁移自动成立。

## 档案层级与阅读顺序

1. [DISCUSSION.md](DISCUSSION.md)：当时的问题卡、约束与主对话裁决记录。先读背景，再按话题追溯；其中 §5 记录当时的裁决，§6 的待办可能停留在更早阶段。
2. [answers/README.md](answers/README.md)：T1–T10 调研答案索引。属于外部框架分析和迁移建议；`ANSWERED` / `ACCEPTED` 是历史协作状态，不是当前功能验收状态。
3. [verification/README.md](verification/README.md)：引用存在性、行号范围和行内容快照。先看机器核验边界，再读原报告，最后回到讨论中的人工裁决。
4. [READY_FOR_ADJUDICATION.md](READY_FOR_ADJUDICATION.md)：2026-08-17 18:52 的队列快照，不是今天仍待处理的任务。
5. [APPLY_HANDOFF.md](APPLY_HANDOFF.md)：同日 19:25 的历史交接。对应已归档任务 `2026-08-18-ontology-deep-bootstrap` 可用于追溯（归档的 OpenSpec 提案不随仓库发布）；归档和勾选本身不证明本工作区当前运行该 TS 方案，也不构成再次执行旧 apply 指令的授权。

与上述引用核验不同，[../verification/README.md](../verification/README.md) 索引的是历史测试产物；两类 verification 不应混为一个验收基线。

## 历史路径、断链与保留原则

- 原文的 dsh checkout、旧「bentiagent-副本」绝对路径，以及 dsh 的 packages/apps 等路径，均为**外部仓库历史路径**；本次未访问或重新验证其版本、文件或行号，不把它们替换为当前仓库的同名文件。
- 交接中旧活动 change 路径已不能作为当前入口；本工作区可见的是上面链接的 2026-08-18 归档。原交接路径与命令保留作历史证据。
- T6 核验报告的摘录含 dsh 内部相对链接，在本仓库中不可直接跳转；按 [核验索引中的历史路径说明](verification/README.md) 阅读，保留原始摘录，不伪造替代目标。
- 当前目录有 10 份答案、9 份核验报告；**未发现 T8 对应的独立核验报告**，不补造「通过」记录。T2 原报告中的可疑引用继续保留。
- 不重写历史数字、外部引用、裁决、失败或互相矛盾的阶段状态；有冲突时保留时间线并查对应来源，不能静默「统一成最新结论」。