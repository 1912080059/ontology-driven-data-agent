# 测试实施报告

## 2026-09-08 真实场景驱动升级（最新）

- 全量门禁实际结果：**958 Python / 119 前端通过**，96 个 Python 文件语法编译、API 导入 16 路由、TypeScript 与 Vite 构建通过。主包 834.05 kB，仍有大包警告。
- 本轮定向场景集合：**188 passed**，为全量测试子集；[JUnit 原始记录](verification/scenario-hardening-20260908.xml)，不与全量数量累加。
- 三个审查子 agent 提出场景，三个实现子 agent 分别修复持久化、工具契约、计划缓存；主流程补确认恢复并集成验证。跨模块首轮 3 项失败是旧回执协议／独立首轮夹具期望，更新契约后全量通过。
- 确认恢复反例修复前 **3 failed**：确认、拒绝、过期均会被 API 旧元数据合并重新保存；修复后显式空字段覆盖，并验证再次恢复时旧 token 不直接重放工具。测试穿过真实 AgentLoop、API 与 SessionStore，只有模型、工具与 Redis I/O 使用替身。
- 新增/扩充回归覆盖：嵌套业务失败与合法零行、有序减法去重、未知运算符拒绝、采购双方槽位映射、SQL 字面量边界、历史上下文拒绝计划短路、保存未确认且不重跑业务、可见消息计数一致。
- 独立浏览器夹具使用当前真实 MessageBubble 组件：两种保存告警分别可见、两条业务答案保留、重试按钮 0 个。无真实后端业务请求，未修改原浏览器会话；不冒充 E2E。
- [本次行为报告](../benchmark/reports/scenario_hardening/report.md)：启用控制 **12/12**、诊断消融 **5/12**；这是已有运行控制回归，不是本轮 SQL 准确率提升证据。
- 复现入口：[scripts/verify_runtime.ps1](../scripts/verify_runtime.ps1)，报告目录参数为 `benchmark/reports/scenario_hardening`。全部实际与未完成项见[真实场景追问与升级](真实场景追问与升级.md)。
- 本轮未进行真实 LLM／数据库／Redis 联调或重启既有服务；计划缓存仍默认关闭，多轮自动复用保守禁用；通用指代、答案逐字段验证、跨崩溃业务幂等尚未解决。

## 2026-09-08 长会话记忆升级（历史基线）

- 后端全量：**784 passed**；前端：**103 passed**。完整离线门禁实际运行通过。
- 长会话、摘要、证据和答案缓存专项：**338 passed**，为全量测试的子集，不应累加；[JUnit 原始记录](verification/long-memory-20260908.xml)。
- 50 轮真实 AgentLoop + 脚本模型／工具连续查询测试：每轮库存改变并重新调用工具；检查摘要单一、证据数量有界、历史数据不复用。不是 50 轮真实 LLM 幻觉率评估。
- 91 个 Python 文件内存语法编译、API 导入与 16 个路由注册通过；TypeScript 与 Vite 构建通过。仍有主 JS 832.25 kB 的大包提示。
- 独立行为评测：启用控制 **12/12**，诊断消融 **5/12**；[本次原始报告](../benchmark/reports/long_memory_control/report.md)。确认场景使用与 UI 一致的「确认执行」，未改变 grader 或预期结果。
- 验证新增：读→写→读必须重查、写超时不自动重试、未知写锁随元数据恢复、成功返回后取消保留证据、恢复后结果 ID 不重用、带修正条件的确认不派发、内部记忆不显示成用户发言。
- 复现入口：[scripts/verify_runtime.ps1](../scripts/verify_runtime.ps1)，本次报告参数指向独立目录，未覆盖瘦身和运行控制历史报告。
- 范围限制：本轮未进行真实 LLM／数据库／Redis／MCP E2E 或浏览器实时业务联调。未证明 NL2SQL 准确率提高或零幻觉；未知写保护仅约束当前会话，Redis 保存不是可靠事务提交凭证。详细设计和限制见[长会话记忆与事实新鲜度](长会话记忆与事实新鲜度.md)。

## 2026-09-08 瘦身后回归（历史基线）

