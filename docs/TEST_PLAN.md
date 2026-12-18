# 本体知识图谱智能查询 Agent 测试方案

## 1. 文档信息

| 项目 | 内容 |
|------|------|
| 适用范围 | Python Agent 核心、FastAPI API、本体后端、React 前端及外部依赖链路 |
| 基线日期 | 2026-09-08 已执行的真实场景升级；文档整理日期 2026-09-09 |
| 当前离线基线 | Python 958 passed、前端 119 passed；96 个 Python 文件语法编译、API 导入 16 路由、TypeScript 检查和生产构建通过 |
| 场景专项 | [JUnit](verification/scenario-hardening-20260908.xml) 188 passed，0 failures/errors/skipped；是全量子集，不累加 |
| 构建遗留项 | 主 JS 834.05 kB；大包告警仍存在，不是无告警构建 |
| 行为评测 | 真实 AgentLoop + 脚本 SDK/tool I/O，独立 transcript grader：启用控制 12/12，诊断准入消融 5/12；[Markdown](../benchmark/reports/scenario_hardening/report.md) / [JSON](../benchmark/reports/scenario_hardening/report.json) |
| 目标 | 建立可重复、可隔离、可度量、可作为合并门禁的分层测试体系 |

本文依据实际测试文件、评测报告与既有执行记录更新；2026-09-09 仅整理文档，没有运行终端、测试、安装或访问真实服务。原 45 Python + 8 前端、后续 72/11、定向 71/11、运行时升级 441/97、瘦身 446/103、长会话 784/103 均为历史阶段，不与最新数量相加；长会话专项 338 也只属于当时全量的子集。

导航：[项目入口](../readme.md) · [运行控制与行为评测](运行控制与行为评测.md) · [测试实施报告](TEST_REPORT.md) · [项目瘦身记录](项目瘦身记录.md) · [测试设计与面试答辩](测试设计与面试答辩.md) · [评测与证据](评测与证据.md)。历史 XML 与评测产物不因本文更新而改写。

## 2. 质量目标

测试体系需要优先控制以下产品风险：

1. Agent 选择错误工具、重复执行工具或错误处理工具结果。
2. 高危写操作绕过确认、确认过期后仍执行，或写成功后缓存未失效。
3. `path_id`、`result_id` 句柄过期、展开或结果截断错误。
4. LLM、Redis、MCP、数据库异常导致请求卡死、状态污染或错误码失真。
5. SSE 事件缺失、乱序、重复结束，或并发请求破坏同一会话。
6. 前端流式消息、确认、取消、重试和历史恢复状态不一致。
7. 自然语言输出变化导致测试误报，或只验证 HTTP 200 造成假通过。

### 2.1 目标准出指标（不是已测统计）

| 指标 | 第一阶段门槛 | 稳定阶段门槛 |
|------|--------------|--------------|
| P0 场景通过率 | 100% | 100% |
| P1 场景通过率 | >= 95% | 100% |
| 不稳定用例比例 | < 2% | < 0.5% |

项目不启用覆盖率统计或覆盖率门禁。合并判断以关键场景、断言质量、失败可诊断性和回归稳定性为准。

## 3. 测试分层

| 层级 | 当前状态与外部依赖边界 | 建议频率 |
|------|--------------------------|----------|
| 单元测试 | 已有；fake/mock 验证状态机、存储、控制器、工具、grader | 每次提交 |
| 前端测试 | 已有 Store、Hook、执行面板、formatter、保存告警组件；jsdom、mock storage/fetch/ReadableStream，不依赖 MSW | 每次提交 |
| API 集成测试 | 已有真实路由/生成器，按场景用 FakeAgent/FakeStore；确认恢复穿过真实 Agent/Store，保存回执穿过真实 Store，外部 Redis 用 FakeRedis | 每次提交 |
| Agent 行为回归 | 已有真实 AgentLoop + 脚本 SDK/tool I/O + 独立 grader，12 个有限场景 | 每次提交 |
| 浏览器真实链路 | 已验证单条只读模型+数据库查询；自动化完整用户旅程仍计划中 | 发布前扩展 |
| 韧性测试 | 已有离线停止、异常、背压、MCP cleanup；真实服务故障注入与恢复矩阵待完成 | 每日/发布前扩展 |
| 性能测试 | Locust 为开发依赖；无已核实的压测脚本/容量结果，仍是计划 | 发布前 |
| 模型效果评测 | 已有历史 NL2SQL 30 条 composed 报告；150 条正式对照、独立 trial、线上漂移跟踪未完成 | 模型变更时独立执行 |

建议比例为单元/组件测试 60%，API/场景测试 30%，端到端/韧性/性能测试 10%。

### 3.1 各类测试是什么意思

| 类型 | 白话说明 | 典型问题 | 失败意味着什么 |
|------|----------|----------|----------------|
| 单元测试 | 把一个函数或状态机单独拿出来检查 | 句柄到期后是否删除、错误 token 是否拒绝 | 某段核心规则自身有错误 |
| 组件测试 | 在不启动完整系统时操作前端状态或组件 | 点击重试是否删错消息、流式文本是否拼接正确 | 浏览器内状态转换或交互有错误 |
| API 集成测试 | 从 HTTP 入口调用若干真实模块，但替换外部服务 | API Key、SSE 顺序、会话恢复是否正确 | 路由、协议或模块协作有错误 |
| Agent 场景回归 | 用脚本 SDK/tool I/O 或录制回放驱动真实循环 | 停止后是否继续派发、写操作是否先确认 | 指定脚本下 Agent 编排或控制规则回退，不直接判定真实模型能力 |
| 端到端测试 | 像用户一样从浏览器完成一条业务流程 | 提问、确认、刷新恢复是否真正可用 | 前后端拼起来后不可用 |
| 韧性测试 | 主动让 Redis、MCP、数据库或 LLM 出故障 | 超时后是否结束、恢复后是否仍受污染 | 系统降级和恢复能力不足 |
| 性能测试 | 多用户或大数据量下测延迟和吞吐 | 20 个会话并发时是否互相阻塞 | 容量、锁或资源管理存在瓶颈 |
| 在线模型评估 | 定期用真实模型检查语义效果 | 模型升级后工具选择是否变差 | 模型或提示词发生效果漂移 |