- Python：**446 passed**，其中新增 5 项新旧模块身份／状态共享测试，清理前全部失败（2 项旧导入异常、3 项模块身份不一致），清理后通过。
- 前端：**103 passed**，新增 6 项共享耗时格式化边界用例。
- 85 个 Python 文件内存语法编译与 API 导入通过；TypeScript 与 Vite 构建通过，主 JS 832.25 kB（gzip 262.74 kB），仍有大包提示，未把拆包当成代码净减。
- 真实 AgentLoop 脚本行为评测：启用控制 12/12、诊断消融 5/12，与清理前一致。
- 清理后真实浏览器同源 API 查询「查询企业列表」：HTTP 200、done、success、无错误事件，返回 6 家企业，耗时 9.248 秒（2 次工具调用）。仅验证该只读模型／数据库链路，不外推为全量 E2E。
- 完整门禁：[scripts/verify_runtime.ps1](../scripts/verify_runtime.ps1)。具体清理与保留边界见 [项目瘦身记录](项目瘦身记录.md)。下文运行时升级和历史阶段的测试数量保留原值，不作为当前数量。

## 2026-09-08 运行时升级验收

本次新增请求执行控制、取消与会话生命周期保护、有界 SSE、MCP 清理、前端运行审计及离线行为消融评测。以当前工作区为基线增量修改，未回滚此前未提交内容。

| 验证项 | 本次实际结果 |
|---|---|
| 升级前全量 Python | 148 passed |
| 升级后全量 Python | 441 passed |
| 前端 Vitest | 97 passed |
| TypeScript `tsc --noEmit` | 通过，已纳入 build 前置门禁 |
| Vite 生产构建 | 通过；仍有主包大于 500 kB 的体积提示 |
| Python 内存语法编译 + API 导入 | 通过；验证路由注册，不调用真实模型/数据库 |
| 真实 AgentLoop + 脚本 I/O 行为评测 | 12/12 场景通过 |
| 同轨迹禁用执行准入的诊断消融 | 5/12 通过；7 个场景出现预期违规 |
| 浏览器界面验证 | 离线 UI 夹具：配额耗尽显示、部分回答保留、无重试入口；390px 窄屏折叠审计区可展开，无横向溢出 |

一键门禁：[scripts/verify_runtime.ps1](../scripts/verify_runtime.ps1)。完整设计、不变量和证据边界见 [运行控制与行为评测](运行控制与行为评测.md)，原始结果见 [行为评测报告](../benchmark/reports/behavior_current/report.md)。

**范围限制**：没有验证真实 LLM/Redis/MCP/数据库 E2E，没有声称 NL2SQL 准确率提高，没有生产吞吐/延迟或 exactly-once 证据。浏览器夹具仅证明 UI 状态显示，不冒充后台真实执行；并发和副作用语义由离线测试及真实循环评测分别证明。

---

## 以下为历史报告

> **历史报告说明**：下文执行摘要与“本轮”指 2026-08-19，不代表当前全量测试状态。2026-09-08 的定向回归及面试证据见 [测试设计与面试答辩](测试设计与面试答辩.md)：Python 首测 67 passed / 3 failed，修复测试鉴权隔离并增加一项负例后 71 passed；前端 11 passed。本次未重跑全量 Python、生产构建或真实依赖 E2E。

## 1. 执行摘要

| 项目 | 结果 |
|------|------|
| 执行日期 | 2026-08-19 |
| 对应方案 | `docs/TEST_PLAN.md` |
| Python 测试 | 72 passed |
| 前端测试 | 11 passed |
| 前端生产构建 | 通过 |
| 覆盖率测试 | 已取消，不统计且不作为门禁 |

本轮已把后端从 `pytest` 收集 0 条测试提升为统一入口可收集 72 条测试，并修复了前端 Vitest 缺少浏览器存储环境导致的 `storage unavailable` 警告。所有新增测试均不访问真实 LLM、Redis、MCP 或数据库。

## 2. 已实施内容

### 2.1 Python 测试基础设施

- 新增 `pytest.ini`，统一从 `tests/` 收集并启用严格配置和严格 marker。
- 新增 `requirements-dev.txt`，声明 `pytest-asyncio`、`pytest-mock` 和 `httpx`。

### 2.2 Agent 核心测试

| 方案用例 | 状态 | 实际覆盖 |
|----------|------|----------|
| AG-U-001 | 完成 | 句柄 TTL 到期后同时删除值和过期记录 |
| AG-U-002 | 完成 | `path_id` 展开且不修改原参数 |
| AG-U-003 | 完成 | 句柄缺失返回可操作的 `HANDLE_MISS` 信息 |
| AG-U-004 | 完成 | SQL 预览、总数和全量缓存 |
| AG-U-005 | 完成 | 重名节点引用、字段去重和非法节点忽略 |
| AG-U-006 | 完成 | inspect_paths 全量、过滤和缺失分支 |
| AG-U-007 | 完成 | 读、低危写、高危写分类矩阵 |
| AG-U-008 | 完成 | 正确 token 一次执行；错误 token 零执行 |
| AG-U-009 | 完成 | 过期 token 零执行并发出过期事件 |
| AG-U-010 | 完成 | 成功写后缓存失效；失败写不失效 |
| AG-U-011 | 完成 | 读调用复用；写调用不进入去重缓存 |
| AG-U-012 | 完成 | 同工具同参数连续失败两次后注入停止重试提示 |
| AG-U-013 | 完成 | timeout/rate-limit/5xx 降级，bad-request 不降级 |
| AG-U-014 | 完成 | 认证错误只向不同凭据或地址降级 |
| AG-U-015 | 完成 | soft/hard/max 边界、一次告警和缓存 token 折扣 |
| AG-U-016 | 完成 | Redis 正常往返、部分数据默认值、TTL、无 Redis 和异常降级 |
| AG-U-017 | 完成 | READ/WRITE 隔离、阈值、签名、TTL、容量和清空 |
| AG-U-018 | 完成 | 模板、schema、意图、相似度、置信度、槽位安全和绑定 |
| AG-U-019 | 完成 | replay 命中、默认 miss 报错、显式 live 回退和流式恢复 |

### 2.3 API 集成测试

已完成 7 条离线集成测试：

1. health 公开访问与受保护接口 401 鉴权。
2. health 会话数、语义缓存汇总和命中率。
3. 会话消息过滤系统、工具、反思及历史经验内容。
4. 内存会话详情的标题、消息数、来源和持久化状态。
5. `/api/chat` SSE 严格事件顺序：`session -> skill_start -> skill_end -> answer -> done`，并验证唯一 `done`、ID 一致性和会话保存。
6. 在 FakeAgent 下验证同会话跨请求复用、确认 token 转交与事件序列；不证明真实写入或事务级只执行一次。
7. 同一 session 的并发请求进入排队，不会同时执行 Agent。

对应方案状态：API-I-001、API-I-002、API-I-008 已完成；API-I-003、API-I-004、API-I-012 部分完成。确认拒绝/过期、不同 session 并行、错误映射、Redis 恢复、会话删除、配置更新和 CORS 尚未覆盖。

### 2.4 前端测试

Store 测试由 2 条增加到 8 条，覆盖：

- 会话 hydrate/reset。
- 用户/助手消息 ID、角色和状态。
- 流式 chunk 拼接和答案完成。
- 错误重试参数和失败消息对删除。
- 技能步骤的定向更新。
- 图节点/边按 ID 合并、覆盖和去重。
- 空图恢复时保持关闭。
- localStorage 只持久化 session 数据，不持久化 loading、AbortController 和确认 token。

新增 `useStreamingChat` 3 条测试，覆盖 SSE 跨 chunk、多事件与非法 JSON、HTTP 错误重试和主动取消。测试暴露并修复了一个真实缺陷：跨 realm 的 `DOMException(AbortError)` 不一定满足 `instanceof Error`，原实现会把用户主动取消错误地标记为请求失败；现按错误对象的 `name` 判定。

App 和全部组件尚无测试，下一批仍应优先补关键用户交互，而不是按代码比例补用例。

## 3. 执行命令

```powershell
# 安装 Python 测试依赖
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# Python 全量测试
.venv\Scripts\python.exe -m pytest -q

# 前端测试
npm --prefix frontend test

# 前端生产构建
npm --prefix frontend run build
```

必须显式使用项目 `.venv` 的 Python，避免终端 PATH 中其他 Python 的依赖版本影响结果。

## 4. 当前缺口与下一批优先级

### P0

1. `useStreamingChat` 的迟到事件、确认事件和完整 `done` 收尾状态。
2. API 层确认拒绝、过期和错误 token 的完整链路。
3. 不同 session 并行、并发异常后的锁释放及线程清理。
4. Agent turn orchestration 的正常、超预算、工具异常和 compaction 主链路。

### P1

1. SessionList、InputBar、SettingsModal 和 MessageBubble 组件测试。
2. MCP 客户端、工具执行器的超时、断连、协议错误和恢复。
3. 配置更新原子性、非法配置回滚和密钥脱敏。
4. ontology backend 的 SQL/action 正常与故障链路。

## 5. 结论

本轮建立了可运行的自动化回归基线，并完成第一批 P0/P1 状态机、SSE、并发、缓存与 replay 测试。当前以“72 条 Python + 11 条前端测试全部通过、前端生产构建通过”作为回归基线，不统计代码覆盖率。下一轮应按业务风险优先覆盖 Agent turn orchestration、MCP/tool executor、API 剩余并发与确认分支，以及前端关键组件。