前三类主要回答“代码是否按设计工作”；当前 Agent 脚本场景回答“真实循环是否遵守控制契约”，真实业务是否走通还需环境 outcome 与端到端验证；韧性与性能回答“故障和压力下是否仍可信”。同一规则不需要在每一层重复穷举：底层测完整边界，上层只保留关键成功和失败路径。

### 3.2 当前风险矩阵与原方案 ID 对照

“已有”表示存在直接自动化断言，且主会话当前全量回归通过；不代表该模块全部边界均覆盖。“部分”明确保留原目标中尚无证据的分支。第 4 节是验收要求清单，不能将其中每行自动视为已测。

| 原方案/风险 | 状态与实际入口 | 已有断言与剩余边界 |
|---|---|---|
| AG-U-001～006：句柄与预览 | 已有：[句柄测试](../tests/unit/agent/test_result_handles.py) | TTL、路径展开不改原参数、全量缓存/预览、inspect_paths 分支；非大数据压测 |
| AG-U-007～010：写分类与确认 | 已有：[策略](../tests/unit/runtime/test_runtime_policies.py)、[确认](../tests/unit/agent/test_confirmation.py) | 错误/过期 token 零调用、合法确认一次调用、成功失效缓存、失败不冒充成功；非数据库 exactly-once |
| AG-U-011～012：去重与失败 | 已有：[工具调用](../tests/unit/agent/test_tool_calls.py)、[LLM I/O](../tests/unit/agent/test_llm_io.py)、[真实执行器契约](../tests/unit/agent/test_tool_result_contract.py) | 列表默认保序、减法正反向不碰撞；包装层失败不缓存为空，合法零行可去重；非通用返回格式解释器或跨进程幂等 |
| AG-U-013～015：降级与 Token | 已有：[运行策略](../tests/unit/runtime/test_runtime_policies.py)、[执行生命周期](../tests/unit/agent/test_execution_lifecycle.py) | 降级规则、软硬预算；取消时不降级、越过 deadline 仍记录已返回用量；非真实成本测量 |
| AG-U-016～018：会话与缓存 | 已有：[会话存储](../tests/unit/storage/test_session_store.py)、[语义缓存](../tests/unit/storage/test_semantic_cache.py)、[计划缓存](../tests/unit/storage/test_plan_cache.py) | fake Redis 往返/异常、TTL、读写隔离、计划门控；真实 Redis 重启恢复待测 |
| AG-U-019：录制回放 | 已有：[录制器](../tests/unit/observability/test_llm_recorder.py) | replay 命中、默认 miss 拒绝、显式 live fallback、流式恢复；非完整业务录制集 |
| AG-U-020、022：经验/Skill 与输入 | 计划/部分 | 不能用兼容导入或工具错误测试替代退休规则、完整参数类型/大小矩阵 |
| AG-U-021：确认防重放 | 部分：[行为测试](../tests/unit/benchmark/test_behavior.py) | 确认写中取消后复用旧 token 不重复派发；并发确认、崩溃窗口与 DB 幂等仍待测 |
| API-I-001～004、008、012、016 | 已有/部分：[基础 API](../tests/integration/test_api_basics.py)、[请求生命周期](../tests/integration/test_request_lifecycle.py) | 鉴权、健康摘要、消息过滤、SSE、同会话排队、不同会话并行、取消/异常后释放；未穷举所有 AgentError 与下游健康分支 |
| API-I-005～007：确认与恢复 | 部分：[确认恢复](../tests/unit/agent/test_confirmation_restore.py)、[保存回执](../tests/integration/test_persistence_receipts.py)、[会话竞态](../tests/integration/test_session_lifecycle_races.py) | API/真实 Agent/Store 验证 null tombstone 跨保存恢复，三态保存回执不重跑业务；外部 Redis 为替身，隔离 DB 最终状态、真实恢复故障仍待补 |
| API-I-009：会话删除/列表 | 已有/部分：[会话竞态](../tests/integration/test_session_lifecycle_races.py) | busy delete 409、删除重建锁身份不变、初始化/排队/执行/save 的 lease、列表快照；非真实 Redis 故障矩阵 |
| API-I-010～011、013～015 | 计划/部分 | 已有 timeout/tool quota 输入边界；配置读写原子性、CORS、消息长度/非法 ID、本体路由全矩阵不能标完成 |
| FE-U-001～007 | 已有：[Store](../frontend/src/store.test.ts) | 消息、图、恢复、持久化筛选、request ID/revision、迟到 finalizer 隔离 |
| FE-C-001～003、007、009 | 已有/部分：[Hook](../frontend/src/hooks/useStreamingChat.test.ts)、[执行面板](../frontend/src/components/ExecutionPanel.test.tsx) | 分片、非法 JSON、迟到事件、停止先 cancel 再 abort、部分答案、不确定终态、禁止不安全重试；非所有字段/UI 操作穷举 |
| FE-C-004～006、008 | 部分/计划 | 已有普通 HTTP 失败重试；不能推导确认写可安全重试。完整历史列表/设置表单/Markdown 安全组件矩阵待补 |
| ACT-I-001～006、CFG-I-001～003 | 计划 | Action 事务/undo/影响行数、配置并发/原子性没有对应完整验收证据，不用确认测试代替数据库事务测试 |
| 本体与 NL2SQL grader | 已有：[本体结构](../tests/unit/ontology/test_supply_chain_ontology.py)、[启发式开关](../tests/unit/ontology/test_heuristics_switch.py)、[评测器](../tests/unit/benchmark/test_eval_harness.py) | 结构/连接/角色、SELECT-only、结果集判分与 replay；不代表模型准确率提高 |
| 兼容入口与 formatter | 新增已有：[兼容导入](../tests/unit/test_compatibility_imports.py)、[耗时格式](../frontend/src/format.test.ts) | 5 项模块 identity/monkeypatch 状态共享；6 项 undefined、0、72、999、1000、10234 边界 |

兼容测试清理前 5 项均失败：2 项旧入口引用不存在的 `core.cache`，3 项模块 identity 不一致；清理后通过。保留该负向发现，不包装成单纯无行为影响的文件减少。6 项 formatter 用例验证显示规则，不是性能优化证据。

### 3.3 新增运行时控制矩阵（已离线验证）

| 风险 | 实际入口 | 核心断言及限制 |
|---|---|---|
| 取消/deadline/quota 竞态 | [控制器](../tests/unit/runtime/test_execution_control.py) | 单调时钟、首个停止原因锁存、原子准入与真实计数；同步在途 I/O 不会被强杀 |
| 停止时结果丢失 | [Agent 生命周期](../tests/unit/agent/test_execution_lifecycle.py)、[停止透传](../tests/unit/runtime/test_tool_stop_propagation.py) | 已返回工具结果先回注再检查停止，确认写结果保留、未派发消息闭合；不声称回滚已写数据 |
| 会话并发/删除 | [请求生命周期](../tests/integration/test_request_lifecycle.py)、[会话竞态](../tests/integration/test_session_lifecycle_races.py) | Event 控制并发，取消/断连不提前释放在途 worker；same-session 锁持有到 save 结束，lease 覆盖初始化到保存，忙删除 409 |
| 慢消费者 | [事件缓冲](../tests/unit/runtime/test_event_buffer.py) | 数量/字节有界、合并唤醒、万事件突发；溢出/序列化失败 fail-closed，只发错误并断流，无 done；worker 保留结果并持锁保存 |
| MCP 超时清理 | [MCP 生命周期](../tests/unit/runtime/test_mcp_lifecycle.py) | 超时覆盖连接/初始化/派发；调用方等待 cleanup 完成再返回，在途登记不提前释放；fake transport，不是真实 MCP 服务验证 |
| grader 恒绿 | [行为测试](../tests/unit/benchmark/test_behavior.py) | 独立 JSON transcript 判定，损坏/空证据、未确认写、超额、停止后派发、结果丢失必须失败 |

### 3.4 四类证据不能互相代替

1. **当前离线门禁**：958 Python / 119 frontend，专项 188 为子集；96 文件语法/API 导入 16 路由、tsc/build、行为 12/12；不统计覆盖率，不是相同数量的独立业务功能，路由注册也非真实接口 E2E。
2. **历史单条真实只读查询**：瘦身阶段经真实浏览器同源 API 提交「查询企业列表」，`req_97afbafc9c21`：HTTP 200、done、success、0 error、6 家企业、9248 ms、2 次工具调用。只证明当时该真实模型+数据库路径可用；最新场景升级未做真实联调，不代表所有 UI 旅程、写操作、Redis/MCP 各通道均通过。
3. **历史 NL2SQL**：[30 条 composed 报告](../benchmark/reports/_pilot4/report.md) 的 system 60.0%（18/30）、naive 76.7%（23/30）、no_heuristics 60.0%（18/30）保持原值；未证明本体效果领先，不是 AgentLoop 分数。150 题有 135 非拒答 Gold + 15 reject，正式全量与独立多 trial 仍未完成。
4. **未完成生产验证**：全量浏览器 E2E、隔离库写入最终状态、跨实例协调、真实故障恢复、压测及全量独立模型 trial 仍是计划。

### 3.5 技术证据链与验收边界

| 不变量 → 反例 | 实现 → 当前断言 | 取舍 / 后续验收 |
|---|---|---|
| 消费确认后跨恢复不得复活 → API merge 会补回省略的旧字段 | `runtime_meta()` 显式导出 `pending_action=None`，序列化为 null tombstone；[跨层测试](../tests/unit/agent/test_confirmation_restore.py)经真实 API/Agent/Store，确认/拒绝/过期后 FakeRedis meta 为 null，清进程状态再提交旧 token，累计调用 1/0/0、唯一 done、lease 清理；既有修前记录 3 fail | 仅模型/工具/Redis I/O 替换；非 DB 提交与保存原子性，崩溃窗口仍需业务幂等 |
| 保存结果独立业务 → 先写 Redis 后回执超时不能让业务重跑 | `saved/memory_only/unconfirmed` + 独立 `session_persistence`；[真实 API/Store、替身业务 Agent 测试](../tests/integration/test_persistence_receipts.py)验证答案、success/cancelled 不变、业务一次、`retryable=false`、回执在唯一 done 前；[组件](../frontend/src/components/PersistenceNotice.test.tsx)告警不提供重试 | saved=Redis 接受，非 durable；memory_only=未派发保存，unconfirmed 可能已写。load 异常与 missing 仍混同，保存回执不解决读取语义 |
| 去重不改义 → 同元素的正反减法不能碰撞 | 字典键归一、列表默认保序，仅顶层 `semantic_retrieval.entities` 白名单集合化；[真实执行器](../tests/unit/agent/test_tool_result_contract.py)与[指纹](../tests/unit/agent/test_llm_io.py)验证 7/−7/−7、仅 2 次执行 | 不做未知字段全局排序；请求内去重不是跨会话业务幂等 |
| Plan 不换角色/SQL 边界 → buyer/supplier 问句顺序与 SQL 相反 | `S0/S1` 按身份绑定、完整普通单引号 literal、原题逐字 roundtrip、路径深拷贝；[存储测试](../tests/unit/storage/test_plan_cache.py)验证序列化回绑、错误回绑拒收、legacy/corrupt miss、build/set/get 隔离 | 受限词法子集，非通用 AST/安全沙箱；结构化 `>=` [HTTP 前拒绝](../tests/unit/skills/test_generate_sql.py)，仍不支持，不得静默改为 `=` |
| 历史条件不能沿用旧 Plan → 华东改华南后同问句短路 | Plan 默认关闭；Agent 自动命中与自动沉淀仅无历史独立首轮；[scope 测试](../tests/unit/agent/test_plan_cache_scope.py)验证历史/摘要/实际 compaction 均阻断 hit/sink，首轮正例可回绑，partial/失败不当零行，35 行完整保留 | 牺牲命中率，未解决通用指代或保证全流程真实模型答对；storage 模板能力不代表自动多轮复用 |
| 动态事实必须重查 → 50 轮同问句库存逐轮改变 | 新请求清 R/旧读证据，P schema 可保留；[50 轮真实循环脚本](../tests/unit/agent/test_grounded_conversation.py)断言 50 次工具派发、配置下摘要 ≤300 字符、证据 ≤8、摘要消息 ≤1，最终仅最新请求证据可复用 | 属历史长会话专项 [338 项](verification/long-memory-20260908.xml)，不并入 188 项/12 场景；非真实模型记忆准确率、最终答案校验或全局字节上界 |

上述测试不是全部缺陷的修前复现；只有已有记录支持的 3 个确认恢复失败可称“修前 3 fail”。嵌套业务失败与合法零行另有[执行器契约](../tests/unit/agent/test_tool_result_contract.py)断言，不能只检查 HTTP 200。取消非回滚，已返回写结果先保留；保护不等于 DB 副作用可撤销。

## 4. 用例要求清单（状态以第 3 节为准）

### 4.1 Agent 核心单元测试

| ID | 优先级 | 模块 | 场景与关键断言 |
|----|--------|------|----------------|
| AG-U-001 | P0 | 结果句柄 | `_cache_put` 后可读取；TTL 到期后值和过期记录同时删除 |
| AG-U-002 | P0 | 结果句柄 | `path_id` 正确展开为 `valid_paths`，且原参数对象不被意外修改 |
| AG-U-003 | P0 | 结果句柄 | 不存在或过期的 `path_id` 返回 `HANDLE_MISS`，不得伪造路径 |
| AG-U-004 | P0 | 结果句柄 | SQL 结果超过预览行数时只回传预览，但缓存保存完整结果和正确 `total_count` |
| AG-U-005 | P1 | 路径摘要 | 重名节点生成稳定引用；字段去重；非法节点和属性被安全忽略 |
| AG-U-006 | P1 | inspect_paths | 全路径、按节点过滤、节点不存在、句柄不存在四个分支均正确 |
| AG-U-007 | P0 | 写策略 | 读操作、普通写和高危写分类正确，边界参数不误判 |
| AG-U-008 | P0 | 确认状态机 | 正确 token 只执行一次；错误/缺失 token 不执行并清除挂起状态 |
| AG-U-009 | P0 | 确认状态机 | 过期确认不执行工具，发出 `confirmation_expired` 事件 |
| AG-U-010 | P0 | 确认状态机 | 写成功后语义缓存和计划缓存失效；失败时不伪报成功 |
| AG-U-011 | P0 | 工具调用 | 同参数读工具可去重；列表默认保序，正反减法不同指纹；写工具不因指纹相同而跳过执行，但未知写保护可阻止后续派发 |
| AG-U-012 | P0 | 工具调用 | 相同参数连续失败两次后注入停止重试提示，错误历史计数正确 |
| AG-U-013 | P1 | 模型降级 | timeout/rate-limit/5xx 可降级；bad-request 不降级；无备用模型不降级 |
| AG-U-014 | P1 | 模型降级 | 认证错误仅在备用模型使用不同凭据或地址时允许降级 |
| AG-U-015 | P1 | Token 预算 | 软限、硬限、备用模型和完全拒绝的边界值正确 |
| AG-U-016 | P1 | 会话存储 | Redis 可用、不可用、序列化失败、TTL 刷新和恢复分支正确 |
| AG-U-017 | P1 | 语义缓存 | READ/WRITE 意图隔离、阈值边界、TTL 和写后失效正确 |
| AG-U-018 | P1 | 计划缓存 | 默认关闭；显式开启后检验命名槽/SQL literal/roundtrip，Agent 自动 hit/sink 仅无历史首轮，历史与摘要均阻断 |
| AG-U-019 | P1 | LLM 回放 | 命中、未命中报错、未命中回退 live、流式内容恢复正确 |
| AG-U-020 | P2 | 经验与 Skill | 过期经验退休、Skill 结构校验、工具不存在时拒绝路由 |

涉及时间的测试必须 mock `time.time` 或使用可注入时钟，禁止真实等待 TTL。涉及随机 token/ID 的测试应固定 UUID 或只断言格式与唯一性。

### 4.2 API 集成测试

| ID | 优先级 | 场景与关键断言 |
|----|--------|----------------|
| API-I-001 | P0 | 缺失或错误 `X-API-Key` 返回 401，响应不得泄露内部配置 |
| API-I-002 | P0 | `/api/chat` 首帧包含 session/request ID；正常可完成流以唯一 done 收尾，fail-closed 传输失败不得伪造 done |
| API-I-003 | P0 | Agent 抛出各类 `AgentError` 时映射到正确事件和 HTTP/业务错误码 |
| API-I-004 | P0 | 同一 session 并发请求被串行化并产生 queued 事件，不同 session 可并行 |
| API-I-005 | P0 | 高危写请求先返回 pending confirmation，确认 token 后才调用写工具 |
| API-I-006 | P0 | 错误 token、过期 token 和用户拒绝均不执行写工具 |
| API-I-007 | P1 | 恢复消息、摘要与挂起状态，已消费确认以 null 覆盖旧 meta；保存三态不改业务终态，恢复不可用不得与 missing 混同（后者尚未实现） |
| API-I-008 | P1 | 会话详情只返回 user/assistant 可见消息，过滤系统消息、反思和经验注入内容 |
| API-I-009 | P1 | 会话列表、详情、删除的存在/不存在/持久化分支均返回正确状态 |
| API-I-010 | P1 | LLM 配置读取和更新校验非法 URL、空模型及敏感字段脱敏 |
| API-I-011 | P1 | ontology 配置和 Redis 状态接口在依赖异常时返回稳定结构 |
| API-I-012 | P1 | health 接口不访问真实 LLM，且能区分服务健康与下游降级 |
| API-I-013 | P1 | 本体后端各路由校验必填字段、非法类型、下游 4xx/5xx 和超时 |
| API-I-014 | P2 | CORS 允许清单生效，未知来源不获得允许头 |

SSE 测试必须解析事件流，断言类型、顺序与 ID 一致性。正常完成及可正常传输的业务错误检查唯一 `done`；背压/序列化失败检查明确 error 后关闭且无 `done`。后者不是完整审计轨迹，另查 worker 的结果回注、保存和锁释放。不能只断言 HTTP 200。

### 4.3 前端单元与组件测试

| ID | 优先级 | 场景与关键断言 |
|----|--------|----------------|
| FE-U-001 | P0 | 用户和助手消息追加后 ID 唯一、角色和初始状态正确 |
| FE-U-002 | P0 | answer chunk 按顺序拼接，完成和错误状态正确切换 |
| FE-U-003 | P0 | 重试删除目标 assistant 及紧邻 user，不误删其他消息 |
| FE-U-004 | P1 | 技能步骤新增、更新和不存在技能时的行为正确 |
| FE-U-005 | P1 | 图节点/边按 ID 合并去重，新数据覆盖旧数据且自动打开图面板 |
| FE-U-006 | P0 | hydrate/reset 清理全部运行时状态，空图不自动打开 |
| FE-U-007 | P1 | 只持久化 messages/sessionId/graphData，刷新后正确恢复 |
| FE-C-001 | P0 | SSE 半包、多个事件同包、Unicode、空行和非法 JSON 不破坏后续事件 |
| FE-C-002 | P0 | queued、skill start/end、pending confirmation、answer、error、done 映射到正确 UI 状态 |
| FE-C-003 | P0 | 用户取消先发送后端取消请求再 abort，忽略迟到事件；202 不保证 accepted=true 或在途 I/O 已结束，无确认终态时显示不确定（accepted=false 展示区分尚待修复） |
| FE-C-004 | P0 | 可重试普通错误复用原输入且不重复消息；取消/截止/配额/写结果未知或断流不得自动复用确认 token 重试 |
| FE-C-005 | P1 | 历史会话加载、切换和删除期间没有旧请求覆盖新会话 |
| FE-C-006 | P1 | 设置表单对 URL、必填项和后端错误提供可见反馈 |

Vitest 使用 `jsdom`，并在每条用例前清理 Zustand 状态、localStorage、mock 和未完成计时器。任何 `storage unavailable` 警告都应视为测试环境配置失败，而不是忽略。

### 4.4 Agent 场景回归

**当前已实现**的行为回归运行真实 `AgentLoop.run`，由有限脚本替换 LLM SDK 与工具 I/O，不连接固定测试数据库，也不是仅构造 snapshot 自测。独立 grader 只读分离后的 transcript，检查实际 dispatch、写确认绑定、停止/配额、消息闭合、已返回结果保留、唯一摘要与状态。入口见 [行为运行器](../benchmark/run_behavior_eval.py)、[12 个场景](../benchmark/behavior_cases.py)、[行为实现与 grader](../benchmark/behavior.py)。

[最新报告](../benchmark/reports/scenario_hardening/report.md) 为 12/12；[诊断准入消融](../benchmark/behavior_ablation.py) 仅在离线 sandbox 禁用取消/deadline/quota 的停止锁存，保留确认、去重、真实派发记账，仍用相同期望判定，结果 5/12。7 个差异是预期控制违规，不是旧版本实测、SQL 准确率或本体消融；runtime/offline/协议失败不能算预期。确认写中取消场景的派发仍为 1→1，变化是状态，不强造调用数差额。CLI 退出码只由启用控制组决定，仍需审阅消融明细。

下列 SC-R 是**业务验收目标**：读去重、失败恢复、写确认/旧 token、停止等控制切片已有上述离线证据；固定库事实、完整业务 replay 与真实外部依赖矩阵仍未全量完成。12 个行为场景与这 14 个业务场景不一一对应，不能批量标为已测。

| ID | 优先级 | 用户场景与验收要求 | 当前状态 |
|----|--------|----------------------|----------|
| SC-R-001 | P0 | 企业及关联对象：只读链、SQL 参数化、实体和数量正确 | 部分：企业列表真实单查询已通；关联查询与 SQL 参数化全链验收待补 |
| SC-R-002 | P0 | 无匹配实体：不臆造 SQL，可理解地返回空结果 | 部分：工具空路径失败已有单测；真实模型空结果行为待补 |
| SC-R-003 | P0 | 修改/删除：确认前零写，确认后一次写，缓存失效 | 部分：确认/行为切片已有；隔离 DB 最终状态与事务验收待补 |
| SC-R-004 | P0 | 拒绝高危操作：零写、清空挂起状态、后续不自动重试 | 部分：错误/过期确认零调用已有；真实用户拒绝旅程及 DB 状态待补 |
| SC-R-005 | P0 | 句柄过期：明确失效并重新检索，不凭历史构造路径 | 部分：TTL/HANDLE_MISS 已测；完整循环重新检索旅程待补 |
| SC-R-006 | P1 | 大结果聚合：LLM 只见预览，handle_data 使用完整结果 | 部分：全量缓存/预览契约已测；后处理完整业务与大数据验证待补 |
| SC-R-007 | P1 | 只读工具首次失败后成功：有限重试、正确结果与失败记录 | 部分：脚本失败恢复已测；真实超时/重试/Trace 链路待补，写结果未知不得重试 |
| SC-R-008 | P1 | 主模型不可用：合法降级并记录原因 | 部分：降级规则、同时取消不降级已测；真实供应商异常旅程待补 |
| SC-R-009 | P1 | Redis 中断：可解释降级，无未处理异常 | 部分：fake Store 异常已有；真实中断与重启恢复待补 |
| SC-R-010 | P1 | MCP 不可用：按配置返回错误或降级，不无限重试 | 部分：fake MCP 超时/清理/停止已测；真实双通道故障旅程待补，不预设自动 fallback |
| SC-R-011 | P1 | 相似读缓存：阈值与意图正确，实体替换正确 | 部分：缓存门控单测已有；真实模型/业务实体绑定待补 |
| SC-R-012 | P1 | 写问题类似历史读问题：禁止跨意图命中 | 部分：缓存层 READ/WRITE 隔离已测；真实完整业务旅程待补 |
| SC-R-013 | P2 | 长会话压缩：保留关键事实、确认状态与结果引用 | 部分：[50 轮脚本](../tests/unit/agent/test_grounded_conversation.py)已测压缩/重查/有界证据；12 场景行为脚本仍关闭 compaction，真实模型业务记忆和答案事实验收待补 |
| SC-R-014 | P2 | 用户纠正：记录反思但不向用户泄露内部内容 | 部分：会话详情过滤已有；反思生成到展示的完整链路待补 |

### 4.5 浏览器端到端测试

**计划**使用 Playwright 覆盖以下最小关键旅程；当前未声明 `@playwright/test`，未发现前端 E2E 测试目录，不提供指向虚构测试的命令。已完成的单条真实查询见 3.4，不等于以下七条均完成：

1. 新建会话，发送查询，看到流式答案、技能步骤和图数据。
2. 刷新页面后恢复当前会话，再切换历史会话。
3. 模拟可安全重试的只读工具失败，错误可见，重试后成功且消息不重复；写结果未知不提供自动重试。
4. 发起高危写操作，确认弹层展示执行计划；取消时零写入。
5. 发起高危写操作并确认，只执行一次并展示结果。
6. 流式响应中主动停止，页面退出 loading 且可继续提问。
7. 后端不可用、超时、401 时显示可操作的错误状态。

端到端测试只保留跨层关键路径。能够在 Store、组件或 API 层稳定验证的分支，不重复堆叠到浏览器测试。

### 4.6 韧性与性能测试

已有离线异常测试见 3.3。以下是真实服务韧性测试计划，可利用 [故障注入实现](../ontology_backend/fault_injection.py) 注入 `/execute-sql`、`/semantic-retrieval` 等接口的 500、503 和 timeout；实现存在不等于本次已经执行：

- 验证合作式 deadline 与底层 I/O 超时、清理收尾的关系；记录超限返回窗口，不能把合作式 deadline 说成硬实时上限。
- 重试必须有次数上限，写操作不得自动重试。
- 失败事件包含稳定 `error_code`、request ID 和可诊断信息。
- 故障清除后下一请求可恢复，不继承上次失败状态。

性能基线**待在独立环境建立**。Locust 已声明为开发依赖，但没有已核实的负载脚本或运行结果。计划记录 P50/P95/P99、错误率、吞吐、首个 SSE 事件延迟、完整响应延迟和进程资源；下表均是候选目标，不是测量值：

| 场景 | 初始目标 |
|------|----------|
| health/配置读取 | P95 < 300 ms，错误率 < 0.1% |
| replay 模式聊天首事件 | P95 < 500 ms |
| replay 模式聊天完整响应 | P95 < 2 s，错误率 < 1% |
| 同 session 5 并发 | 无状态错乱，排队顺序可解释 |
| 不同 session 20 并发 | 无全局锁串行化，错误率 < 1% |

真实 LLM 延迟不作为代码性能门禁，应单独记录供应商延迟和 Agent 自身开销。

### 4.7 高价值补充要求（部分已有，状态见 3.2）

保留以下验收要求以追踪数据破坏、安全和并发风险。确认防重放切片、请求隔离与普通异常收尾已有测试；Action/undo、配置原子性、完整安全输入矩阵仍需补齐，不能将整表称为已完成或全未开始。

| ID | 优先级 | 模块 | 场景与关键断言 |
|----|--------|------|----------------|
| AG-U-021 | P0 | 确认防重放 | 同一确认 token 连续提交两次时，写工具最多执行一次，第二次不得重复写入 |
| AG-U-022 | P1 | 工具参数 | 非法 JSON、空参数、非对象参数和超大参数返回稳定错误，不进入工具执行器 |
| ACT-I-001 | P0 | Action 事务 | 任一 rule 或提交条件失败时执行 rollback，前序写入和 undo log 均不残留 |
| ACT-I-002 | P0 | 写能力门卫 | 直接调用 `executeAction` 也必须遵守 add/delete/updatable_fields，不能绕过 queryAction |
| ACT-I-003 | P0 | 影响行数 | update/delete 超过允许行数时拒绝并回滚，返回 `too_many_rows` |
| ACT-I-004 | P0 | Undo 正向 | insert/delete/update 三类操作均可按快照正确反向恢复，恢复行数准确 |
| ACT-I-005 | P0 | Undo 一次性 | 同一 undo log 二次回滚返回 409；两个并发回滚请求只能一个成功 |
| ACT-I-006 | P1 | Undo 异常 | log 不存在、未知操作类型、损坏快照和数据库失败均回滚且不标记 `undone_at` |
| API-I-015 | P0 | 输入边界 | 空白消息、超长消息、非法 session ID 和错误字段类型在启动 Agent 前被拒绝 |
| API-I-016 | P1 | SSE 异常结束 | 普通 worker 异常可正常传输时 error 后唯一 done；传输 fail-closed 无 done，worker 结束/save 后才释放锁，后继请求可继续 |
| CFG-I-001 | P1 | 配置更新 | 包含冒号、`#`、引号、Unicode 的值正确写成 YAML，并保留未修改字段和注释 |
| CFG-I-002 | P0 | 配置原子性 | 写入或 `os.replace` 失败时原配置不损坏、临时文件被清理、配置缓存不提前失效 |
| CFG-I-003 | P1 | 配置并发 | 两个并发更新不发生静默丢失；若当前实现不支持，应明确串行化或版本冲突响应 |
| FE-C-007 | P0 | 请求隔离 | 切换/新建会话后，旧请求迟到的 answer、graph 和 pending confirmation 不得污染新会话 |
| FE-C-008 | P1 | Markdown 安全 | 原始 HTML、`javascript:` 链接和恶意图片 URL 不执行脚本或生成危险链接 |
| FE-C-009 | P1 | SSE 字段健壮性 | 缺失 type/text/session_id、类型错误和未知事件被忽略并可继续处理后续合法事件 |

其中 ACT-I-001 至 ACT-I-005、AG-U-021、CFG-I-002 和 FE-C-007 应进入第一阶段 P0 门禁。它们分别保护数据库原子性、撤销唯一性、确认 token 防重放、配置文件完整性和跨会话数据隔离。

### 4.8 暂不建议继续增加的测试

- 不为每一种自然语言问法单独写单元测试；同义表达应进入模型评估数据集。
- 不在浏览器端重复穷举所有句柄和缓存分支；这些应由快速单元测试覆盖。
- 不测试 Python、React、FastAPI 或 Zustand 框架本身已经保证的行为。
- 不以快照测试整段 LLM 答案、整份 HTML 或大段 JSON，避免无业务意义的脆弱失败。
- 当前已有数百个参数化测试实例，仍不以数量替代断言质量；优先补真实写入状态、跨实例与生产故障证据，而不是重复已有 SSE 隔离用例。

## 5. LLM 非确定性测试策略

1. **纯逻辑层不调用 LLM**：用 fake response 精确验证分支和协议。
2. **离线门禁使用 fake/脚本，录制器另测**：当前行为轨使用脚本 SDK/tool I/O，replay 组件已有测试；未来完整录制集应版本化，禁止 replay miss 自动访问真实服务。自动 CI 接入状态尚未核实。
3. **断言结构而非措辞**：验证工具名、参数 schema、实体、数值、权限状态和引用事实。
4. **允许文本变化**：只检查必要关键词、JSON schema 或事实集合，不做完整字符串快照。
5. **真实模型评估独立运行**：先固定真实 AgentLoop + 真实模型 + 真实隔离 DB 业务场景，冻结数据/Gold、模型/提示词、本体/启发式、缓存配置及代码版本；每个 trial 重置同一初态、独立采样至少 3 次，分别统计工具执行、结果集、DB 最终状态、答案事实、policy 与真实成本/延迟，保留失败/超时/无法判定项及最早错误层。尚无该组多 trial 结果。
6. **提示词或模型变更需重放审查**：先跑旧录制回归，再运行小规模 live 对比，人工审批后更新录制。

**对照设计必须分轨**：真实 AgentLoop 业务任务不同于 composed 三管线；system 对 naive 是本体整体方案对照，不能归因于纯本体单变量；system 对 no_heuristics 是仍保留本体的启发式消融；12/12 vs 5/12 则仅为准入控制消融。150 题/135 非拒答 Gold 的正式三管线与多 trial 未完成；历史 18/30、23/30、18/30 负结果保持原值，不能据工程全绿声称本体领先。paired replay 只减少相同请求的采样噪声，不替代独立 trial；不得杜撰运行器尚无的参数或统计结果。

录制文件不得包含 API Key、个人数据、生产 SQL 结果或无法公开的业务数据。

## 6. 测试数据与隔离

### 6.1 数据原则（真实集成扩展的要求，不是全部已落地）

- 使用固定 seed 构造最小本体数据集，覆盖正常、空结果、重复关系、环和非法属性。
- 当前离线 API/行为测试使用 fake；未来真实集成使用专用数据库 schema 或事务回滚，禁止连接生产库。
- 每条写测试记录变更前后快照，并在 teardown 验证清理完成。
- Redis key 使用测试 run ID 前缀，测试结束后只删除自身命名空间。
- 测试数据中不使用真实个人信息、凭据和生产标识。

### 6.2 Fake 与 Mock 边界

| 依赖 | 当前离线方式 | 真实链路扩展计划 |
|------|--------------|------------------|
| 时间/UUID | mock/FakeClock；Event 协调竞态 | 固定数据 seed，并测实际超时/清理窗口 |
| LLM | fake client、有限 SDK 脚本；replay 组件测试 | 固定业务录制集与独立真实模型 trial |
| Redis | fake Store/内存替身 | 测试 Redis 往返、重启、故障恢复 |
| MCP/HTTP 工具 | mock executor、fake transport/SDK | 真实握手、协议异常与恢复 |
| MySQL | fake 工具返回/静态本体数据，不做真实写 | 独立 schema 的最终状态、事务与幂等断言 |
| 浏览器网络 | mock fetch + ReadableStream | 测试 API + 浏览器旅程；MSW 仅为未来可选方案 |

不要 mock 被测模块内部私有实现链。优先在 LLM、工具执行器、Redis 客户端、数据库连接和 HTTP 边界替换依赖。

## 7. 已核实的物理测试入口

2026-09-09 只读文件检索得到 Python 共 33 个测试文件：Agent 11、runtime 8、storage 3、benchmark 2、ontology 2、observability 1、skills 2、兼容导入 1、integration 4；前端共 5 个测试文件。文件数不是参数化用例数，也不是本次重新执行的证据。

第 3 节已链接主要入口；其余实际文件是 [计价测试](../tests/unit/runtime/test_trace_pricing.py) 与 [查询技能测试](../tests/unit/skills/test_query_data.py)。统一收集配置见 [pytest.ini](../pytest.ini)，执行脚本见 [verify_runtime.ps1](../scripts/verify_runtime.ps1)。

现有目录没有方案旧示例中的共享 conftest、独立 budget/model_fallback/API chat/config 测试文件，也没有 scenarios、fixtures、performance 或前端 e2e 目录。旧示例树已移除；不能把拟议文件写成实际证据。已有 fixture 主要在各测试模块内定义，预算/降级测试集中在运行策略测试中。

## 8. 工具与执行命令

依赖声明已核对：

- [requirements-dev.txt](../requirements-dev.txt) 引入运行依赖并声明 `pytest`、`pytest-asyncio`、`pytest-mock`、`locust`。测试/压测安装必须用此入口。
- [requirements.txt](../requirements.txt) 显式声明运行时 `httpx`；pytest/locust 已移出生产依赖。
- [frontend/package.json](../frontend/package.json) 声明 Vitest、jsdom、`@testing-library/react`；`test` 为 `vitest run`，`build` 先 typecheck 再 Vite。
- `@testing-library/user-event`、`msw`、`@playwright/test` **都不是当前声明依赖**。仅在未来增加相应交互/网络模拟/E2E 方案时另行选型安装。

以下是后续复现用命令，本次文档编辑没有执行。假设仓库根目录已有项目虚拟环境：

```powershell
# 首次准备开发环境（不是只安装生产依赖）
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm --prefix frontend ci

# 一键离线门禁
.\scripts\verify_runtime.ps1

# 或按需分项运行
.\.venv\Scripts\python.exe -B -m pytest -q
.\.venv\Scripts\python.exe -B -m benchmark.run_behavior_eval --ablation --output benchmark/reports/behavior_current
npm --prefix frontend test
npm --prefix frontend run build
```

脚本显式使用项目虚拟环境，临时设置离线变量并在退出时恢复；不安装、不启动服务、不灌库。语法检查只覆盖脚本指定的 API/main/core/benchmark/tests，2026-09-08 记录为 96 文件、API 导入 16 路由，不代表全仓 Python 或真实接口业务验收。脚本已有 `ReportDirectory` 参数，最新历史执行指向 `benchmark/reports/scenario_hardening`；上列默认入口仍指向 behavior_current。行为命令会覆盖指定输出目录，后续应另选新目录，不能覆盖本次引用的 JSON/Markdown、历史 XML 或 NL2SQL 产物。本文未重新验证依赖锁快照的可复现性。

## 9. 已有本地门禁与待接入 CI

[一键脚本](../scripts/verify_runtime.ps1) 已实现以下串行步骤，必要阶段失败即停止：

1. Python 全量离线回归。
2. Python 内存语法编译与 API 导入。
3. 真实 AgentLoop 脚本评测及诊断消融（退出码仅取启用组）。
4. 前端全量 Vitest。
5. TypeScript 检查与 Vite 生产构建。

这是已验证的**本地入口**，没有据此宣称远端 CI 已部署。后续 CI 可复用此入口，再分开接入浏览器旅程、真实依赖故障和模型/性能任务。现存 Vite 大包告警需单独跟踪，不能把构建通过写成“所有警告已消除”。

PR 必须满足：

- 所有 P0 测试通过且无跳过。
- 新增或修改业务分支必须有对应测试。
- 测试输出不得包含未处理异常、资源泄漏和 storage unavailable 等警告。
- flaky 测试不得简单重跑掩盖；必须登记原因、负责人和修复期限。

## 10. 用例质量规范

每条自动化用例应满足：

1. 名称描述前置条件、动作和预期结果。
2. Arrange/Act/Assert 清晰，一条用例只验证一个行为主题。
3. 同时断言正向结果和关键副作用，例如“写入成功”还要验证只执行一次、缓存失效和 Trace。
4. 失败信息能定位 session ID、request ID、工具和事件序列。
5. 不依赖执行顺序、真实时间、真实网络和其他用例残留状态。
6. 禁止无业务价值的 `assert response.status_code == 200` 单断言。
7. 禁止仅为增加用例数量调用代码而不验证结果。
8. 修复线上缺陷时先增加可复现失败的测试，再修复实现。

稳定阶段可对写策略、确认状态机、句柄展开和缓存门控执行 mutation testing；关键变异存活说明断言不足，即使用例很多也不能视为有保护。

## 11. 实施计划

### 已落地：离线风险回归与控制行为证据

pytest 统一收集、模块内 fake/fixture、Store/Hook/执行面板/formatter/保存告警、运行时控制与生命周期、确认跨层恢复、三态回执、工具与 Plan 契约、长会话脚本、独立行为 grader 及诊断消融、一键本地门禁均已落地。原 API 全矩阵、业务 SC-R 与完整组件覆盖并未自动随测试数增长而完成，具体状态按 3.2～3.5 追踪。

### 已验证但范围有限：真实只读链路

已完成 3.4 记录的单请求真实模型+数据库查询；不能继续写“真实链路全部未验证”，也不能把这一条升级为七个浏览器旅程或生产验收。

### 下一阶段：证据优先级，不是本轮代码升级清单

1. **先固定真实业务场景与版本**：真实 AgentLoop/模型/隔离 DB，在查询、条件纠正、确认/拒绝与写后核实场景建立结果集、答案与最终状态断言，冻结第 5 节所列数据/模型/提示版本；不能只复测健康接口或使用脚本答案。
2. **同场景多 trial、对照和归因**：独立重复、固定分母与初态，保留所有失败及无法判定项，先区分模型/语义错误、控制/保存错误与外部故障，再决定改进；同时保持真实业务、composed 本体方案对照、启发式消融和控制消融分报。150 题正式对照仍需单独完成。
3. **写安全与可恢复性证据**：补真实 DB 拒绝/过期零写、确认/重复提交、事务/undo/未知窗口；记录 load 异常与 missing 混同、cancel 202+accepted=false 展示、跨崩溃幂等、通用指代/答案验证、内联预览血缘等缺口，不能称已修。
4. **交付与扩容证据**：配置原子性/CORS/输入/授权/敏感信息安全矩阵、完整浏览器旅程、真实 Redis/MCP/DB 恢复、CI、负载与容量、多 worker 协调/取消路由/锁表增长仍待验收。进程内 Event、保存回执和本地构建都不能替代生产证据；本轮不改代码或启动这些升级。

**跨文档口径**：[188 项 XML](verification/scenario-hardening-20260908.xml)是已存在的全量子集；[真实场景追问与升级](真实场景追问与升级.md)的安全修复顺序约束扩大使用范围，本计划优先补可比业务证据。瘦身/运行控制阶段的 446/103 保留历史含义，[测试实施报告](TEST_REPORT.md)顶端 958/119 是最新执行记录。文档更新时间不等于测试执行时间。

## 12. 完成定义（目标，当前并非全部满足）

测试体系完成不是“用例数量达到某个值”，而是满足以下条件：

- 每个 P0 风险至少有一条能在缺陷出现时失败的自动化测试。
- 本地和 CI 使用相同入口，测试结果可重复。
- 外部服务不可用时，PR 测试仍可通过 fake/replay 完整执行。
- 场景通过率、flaky 比例和性能趋势均可持续观察。
- 任一失败都能通过 request ID、事件序列、Trace 或 fixture 快速复现。
