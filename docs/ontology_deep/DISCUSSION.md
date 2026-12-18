# Ontology_deep 讨论文档（多会话协作入口）

> **历史快照｜2026-08-17**：下文是 dsh/全 TS 迁移的设计协作记录，不是当前 bentiagent 实施清单；原裁决与阶段状态保留。当前实现对照及阅读顺序见 [README.md](README.md)。

> **本文档的用途**：Ontology_deep 是"以 DeepSeek Harness (dsh) 为底座、全 TS 重建本体 Agent"的新项目。
> 本文档由主对话维护，拆解为独立"话题卡"。每张卡自带**必读文件清单**，
> 解答会话只需读：`本文档头部（§1-§3）+ 自己负责的那张卡 + 卡内必读文件`，**不要通读整个代码库**。
> 这是防上下文过载、防幻觉的核心机制。

---

## §1 协作协议（解答会话必读）

1. **只认领一张卡**。回答前先读卡内"必读文件"，全部是本机真实路径。
2. **答案写回卡片的"▼ 答案回填区"**，保留其余内容不动。
3. **每个结论必须附证据**：引用具体文件路径 + 行号/符号名/配置键。读不到的文件如实说"未找到"，禁止编造 API 名、事件名、包名。
4. 输出格式遵守卡内"输出要求"。
5. 完成后把卡片状态从 `OPEN` 改为 `ANSWERED`。裁决（`ACCEPTED`/`REWORK`）由主对话做。
6. 两个代码库根路径：
   - **dsh**：`C:\Users\f50012361\deepseek-harness-master\deepseek-harness-master\`
   - **旧本体项目**：`d:\本体Agent\bentiagent-副本\`

## §2 愿景与已定决策（已锁定，解答会话不要重新争论）

| # | 决策 | 理由摘要 |
|---|---|---|
| D1 | 新项目 **Ontology_deep**，以 dsh 为底座（方案 A：真实使用 dsh 运行时，不是仿写） | 吃到 dsh 生态进化 |
| D2 | **运行时全 TS，抛弃 Python**。ontology_backend 的 8 个工具全部 TS 重写，直接注册 `ctx.tools`，**不走 MCP** | embedding 是 HTTP API 非本地模型；依赖全可替换（PyMySQL→mysql2、redis-py→ioredis、pydantic→zod）；消灭 MCP 层 = 少一进程少一层序列化，工具天然进 `tools/pre-execute` 门控 |
| D3 | 唯一 Python 保留：`finetune/`（QLoRA 训练，torch 硬依赖），作为**离线管线**不进新仓库运行时 | 产物是模型权重，经推理 API 服务化 |
| D4 | 四大特色必须保留并插件化：**语义缓存、计划缓存短路、本体门控（写危险分级+人在环确认）、预算控制** | dsh 无对应物（已核实：dsh 的 `guard/` 只是重复提醒/超时，非权限门控） |
| D5 | dsh 已有且更优者直接沿用：session log（append-only+fork+replay）、compaction、skill 体系、telemetry | 替代旧项目 ConversationMemory / compaction.py / trace |
| D6 | 前端：**风格按 dsh web UI，功能按旧项目**（GraphPanel 本体图谱、SkillSteps 执行步骤流为特色件） | 旧前端已是 React+TS，同语言迁移 |
| D7 | 暂不落 OpenSpec 提案，先通过本文档收敛设计 | — |

## §3 已验证的事实底座（解答会话可直接引用，不必重查）

- dsh 架构：Cordis 插件树，无特权核心；`cordis.yml` 分层组合（bundle→profile→patch）；三类事件域（session 持久事件 / `agent/*` waterfall / capability seam）；**不变量："model-visible means logged"**（凡进模型请求的内容必须可从 session log 重建，运行时有断言）。出处：`dsh\docs\architecture.md`。
- waterfall 事件（listener 须调 `next()` 才放行）：`agent/pre-step`、`agent/request`、`llm/stream`、`tools/pre-execute`、`tools/execute`、`tools/post-execute`。
- 旧项目 embedding 配置：`d:\本体Agent\bentiagent-副本\config\llm.yaml` → `cache.semantic.embedding_base_url = dashscope 兼容 OpenAI 接口`，模型 `qwen3.7-text-embedding`。**没有本地 embedding 模型**。
- 旧项目语义缓存护栏（必须移植）：意图门控（WRITE 意图不走缓存不入缓存）+ 写后失效（写工具成功后清 session 缓存）+ 双阈值（threshold=0.88 进复核、direct_threshold=0.95 直接命中）。出处：`config/llm.yaml` cache 段注释、`core/storage/cache.py`。
- 旧项目计划缓存：问题向量→已验证轨迹的计划模板（valid_paths + SQL 模板 + 槽位），命中即绕过 LLM；多重正交校验（相似度/读写意图/槽位可绑定/置信度）任一不过即降级。出处：`core/storage/plan_cache.py`、`config/llm.yaml` plan_cache 段。
- 旧项目预算：TokenBudget 三级线 soft/hard/max（100k/200k/300k），hard 触发降级、max 熔断。出处：`core/runtime/budget.py`、`config/llm.yaml` budget 段。
- 旧项目门控：`core/agent/write_policy.py`（识别写工具+按本体对象/字段做危险分级）+ `core/agent/confirmation.py`（高危写挂起等用户确认）。
- Python SDK 定位：只是 stdio JSON-RPC **驱动层**（起 dsh 运行时子进程），不能写插件；支持 `cordis="自定义组合.yml"`。全 TS 后此 SDK 也不需要了。

**第一批调研新增事实（2026-08-17，来源见 answers/ 目录，已裁决 ACCEPTED）**：
- **缓存短路的正确挂点是 `llm/stream` waterfall，不是 `agent/pre-step`**：pre-step 的 reject/enter([]) 只能关 turn、没有输出答案的通道（reject 还会吞掉 user/message 不落日志）；`llm/stream` 短路（不调 next()、yield 合成 chunk 流：block-start→text-delta→block-end→finish{stop}）有官方生产级先例 `packages\test-support\llm-replay`，全部 session event 由 AgentLoop 自动合法落日志。详见 answers/T1。
- **人在环确认可全套复用 dsh 的 `ctx.approval` seam**（`@deepseek-ai/dsh-user-approval`）：门控插件只需在 `tools/pre-execute` 返回 `{kind:'ask', reason}`，挂起/Web UI 面板/回流/审计事件（approval/asked、approval/decided）全部现成。**缺口**：SDK JSON-RPC 协议无 approval 往返方法（只能旁观），headless 下 fail-closed 拒绝。outcome 只有 allowed-once（无"本会话都允许"）。详见 answers/T2。
- **插件规范**：配置库是 schemastery（非 zod）；普通插件包 package.json **没有** dsh 字段；资源用 `ctx.effect()` 包裹自动 unwind；硬依赖 `export const inject = [...]`；服务名全应用扁平命名空间需加前缀。模板见 answers/T3。
- **工具层结论**：技能层（skills/）扁平化删除，增值逻辑（pushdown/错误软化）并入 TS 工具本体；`ctx.ontology` 服务是 5 个工具的公共底座（JSON 加载+索引+write_capability+原子写+失效通知）；执行action 必须单连接事务（mysql2 getConnection+beginTransaction，autocommit 语义与 pymysql 相反）；写能力门卫（缺省全拒绝）是安全核心必须原样迁移；旧 execute-sql **无 SELECT-only 校验**是固有缺陷，重写必须补。详见 answers/T7。
- **（T1 裁决产出，已抽查验证）缓存短路的官方挂点是 `llm/stream` waterfall**：listener 不调 `next()`、yield 自己的 chunk 流即短路（`packages\llm\llm\src\index.ts` L54-64 JSDoc 明示；先例 `packages\test-support\llm-replay\src\index.ts` L751）。`agent/pre-step` 只能 reject/改写输入，**不能注入答案**（`assistant/message` 受 `requireOpenStep` 不变量约束，`packages\core\session\src\invariant.ts` L118）。loop 会把合成流自动落日志，插件零手写 append。
- **（T1 产出）`GenerateOptions` 深冻结只读**；带 `sessionId` 与 `purpose` 字段——`purpose = 'compaction' | 'session-title'` 的辅助调用**绝不能被缓存短路**。
- **（T5 产出，已抽查验证，修正 T1 风险④）out-of-tree 插件的自定义 session event 当前不可用**：未知事件类型且非 ignorable 会使整个 session log 拒绝重载（coordinator.ts L1063-1064）；`KNOWN_SESSION_EVENT_TYPES` 是仓内生成物，注册面官方明示 deferred（known-event-types.ts L15-16）；`Session.append()` 无设置 ignorable 入口。**所有自研事件（cache-hit / gate-decision / budget-warning 等）一律用运行时 `Events` 域 `ctx.emit`，不落 session log**；持久审计搭 approval/asked+decided 便车；向上游提注册面需求。

---

## §4 话题卡

状态图例：`OPEN`（待解答）/ `ANSWERED`（已回填待裁决）/ `ACCEPTED` / `REWORK`

---

### T1 [P0] [ACCEPTED] Spike：`agent/pre-step` 能否"短路一个 turn 并注入合成答案"？

**背景**：语义缓存命中 / 计划缓存命中时，旧项目直接返回缓存答案、完全不调 LLM。迁到 dsh 后，这个"绕过模型直接给答案"的动作必须在 `agent/pre-step`（或其他挂点）实现。架构文档只说 reject/空 claim 会"关闭一个无 step 的 turn"，没说能否**替模型作答**。同时受"model-visible means logged"不变量约束：合成答案必须以合法 session event 落日志，否则 UI 渲染不出来、重放也会断。

**具体问题**：
1. `agent/pre-step` 的 waterfall 签名是什么？listener 拿到什么、能返回/改写什么？`reject` 与 `enter(messages)` 的精确语义？
2. 有没有官方途径在不发起 LLM 请求的情况下追加一条 `assistant/message` session event？（找：session append API、`ctx.sessions` 接口、或既有插件先例）
3. 若 pre-step 不行，备选挂点：`agent/request` waterfall 能否不调 `next()` 而直接构造一个假的流式响应（伪 `llm/stream`）？dsh 代码里有没有 mock/replay 类插件可参考（如测试用 LLM stub）？
4. 结论请给出：推荐挂点 + 需要 emit 的 session event 序列（如 `turn/start → user/message → assistant/message → turn/end`？）。

**必读文件**（dsh 根：`C:\Users\f50012361\deepseek-harness-master\deepseek-harness-master\`）：
- `docs\architecture.md`（Turn flow 一节）
- `docs\subsystems\core.md`、`docs\subsystems\session.md`
- `packages\core\`（找 agent-loop 与 agent 包的 pre-step 实现源码）
- `packages\test-support\`（找 LLM stub/mock 先例）
- `docs\event-producer-consumer.md`（事件生产者/消费者表）

**▼ 答案回填区**

**结论：可行，但不在 `agent/pre-step`——正确挂点是 `llm/stream` waterfall 短路（dsh 官方支持且有先例）。pre-step 手动 append 合成答案的路线被 session invariant 硬性封死。**

#### Q1 `agent/pre-step` 精确签名与语义

```ts
// dsh packages\core\agent\src\runtime-types.ts:231
'agent/pre-step'(
  this: Scoped<Agent>,
  payload: { agent: Agent; messages: UserMessage[]; turn: number; step: number; signal: AbortSignal },
  next: () => Promise<PreStepDecision>,
): Promise<PreStepDecision>

// packages\core\agent\src\types.ts（docs\subsystems\core.md "Interception decisions" 引用）
type PreStepDecision = { kind: 'reject' } | { kind: 'enter'; messages: UserMessage[] }
```

- payload 携带 **`agent` 引用**（可达 `agent.session`）、独占认领的消息批 `messages`、拟开 step 的坐标、turn 级 `signal`。调 `next()` = 保留当前消息继续链条。
- **`reject`**：不开 step，turn 以 `turn/end { reason: { kind: 'blocked' } }` 关闭（`agent-loop\src\agent.ts` `turn()` ~L265-268：`if (decision.kind === 'reject') { turnEnds = { kind: 'blocked' }; return false }`）。
- **首步 `enter` 空批**：同样不开 step，turn 以 `{ kind: 'completed' }` 关闭（agent.ts ~L271-275）。两种情况都留下 `turn/start → turn/end` 的持久记录，但**中间无任何 step，也没有合法位置放答案**。
- 被最终 decision 省略的已认领消息保持移除；claim 之后新到的输入留在 inbox（docs\subsystems\core.md "Interception decisions"）。

#### Q2 有没有官方途径在不发请求时追加 `assistant/message`？

**没有。** `Session.append(type, data, opts)` 本身是公开 API（`docs\subsystems\session.md` "Session public API"，surface 事件需带 `SurfaceIntent`），技术上从 pre-step 里能调到 `agent.session.append('assistant/message', …)`；但 session 不变量强制 **`assistant/message` 必须命名当前 open 的 turn/step**：

```
// dsh packages\core\session\src\invariant.ts:118-121
case 'assistant/message': {
  requireOpenStep(trace, 'assistant/message', event.data.turn, event.data.step, fail)
```

pre-step 短路路径（reject / 空 enter）**根本没有 open step**，append 必触发 invariant fail。`assistant/chunk`、`tool/call`、`tool/result`（append 形态）同受 `requireOpenStep` 约束。故"绕过请求、手写 assistant 事件"没有合法通路。

#### Q3 `agent/request` 能否伪造流？→ 不能；`llm/stream` 才是官方短路点

- `agent/request` waterfall 只交换 **call config**：`(payload, next: () => Promise<LlmCallConfig>) => Promise<LlmCallConfig>`（runtime-types.ts:244），注释明言 "Model-visible content must use logged channels; this waterfall cannot mutate messages"。它管换模型/路由，碰不到响应流。
- **`llm/stream` waterfall 官方支持短路**（`packages\llm\llm\src\index.ts:54-64`）：

  > "call `next()` to reach the resolved adapter's stream, **or yield your own chunks to short-circuit**."

  签名：`'llm/stream'(this: LlmRuntime, options: GenerateOptions, next: () => AsyncIterable<StreamChunk>): AsyncIterable<StreamChunk>`。
- **官方先例 = `packages\test-support\llm-replay`**：`ctx.on('llm/stream', (options, _next) => replay(options))`（index.ts ~L750，不调 next 返回合成 `AsyncIterable<StreamChunk>`）；其合成序列即模板（index.ts L237-242）：`{type:'block-start', index, blockType}` → `{type:'block-end', index, block}` → 可选 `{type:'usage', usage}` → `{type:'finish', reason:{kind:'stop'}}`。`llm-mock-server` 是 HTTP 层 mock，参考价值低于 llm-replay。
- 合成流会被全局不变量校验（`packages\llm\llm\src\invariant.ts:88`，`prepend+global` 的 `validateStream`）：block-start/block-end 必须配对、`finish` 必须收尾且此前所有 block 已闭合——语法错误 fail fast，这是护栏不是障碍。
- 短路后 **loop 自动完成全部落日志**：`agent-loop\src\agent.ts` L345-351 逐 chunk `append('assistant/chunk')`，L373-383 组装后 `append('assistant/message', {turn, step, message, usage?}, { surfaceOp:'append', sourceEventSeqs: chunkSeqs })`。"model-visible means logged" 天然满足，UI/重放/fork 全部正常。

#### Q4 推荐方案

**推荐挂点：`llm/stream` waterfall。** 缓存插件 listener 拿 `options`（含 `messages`、`sessionId`（types.ts:349）、`purpose`（types.ts:355））做匹配：命中 → 返回合成 chunk 流；未命中 → `return next()`。pre-step 完全不参与短路（它仍可用于旧项目"先查历史回放"这类**丢弃输入**的场景，但注入答案不行）。

**事件序列（缓存命中一问一答，全部由 loop 自动产生，插件零手写 append）**：

```
turn/start
  step/start
  user/message                （认领的用户问题）
  request/header              （首步或配置变化时）
  assistant/chunk × N         （合成流的每个 chunk 原样入日志）
  assistant/message           （loop 组装，sourceEventSeqs=chunk seqs）
  step/end
turn/end { kind: 'completed' }
```

**计划缓存变体**：合成流可 yield `tool-call` block（`ToolCallBlock { type:'tool-call', id: CallId, name, arguments }`，types.ts:78-84）→ loop 照常走 `tools/pre-execute → execute → post-execute` 管线（**本体门控插件依然生效**，T5 无需特判）→ 工具结果 owe 下一步 → 下一个 step 的 `llm/stream` 再次被插件接管，yield 终答文本。即"绕过 LLM 但不绕过工具管线"，与旧项目 plan_cache 语义等价且更干净。

**关键源码引用汇总**：
| 事实 | 出处 |
|---|---|
| pre-step 签名/payload | `packages\core\agent\src\runtime-types.ts:231` |
| PreStepDecision、reject/空批语义 | `packages\core\agent\src\types.ts`；`packages\core\agent-loop\src\agent.ts` `preStep()` L226-244、`turn()` L265-275 |
| assistant/message 需 open step | `packages\core\session\src\invariant.ts:118-121` `requireOpenStep` |
| llm/stream 可短路 | `packages\llm\llm\src\index.ts:54-64` 注释 + 签名 |
| 短路先例 | `packages\test-support\llm-replay\src\index.ts` `installLlmReplay()` ~L750、chunk 模板 L237-242 |
| 流语法校验 | `packages\llm\llm\src\invariant.ts` `validateStream` L36-84 |
| loop 自动落日志 | `packages\core\agent-loop\src\agent.ts` L345-351、L373-383 |
| GenerateOptions.sessionId/purpose | `packages\llm\llm\src\types.ts:320-356` |

**风险清单**：
1. **辅助调用误伤**：compaction、session-title 也走 `llm/stream`（`options.purpose = 'compaction' | 'session-title'`，消费者表 `docs\event-producer-consumer.md` L39）。插件必须 `purpose === undefined && sessionId !== undefined` 才考虑短路，否则标题/压缩摘要会被缓存答案污染。
2. **chunk 语法**：合成流违反 block 配对/finish 规则会被 invariant fail fast（行为正确但要在单测里覆盖，用 `test-support/agent-loop-testkit`）。
3. **token 口径**：合成流不带 `usage` chunk → `assistant/message` 无 usage → token-meter 不计缓存命中。属期望行为，但 T6 预算统计口径须注明。
4. **来源标注**：loop 组装的 `assistant/message.source.provider/model` 仍是原请求路由名，日志上看不出"来自缓存"。建议缓存插件另 emit 自定义 session event（declaration-merge 扩展 `SessionEventMap`，如 `ontology/cache-hit`，标 `ignorable: true`），供审计/UI 徽标（衔接 T4/T5 审计方案）。
5. **热路径延迟**：embedding HTTP 调用发生在 `llm/stream` listener 内（同步等待才能决定短路与否）。必须保留旧项目降级：embedding 失败/超时 → 直接 `next()`，绝不阻塞主链路。
6. **请求不可变**：loop 构建的 `GenerateOptions` 深冻结（`markAgentLoopRequest`，index.ts:56-61 注释），listener 只读——缓存匹配只读 `messages` 即可，无需改写。
7. **CallId 唯一性**：计划缓存伪造 tool-call 时需自造唯一 `CallId`（branded 类型，经工厂构造），冲突会破坏 `tool/call`↔`tool/result` 配对。

---

### T2 [P0] [ACCEPTED] Spike：人在环确认在 dsh 里的通路（headless / SDK / web 三模式）

**背景**：本体门控的核心体验：高危写操作 → 挂起 → 展示危险计划给用户 → 用户确认/拒绝 → 恢复/中止。dsh 的 `dsh-base` bundle 提到 "sandbox and approval policy"，web UI 大概率有确认交互；但 Ontology_deep 可能以自有前端或 API 服务形态运行，确认信号如何流转必须查清。

**具体问题**：
1. dsh 现有 approval 机制叫什么、在哪个包？（在 `packages\` 里搜 approval/confirm/permission 相关包名与事件）
2. `tools/pre-execute` waterfall 里挂起执行、等待外部信号的官方模式是什么？（Promise 悬挂？专门的 interaction 服务？注意有 `packages\interaction\` 目录）
3. Web UI 模式：确认请求如何到达浏览器、用户点击后如何回流？
4. 无头/JSON-RPC 模式：`@deepseek-ai/dsh-sdk-jsonrpc-server` 的协议里有没有 approval 往返？若没有，自定义 JSON-RPC 方法的扩展点在哪？
5. 结论请给出：Ontology_deep 门控插件的确认通路设计建议（复用什么、自建什么）。

**必读文件**：
- `packages\interaction\`（整个目录结构 + README）
- `packages\bundle\base\README.md`（approval policy 相关）
- `docs\tool-execution-pipeline.md`
- `packages\sdk\`（jsonrpc-server 协议定义）
- `docs\subsystems\tools.md`

**输出要求**：机制名+包名+事件/接口签名引用；三种运行模式各一条通路图（文字版）；复用 vs 自建建议。

**▼ 答案回填区**

**已回答 → 全文见 `answers/T2-approval-pathways.md`**。摘要：dsh 有完整 approval seam（`ctx.approval`，包 `packages\interaction\user-approval`）。官方模式：pre-execute 返回 `{kind:'ask', reason}` → registry 调 `approval.request()` → `approval/request` answerer waterfall 悬挂 Promise。Web 全链路现成（apiproxy answerer→MuxFrame→ApprovalPanel→/api/respond）；ACP 有 `session/request_permission` 往返；**SDK JSON-RPC 无 approval 往返（唯一缺口）**。门控插件只需自建 pre-execute 监听器。关键坑：`danger-full-access` preset 的 policy=never 是自动**拒绝**不是放行；outcome 只有 allowed-once 会连环弹窗；approval.request 必须在 open turn 内。

---

### T3 [P0] [ACCEPTED] Cordis 插件开发最小规范（所有插件话题的前置）

**背景**：T4-T8 的插件都要按同一套规范写。需要一份"Ontology_deep 插件作者手册"级别的摘要。

**具体问题**：
1. 一个最小 dsh 插件的完整解剖：`package.json` 的 `dsh` 字段、apply 函数签名、Service 注册、事件监听、**可逆效果**（unload 时如何 unwind）。
2. 插件如何声明依赖其他服务（inject/provide 的语法）？
3. 插件如何读配置（config schema 用什么库声明，typert？zod？）？
4. 如何把自研插件挂进 `cordis.yml`（本地路径引用 out-of-tree 插件的写法）？
5. 测试规范：用 `test-support` 写插件单测的最小样例长什么样？
6. 请产出一个"语义缓存插件骨架"伪代码（仅结构，不实现逻辑）作为 T4-T8 的模板。

**必读文件**：
- `docs\cordis-primer.md`
- `docs\cordis-tutorial\`（目录下全部）
- `docs\cookbook\adding-a-package.md`、`docs\cookbook\adding-a-tool.md`
- `packages\guard\repeat-tool-reminder\`（最小真实插件全源码，做样板）
- `packages\preset\`（看配置声明方式）

**输出要求**：规范摘要（≤80 行）+ 插件骨架伪代码 + 挂载 cordis.yml 示例片段。

**▼ 答案回填区**

**已回答 → 全文见 `answers/T3-plugin-authoring-guide.md`**。摘要：函数插件导出 `apply(ctx, config)`+`name`+`inject`+`Config`（schemastery，非 zod）；服务用 `Service` 子类+declare module 类型合并；资源包 `ctx.effect(() => disposer)` 自动 unwind；本地插件在 cordis.yml 用相对路径 `name: './plugins/xx/src/index.ts'`（相对 yml 所在目录）；测试用 `mountAgentLoopTestDependencies` + MockAdapter 无网络驱动。含可直接照抄的语义缓存插件骨架。勘误：普通插件包无 dsh 字段。

---

### T4 [P1] [ACCEPTED] 语义缓存插件设计（依赖 T1、T3）

**背景**：移植旧项目 SemanticCache 到 TS 插件。embedding 走 dashscope OpenAI 兼容 HTTP API（无跨语言协议问题）。必须保留三护栏：意图门控、写后失效、双阈值。新问题：dsh 语境下"缓存命中答案"如何满足 model-visible-means-logged（衔接 T1 结论）。

**⚡ T1 裁决输入（已定，按此设计）**：挂点 = `llm/stream` waterfall，命中则 yield 合成 chunk 流（`block-start → block-end → finish`，参照 llm-replay 模板），未命中 `return next()`。硬约束：① 仅当 `options.purpose === undefined && options.sessionId !== undefined` 才考虑短路；② embedding 失败/超时立即 `next()` 不阻塞；③ 另 emit 自定义 session event（建议 `ontology/cache-hit`，declaration-merge 扩展 `SessionEventMap`，标 ignorable）供审计与 UI 徽标（**已被 T5 修正：降级为运行时 `Events` 域 `ctx.emit('ontology/cache-hit', …)`，不落 session log，见 §3**）；④ `GenerateOptions` 深冻结，只读 `messages` 做匹配。

**具体问题**：
1. 缓存键与作用域：旧项目 scope=session。dsh 的 session id 从哪拿（agent 上下文 API）？fork 出的子 session 是否共享缓存？（建议+理由）
2. 存储选型：进程内 Map+TTL vs ioredis。dsh 的 `packages\storage\` 提供了什么抽象，能否复用？
3. 意图分类（READ/WRITE）旧实现是关键词规则（`core/storage/cache.py` 的 `classify_intent`）。移植为 TS 纯函数即可，还是该升级为小模型判别？（给建议，倾向先纯函数平移）
4. 写后失效：如何监听"写工具执行成功"——挂 `tools/post-execute` 还是订阅 session event？写工具清单从门控插件（T5）共享还是各自维护？
5. embedding 调用失败的降级行为（旧项目：直接 miss 不阻塞主链路，须保留）。
6. 与计划缓存（同样要 embedding 与短路）的关系：一个插件还是两个？共享 embedding client 服务化（`ctx.embedding`？自定义 seam）？

**必读文件**：
- 旧：`d:\本体Agent\bentiagent-副本\core\storage\cache.py`（全文，含 CacheEntry/SemanticCache/classify_intent/cosine）
- 旧：`d:\本体Agent\bentiagent-副本\config\llm.yaml`（cache 段）
- 旧：`d:\本体Agent\bentiagent-副本\core\agent\cache.py`（SemanticCacheMixin，看主链路怎么用缓存）
- dsh：`packages\storage\README.md` 及子包
- 本目录：`answers/T1-llm-stream-shortcircuit.md`（挂点结论：llm/stream 短路 + 合成 chunk 序列 + 7 条风险）
- 本目录：`answers/T3-plugin-authoring-guide.md`（插件骨架模板）

**输出要求**：插件设计文档（服务/事件挂点/配置 schema/数据结构/时序图文字版）+ 开放问题清单。

**▼ 答案回填区**

**已回答 → 全文见 `answers/T4-semantic-cache-design.md`**。摘要：
- **结构 = 3 插件 + 1 薄壳**：`ctx.ontologyEmbedding`（HTTP embedding，永不 throw，失败 resolve undefined）、`ctx.semanticCache`（纯存取/匹配）、`ctx.planCache`（边界预留）、`ontology-cache-shortcircuit` 薄壳持有**唯一** `llm/stream` listener（waterfall 顺序由注册序决定且插件加载序不可控，收拢后 planCache→semanticCache 优先级变成代码内确定逻辑）。
- **作用域**：键 = `options.sessionId`（types.ts:349）；fork 子会话独立 SessionId（session/index.ts:1081）→ **不共享缓存**（安全默认）。条目保留 config/ontology 双签名兜底。
- **存储**：进程内 Map+惰性 TTL（首版）；dsh storage 仅 kv facet、无 TTL、写必落盘（backend.ts:30-115），不适合易失缓存；ioredis 推迟到多进程部署。接口按 async 预留换后端。
- **意图分类**：WRITE_VERBS 词表纯函数平移（cache.py:13-43），不上小模型（热路径+词表已 eval 验证）；共享模块供双缓存用。
- **写后失效**：挂 `tools/result`（**emit** 观察事件，tools/src/index.ts:197，失败被容错）而非 post-execute waterfall；写工具识别复用 `ctx.ontology.isWriteTool`（T7 底座），本体变更通知触发全清。
- **降级**：精确匹配前置（零网络）→ embed 失败/超时立即 next()；写入侧同降级。
- **双阈值变更**：短路架构下 partial 复核无处安放 → 首版**仅 ≥direct_threshold 短路**，threshold 区间只 emit shadow 事件观测（开放问题 #1）。
- 开放问题 6 条：partial 复核、fork 预热、多进程、cache-hit 事件 schema、精确匹配窗口、token 口径。

---

### T5 [P1] [ACCEPTED] 本体门控插件设计（依赖 T2、T3）

**背景**：移植 write_policy（写工具识别 + 按本体对象/字段危险分级 + 生成人类可读的危险计划描述）+ confirmation（高危挂起确认）。全 TS 后工具是原生 `ctx.tools` 注册，门控挂 `tools/pre-execute` waterfall。

**⚡ T1 裁决输入**：计划缓存短路走 `llm/stream` 伪造 tool-call block，工具调用**照常经过 `tools/pre-execute → execute → post-execute` 管线**——门控天然覆盖缓存重放路径，无需任何特判。

**⚡ T2 裁决输入（已定，按此设计）**：确认流**不自建挂起逻辑**——门控插件只做 `tools/pre-execute` 监听器，高危写返回 `{kind:'ask', reason: 人类可读危险描述}`，挂起/UI/回流/取消全部由 `ctx.approval` seam 承担（Web/ACP 通路现成）。硬约束：① `ApprovalRequest` 不携带工具参数，危险描述必须全部压进 `reason`（UI 靠 callId 关联参数展示）；② 唯一放行值 `allowed-once`，`rejected/cancelled/unavailable` 一律 deny（fail-closed），"超时默认拒绝"天然成立；③ 无 `allow-always`/授权记忆——若要"本次会话不再问"须插件自己记状态；④ `policy='never'` 是自动拒绝不是自动放行；⑤ SDK JSON-RPC 模式无 approval 往返，headless 场景须自带 answerer 或接受 fail-closed。

**具体问题**：
1. 旧 write_policy 的分级规则引擎逐条盘点（`is_write_tool`/`classify_write_danger`/`_raw_plan` 等），哪些是通用逻辑、哪些绑死了旧工具名？TS 移植时的规则数据结构建议。
2. 本体数据（SupplyChain JSON）在插件里如何加载与热更新？是否应该抽成独立服务（`ctx.ontology`）供门控/检索/SQL 工具共享？（倾向：是——这是 Ontology_deep 的核心 seam）
3. 确认流对接 T2 结论：pre-execute 挂起 → interaction → 恢复的插件内实现要点。
4. 拒绝/超时的语义：拒绝后给模型回什么 tool result（旧项目 `extract_write_denied`）？确认超时默认拒绝？
5. 审计：每次门控决策（放行/挂起/拒绝）是否应 emit 自定义 session event 以便重放审计？（建议+事件命名）

**必读文件**：
- 旧：`d:\本体Agent\bentiagent-副本\core\agent\write_policy.py`（全文）
- 旧：`d:\本体Agent\bentiagent-副本\core\agent\confirmation.py`（全文）
- 旧：`d:\本体Agent\bentiagent-副本\ontology_backend\SupplyChain（供应链）.json`（浏览结构即可）
- dsh：`docs\tool-execution-pipeline.md`
- 本目录：`answers/T2-approval-pathways.md`（approval seam 复用/自建清单 + 三模式通路 + 7 条风险）
- 本目录：`answers/T3-plugin-authoring-guide.md`（插件骨架模板）
- 本目录：`answers/T7-tools-rewrite-mapping.md`（工具读写分类 + ctx.ontology 底座 + 写能力门卫）

**输出要求**：插件设计文档 + `ctx.ontology` seam 的接口草案 + 规则数据结构定义 + 审计事件方案。

**▼ 答案回填区**

**已回答 → 全文见 `answers/T5-ontology-guard-design.md`**。摘要：ontology-guard 插件 = 一个 pre-execute 监听器（声明式规则表首条命中定级，high→ask、其余 `return next()` 不越权拍板）+ 一个 post-execute 监听器（WeakMap 标记被 ask 的 exec，用户拒绝后 replace feedback 补旧项目"不要再尝试"引导语——dsh 固定拒绝文案仅 `the user rejected tool "X"`，tools/index.ts L1716）。deny 给模型的形态实证：registry 物化 `{content:[{text:'Error: <reason>'}], isError:true}`（L1486-1499），三种非放行 reason 可区分。`ctx.ontology` 接口草案：不可变版本化 `snapshot()` + `registerAction()`（系统内唯一写路径，写后自失效 + `ctx.emit('ontology/updated')`）+ 显式 `reload()`；热更新以显式失效为主，fs.watch 仅作 dev 开关（ctx.effect 包裹）。规则表复刻旧语义：默认高危、INSERT/add 白名单低危、SQL 前缀分类通用迁移；发现旧 bug：`_field_label` 读 `properties` 而 JSON 实际键是 `data_properties`（write_policy.py L85），中文标签一直静默失效，TS 版修复。**重要发现（推翻 T1 风险4 建议）**：out-of-tree 插件的自定义 session event 会让 log 永久拒载——`KNOWN_SESSION_EVENT_TYPES` 是仓内生成物且 `Session.append()` 无 ignorable 入口（coordinator.ts L1063、known-event-types.ts L9-18）；审计方案降级为：运行时 `Events` 域 `ontology/gate-decision`（emit，不落盘）+ 持久审计搭 `approval/asked`（reason 全文入日志）便车；**T4 的 `ontology/cache-hit` 同受阻断，需连锁修正**。开放问题：undoAction/registerAction 定级、reason 多行渲染、grant 是否传子代理。

---

### T6 [P1] [ACCEPTED] 预算插件：dsh token-meter 差距分析（依赖 T3）

**背景**：旧项目 TokenBudget：会话级累计 token 三级线（soft 警告/hard 降级/max 熔断），配合 model_fallback 降级链。dsh 的示例 cordis.yml 里出现过 `token-meter` 行，SDK 有单请求 `max_tokens`。需要搞清 dsh 已有多少、差多少。

**⚡ T1 裁决输入**：缓存命中的合成流不带 `usage` chunk → `assistant/message` 无 usage → 缓存命中不计入 token 统计。预算口径设计须显式说明此行为（这是期望行为：命中=零 token 成本）。

**具体问题**：
1. dsh 的 token-meter 包在哪、统计口径是什么（per-request/per-session/累计？含 cache-hit token 吗）、暴露什么服务或事件？
2. dsh 有没有"预算超限 → 阻断下一步请求"的现成策略插件？
3. 旧项目降级链（`core/runtime/model_fallback.py`：按错误类型+剩余链决定切换模型）在 dsh 里应挂 `agent/request` 还是 `llm/stream` waterfall？dsh 的 llm adapter 层有没有内建重试/切换？
4. 成本核算（旧 trace 的 cost_per_1k 三费率）——dsh telemetry 是否已算钱？
5. 结论：预算插件的最小职责边界（哪些复用 dsh、哪些自建）。

**必读文件**：
- dsh：在 `packages\` 全局搜 `token-meter`（包源码+README）
- dsh：`docs\subsystems\llm-streaming.md`
- 旧：`d:\本体Agent\bentiagent-副本\core\runtime\budget.py`、`core\runtime\model_fallback.py`
- 旧：`config\llm.yaml`（budget 段、observability 段费率注释）

**输出要求**：差距对照表（dsh 已有/旧项目有/Ontology_deep 需自建）+ 插件职责边界 + 挂点建议。

**▼ 答案回填区**

**已回答 → 全文见 `answers/T6-budget-gap-analysis.md`**。摘要：dsh **只有计量没有策略**——`ctx.tokenMeter`（`packages\llm\token-meter`，零配置）提供 `measure()` per-request 压力快照 + `tokenUsage` 会话累计投影（四桶不相交：uncachedInput/output/cacheRead/cacheWrite，回放精确、天然随 session 恢复）；guard 组无任何预算/quota 包，telemetry **不算钱**（cost/price/USD 全仓零命中，llm-retry README 明示成本控制归部署方）。三级线全部自建：**soft→`agent/pre-step` 放行+emit 自定义警告事件；hard→`agent/request` 返回替换 `LlmCallConfig` 换低价模型；max→`agent/pre-step` reject 熔断**（turn/end blocked）。降级职责拆两半：瞬时错误重试**复用现成 `@deepseek-ai/dsh-llm-retry`**（默认重试 RATE_LIMIT/SERVER/TIMEOUT 等各 2 次），跨模型切链自建于 `agent/request`（+可选 `agent/request-error` 移植 should_fallback 码表）。缓存命中合成流无 usage = 计 0 token（印证 T1 裁决输入，且比旧 cache_hit_discount 折扣更干净——dsh 四桶可直接按桶计价）。算钱自建：费率表进插件 config，读四桶相乘。开放：subagent 子会话预算归属未查。

---

### T7 [P1] [ACCEPTED] ontology 工具全 TS 重写映射表

**背景**：D2 已定：8 个 Python 工具文件全部 TS 重写为原生 `ctx.tools` 工具，不走 MCP。需要逐文件盘点输入/输出/副作用/依赖，形成重写清单。

**具体问题**：对下列每个文件给出：功能一句话、入参/出参 schema、读还是写（供门控分类）、外部依赖（MySQL 表？本体 JSON？HTTP？）、TS 重写要点与风险：
1. `ontology_backend\查询sql语句接口.py`
2. `ontology_backend\根据对象类查询行动类接口.py`
3. `ontology_backend\生成sql.py`
4. `ontology_backend\语义检索链路接口.py`（BFS 已确认纯算法）
5. `ontology_backend\执行action.py`
6. `ontology_backend\注册action.py`
7. `ontology_backend\fault_injection.py`
8. `ontology_backend\db_config.py`（连接管理 → mysql2 连接池方案）
另外：`skills\` 目录下 9 个技能包与上述接口的调用关系（谁包装谁），Ontology_deep 里"技能"这层还需要吗，还是直接扁平化为工具？

**必读文件**：
- 旧：`d:\本体Agent\bentiagent-副本\ontology_backend\`（上列全部文件）
- 旧：`d:\本体Agent\bentiagent-副本\skills\registry.py` + 任选 2-3 个技能子目录看结构
- 旧：`d:\本体Agent\bentiagent-副本\core\tools\tool_executor.py`（现有工具分发方式）
- dsh：`docs\cookbook\adding-a-tool.md`

**输出要求**：映射表（8 文件 × 上述维度）+ 技能层去留建议 + 重写顺序建议（按依赖拓扑）。

**▼ 答案回填区**

**已回答 → 全文见 `answers/T7-tools-rewrite-mapping.md`**。摘要：8 文件映射表完成。要点：技能层扁平化删除（增值逻辑并入工具本体）；重写顺序 = ① mysql2 池 + ctx.ontology 服务 → ② 只读三件套（execute-sql 补 SELECT-only、semantic-retrieval 含两条硬编码中文补丁不可漏迁、queryAction）→ ③ generate-sql（并入 pushdown）→ ④ executeAction/undoAction（单连接事务、写能力门卫先行）→ ⑤ registerAction（验证注册后立即可见）→ ⑥ 故障注入改 tools/execute wrapper。发现旧缺陷：execute-sql 无 SELECT-only 校验、generate_sql schema 漂移（NebulaGraph 描述/operator enum 过窄）。

---

### T8 [P2] [ACCEPTED] 经验学习与 learned skills → dsh 体系映射（依赖 T3）

**背景**：旧项目 ExperienceStore（失败反思→规则沉淀→按问题相似度注入 prompt）+ LearnedSkillStore（成功轨迹→可复用技能）。dsh 有 skill 包与 prompt-section 组装（`ctx.systemPrompt`）。

**具体问题**：
1. dsh skill 的存储格式与激活机制（SKILL.md 式？动态注册？）——learned skills 能否运行期写入新技能并即刻生效？
2. 经验注入应做 prompt-section provider 还是 `agent.inject()`？两者在"进不进 session log"上的差异？
3. 反思生成（LLM 调用）在 dsh 里的合规位置：turn 结束后异步任务（`ctx.jobs`）？
4. 旧 `sanitize_reflection`（清洗幻觉工具名）等护栏的移植清单。

**必读文件**：
- dsh：`packages\skill\`（README+源码结构）
- dsh：`docs\subsystems\system-prompt.md`
- dsh：`packages\jobs\README.md`
- 旧：`d:\本体Agent\bentiagent-副本\core\learning\experience.py`、`core\learning\learned_skills.py`
- 本目录：`answers/T5-ontology-guard-design.md` **Q5**（⚠ 阻断约束：out-of-tree 自定义 session event 会使日志无法重载——反思/经验事件只能走运行时 `Events` 域 `ctx.emit` 或落自有存储，勿设计成 session event）
- 本目录：`answers/T4-semantic-cache-design.md` §0（Service+薄壳拆分范式）、§2（存储选型结论：dsh storage 仅 kv、每写落盘）

**输出要求**：映射方案 + 运行期技能写入可行性结论 + 挂点清单。

**▼ 答案回填区**

- **运行期写入 learned skill 可行**：`ctx.skills.register()`（skill/src/index.ts:440，runtime provider rank 250）注册后 emit `skills/change`，tool-skill 下一个 pre-step 重取快照即进目录；持久化以写盘 SKILL.md 到受 chokidar watch 的技能目录为准（kebab-case 强制，SKILL_NAME L21）。dsh skill 是模型自主调用（目录只含 name+description），旧 triggers 确定性路由有语义回退，用 PromptContext 兜底。
- **经验注入三通道分流**：稳定规则→`systemPrompt.section()`（进 request/header，agent.ts:458-469，不占对话历史）；按问题检索的情景经验→`systemPrompt.context()`（PromptContext 物化为 user/message 快照、变化才追加，runtime-context.ts:66-77）；实时反思教训→`agent.inject()`（=send next-step 不唤醒，agent.ts:130-132，进永久对话历史）。
- **反思生成不用 ctx.jobs**（jobs 包存在但是模型可见的 owner-fenced 长任务协议，无 controller 拒绝启动）：emit 事件（tools/result / session/event turn/end / agent/inbox/inserted）触发 + `ctx.effect` 托管 async + `ctx.llm.stream()` 手工单发。**purpose 是封闭联合 'compaction'|'session-title'（types.ts:355）不可自定义**——反思调用不设 purpose 也不设 sessionId，即天然豁免 T1 缓存短路谓词；代价是 token-meter 不归集（T6 口径需注明）。
- 经验/反思记录落自有 JSONL（备选 dsh-storage kv）+ 运行时 Events 域 ctx.emit，绝不落 session event（遵守 T5 Q5 阻断）。sanitize 护栏 9 条移植清单（含 2 条 dsh 特有新增）见答案文件 §4。
- 详见 [answers/T8-experience-learning.md](answers/T8-experience-learning.md)（映射总表 §5、4 插件挂点清单 §6、风险 7 条 §7）。

---

### T9 [P2] [ACCEPTED] 前端：dsh web UI 扩展点 + 自有特色件植入

**背景**：D6 已定：风格按 dsh、功能按旧项目。旧前端特色件：`GraphPanel`（本体图谱/查询结果图可视化）、`SkillSteps`（工具执行步骤流）。dsh 架构文档提到扩展方式："register a `ConversationNodeDefinition` + keyed renderer"。注意 `packages\web\` 是**搜索能力**不是 UI；真正的浏览器应用要在 `apps\` 和 `packages\bundle\web-app\`、`packages\client\` 里找。

**具体问题**：
1. dsh Web UI 的技术栈与目录（apps 下哪个是浏览器应用、用什么组件体系/状态管理）？
2. `ConversationNodeDefinition` + keyed renderer 的注册与渲染流程（找 `docs\cookbook\adding-a-conversation-node.md`）；自定义节点能否承载复杂交互组件（图可视化库）？
3. GraphPanel 数据流：旧项目工具结果里的 graph 数据（`core/tools/tool_executor.py` 的 `_extract_graph_data`）→ dsh 里应作为工具结果的结构化 payload 还是自定义 session event？
4. SkillSteps 在 dsh 里是否已有等价 UI（工具调用时间线）？差多少？
5. 结论：自有前端仓库 vs fork dsh web-app vs 纯插件注入自定义节点，三选一建议。

**必读文件**：
- dsh：`apps\`（目录结构）、`packages\bundle\web-app\README.md`、`packages\client\`
- dsh：`docs\cookbook\adding-a-conversation-node.md`
- 旧：`d:\本体Agent\bentiagent-副本\frontend\src\components\GraphPanel.tsx`、`SkillSteps.tsx`
- 旧：`d:\本体Agent\bentiagent-副本\core\tools\tool_executor.py`（`_extract_graph_data`）

**输出要求**：扩展点确认 + 三选一建议与理由 + GraphPanel/SkillSteps 植入方案草图。

**▼ 答案回填区**

**结论：选 C——纯插件注入，不 fork、不自建前端仓库。** 全文见 `answers/T9-frontend-extension.md`。

1. 浏览器应用 = `apps\web`，但只是 10 行壳（`main.ts` 仅 `new AppWebEntry(el).run()`）；真身是 React18+Vite+TS 的 **Cordis 客户端插件树 + slot 注册表**（40+ `ui-*` 包，无 Redux，状态=slot store 座位 + ConversationNode 引擎）。
2. 扩展点确认：`ctx.conversationEvents.register(definition)` + `ctx.slots.register({name:'conversation.chat.node', key}, View)`（cookbook 实证）；keyed renderer 是普通 React 组件，**可承载 cytoscape**（约束：只消费 `node.data`、不扫 Session 窗口、高频增量用 animation-frame）。
3. **免 fork 关键事实**：带 `dsh.client` 字段的包由 Host 扫描、经 `/plugins` 动态装载进浏览器（`client\modules\README.md`），新增 UI 插件无需重建 `apps\web` dist。
4. GraphPanel 数据流走**通路 A（工具结果结构化 payload）**：`_extract_graph_data` 迁成 renderer 内纯函数，从 frozen `tool/result` 派生 `{nodes,edges}`，零新事件；仅当图谱要独立成节点才用通路 B（SessionEventMap merge + `ignorable:true`）。
5. SkillSteps **不需移植整件**：`ui-tool` 已有工具调用树（四生命周期状态/递归 subCalls/generic card），唯一实差是中文化——按 `ui-skill` 先例给 8 个本体工具注册 `tool.call.toolview` 原子视图即可。
6. 对 T10 的输入：新仓库不设顶层 `web/`，只在 `plugins/` 加 `ontology-ui` 包（含 client half），cordis.yml 以 `dsh-web-app` bundle 为底 patch 插件名册。
7. 开放问题：`ToolCallOwnerProps.block` 内结果字段形态待读 `ui-tool\src` 核实；cytoscape 体积 vs bundle purity gate 留 T10 验证。

---

### T10 [P2] [ACCEPTED] Ontology_deep 仓库脚手架与 dsh 版本策略

**背景**：dsh 处于 developer preview，官方明示会有破坏性变更。新仓库要在"吃生态"与"防破坏"之间设计缓冲。

**具体问题**：
1. 依赖形态：npm 依赖 `@deepseek-ai/*` 包 vs git submodule vs pnpm patch？dsh 各包是否已发布到 npm registry（查 `package.json` 的 publishConfig 与版本号）？
2. 仓库布局草案评审：
   ```
   Ontology_deep/
   ├─ cordis.yml              # 组合：官方插件 + 自研插件 + 配置
   ├─ plugins/                # 自研插件 workspace（semantic-cache / plan-shortcircuit / ontology-guard / budget-policy / experience / ontology-tools / ctx-ontology）
   ├─ ontology/               # 本体 JSON 资产
   ├─ web/                    # T9 结论决定形态
   └─ offline/                # 指向旧仓库 finetune/ 的说明（不迁入）
   ```
3. 自研插件对 dsh API 的接触面收窄策略（防破坏性变更）：统一经一个 `compat/` 适配层 re-export？
4. pnpm workspace + tsdown/tsup 构建的最小配置参考（抄 dsh 自身的哪份配置最省事）？
5. 锁版本与升级节奏建议。

**必读文件**：
- dsh：根 `package.json`、`pnpm-workspace.yaml`、`tsdown.config.ts`、任一 `packages\*\package.json`
- dsh：`docs\development.md`、`docs\cookbook\adding-a-package.md`

**输出要求**：布局终稿 + 依赖形态结论 + compat 层设计一段 + 构建配置要点。

**▼ 答案回填区**

**依赖形态：npm 依赖（全家族精确 pin），否决 submodule，pnpm patch 仅留逃生舱。** dsh 全家族已发 npm（publishConfig.access=public，repeat-tool-reminder/llm package.json L4-7），但**半数包 `latest` dist-tag 停在化石版 0.0.1-rc.1**（dsh-llm dist-tags 实测 `{latest:0.0.1-rc.1, next:0.1.0-rc.6}`）——必须统一 pin `0.1.0-rc.6`（=next），禁 `^/~`，pnpm overrides 防漂移，无视 latest。submodule 否决理由：dsh 双 face tsc→tsdown→Typert 构建链+几十个 verify 门禁太重（docs\development.md）。

**布局终稿**（对草案两处修订）：新增 `compat/` 适配层与 `profiles/ontology/`（T3 生产挂载正道：profile package.json + cordis.patch.yml）；根 `cordis.yml` 只服务开发态（相对路径挂 `./plugins/x/src/index.ts` 源码模式，零构建）；plugins/ 平铺一层（不抄 dsh 两层分组）；web/ 占位等 T9；ontology/ JSON 资产与代码分离。

**compat 层**：`@ontology/dsh-compat` 是唯一允许直 import `@deepseek-ai/*` 的自研包，re-export 全部接触面（类型+事件名常量+makeSyntheticStream/askApproval 薄封装），lint 禁其他包直引；自带金丝雀测试，升级时签名漂移一处爆。不可收窄例外：`declare module '@deepseek-ai/cordis'` 声明合并必须指向真实模块 id。

**构建**：抄 dsh 根 tsdown.config.ts（workspace glob+esm+es2024）但 `dts:true` 单遍出（不搬 Typert/双 face/tsc-first 两段式）；包模板照 T3；测试用 agent-loop-testkit。**升级节奏**：按 rc 原子 bump 全家族（禁混 rc），滞后一个 rc，lockfile 提交，本地 dsh checkout 固定对应 tag 作只读源码参考（npm 包不发 src）。

全文（含 npm 实测版本表+证据索引+3 个开放问题）：`answers/T10-repo-scaffold.md`。

---

## §5 裁决记录（主对话维护）

| 卡 | 状态 | 裁决摘要 | 日期 |
|---|---|---|---|
| T1 | ACCEPTED | 主对话抽查 3 处支柱引用全部属实（llm/stream JSDoc 短路语义 index.ts L54-64 ✔；requireOpenStep 封死 pre-step 注入 invariant.ts L118 ✔；llm-replay 先例 index.ts L751/L238 ✔）。结论采纳：短路挂点=llm/stream；连锁约束已传播至 T4/T5/T6 与 §3。 | 2026-08-17 |
| T2 | ACCEPTED | approval seam（ctx.approval）全套复用成立：门控只写 pre-execute 监听器返回 ask。识别出真实缺口：SDK JSON-RPC 协议无 approval 往返（仅三方法+四通知，已验）；反直觉坑：policy=never 是自动拒绝。全文存 answers/T2。 | 2026-08-17 |
| T3 | ACCEPTED | 插件规范可直接照抄（schemastery/ctx.effect/inject/相对路径挂载/testkit）；勘误了"每包有 dsh 字段"的错误背景假设。全文存 answers/T3。 | 2026-08-17 |
| T7 | ACCEPTED | 8 文件映射齐，技能层扁平化论证充分；发现旧代码 2 处固有缺陷（execute-sql 无 SELECT-only、generate_sql schema 漂移）；ctx.ontology 定为公共底座。全文存 answers/T7。 | 2026-08-17 |
| T4 | ACCEPTED | 四组件拆分（embedding 服务/两缓存 Service/单一短路薄壳）论证扎实——单 listener 解决 waterfall 优先级不可控问题；fork 不共享、首版进程内 Map、意图纯函数平移、写后失效挂 tools/result(emit) 均采纳。其中审计事件按 T5 修正降级为运行时 Events。 | 2026-08-17 |
| T5 | ACCEPTED | 声明式规则表 + ctx.ontology seam + 确认流零自建设计完整；揭出旧代码 `_field_label` 读 `properties` vs 实际键 `data_properties` 的实锤 bug；**阻断级发现：out-of-tree 自定义 session event 会使日志无法重载**——主对话三处抽查实锤（coordinator.ts L1063-1064 / known-event-types.ts L15-16 / append 无 ignorable 入口），修正已传播至 T1④/T4③/T6/§3。 | 2026-08-17 |
| T6 | ACCEPTED（附修正） | 差距表成立：dsh 只计量不策略不算钱；tokenUsage 四桶取代 cache_hit_discount、降级拆 agent/request + request-error、重试复用 llm-retry 均采纳。**修正**：soft/max 的 `ontology/budget-warning|exceeded` 不得走 SessionEventMap（T5 阻断），改运行时 `Events` 域 emit。 | 2026-08-17 |
| T9 | ACCEPTED | 三选一定 C（纯插件注入，dsh.client 动态装载免重建 dist）；main.ts 恰 10 行已验 ✔；GraphPanel 走通路 A（工具结果 payload + toolview renderer 纯函数派生）；SkillSteps 不移植整件只注册 keyed 视图。其通路 B（自定义 session event）受 T5 阻断约束，升级前须上游开注册面。 | 2026-08-17 |
| T10 | ACCEPTED | npm 形态 + 全家族 pin rc.6 策略成立：dist-tag 化石问题（latest=0.0.1-rc.1, next=0.1.0-rc.6）主对话 npm view 复测实锤 ✔；compat 适配层（含不可收窄例外的如实承认）与金丝雀测试设计合理；布局终稿采纳（plugins 平铺、profiles/ 生产态、web/ 待 T9 并入 client 插件）。 | 2026-08-17 |
| T8 | ACCEPTED | 主对话抽查 4 处支柱全实锤（skills.register L440/RUNTIME_RANK L24/skills-change L650 ✔；purpose 封闭联合 types.ts L355 ✔；inject=send('next-step',false) agent.ts L130-131 ✔；PromptContext 物化为 user/message 快照 runtime-context.ts ✔）。采纳：运行期技能双通道（register+写 SKILL.md 目录）；经验注入三通道分流（section/context/inject）；反思弃 ctx.jobs，用事件+ctx.effect+llm.stream 手工单发，**省略 sessionId 规避缓存短路**（代价：token-meter 不归集，T6 预算插件需单独记账——已记入待办）；sanitize 9 条清单。 | 2026-08-17 |

> **主对话核验签章（2026-08-17）**：T2/T3/T7 的 §5 行与卡头 ACCEPTED 为解答会话预写（违反 §1 第 5 条：裁决权在主对话），但主对话抽查后**予以追认**——T2：ApprovalService/`super(ctx,'approval')` L192/198 ✔、PreToolDecision 三态 L588-591 ✔、ACP `approval/request`→`requestPermission` L215/218 ✔、SDK RequestMap 仅三方法 types.ts L101-104 ✔；T3：5 个引用文件路径全部存在 ✔；T7：裸 `cursor.execute(sql)`、`autocommit=False`、pushdown 字符串追加 3 处均在旧源码实锤 ✔。**提醒后续解答会话：只把状态改为 ANSWERED，勿预写 ACCEPTED/§5。**

## §6 依赖关系与建议解答顺序

```
T3 (插件规范) ──┬─→ T4 (语义缓存) ←─ T1 (短路spike)
                ├─→ T5 (门控)     ←─ T2 (确认spike)
                ├─→ T6 (预算)
                └─→ T8 (经验学习)
T7 (工具映射) 独立可先行
T9 (前端) 独立可先行
T10 (脚手架) 独立可先行，但受 T9 影响布局

第一批并行分发建议：T1 ✔、T2 ✔、T3 ✔、T7 ✔（全部 ACCEPTED，2026-08-17）
第二批：T4 ✔、T5 ✔、T6 ✔、T9 ✔、T10 ✔（全部 ACCEPTED，2026-08-17）
第三批：T8

> 当前待分发：**T8**（最后一张）。解答会话除卡内必读外，另须读 `answers/T5-ontology-guard-design.md` 的 Q5（session event 阻断——经验注入/反思事件同受此约束）与 `answers/T4` §0（共享服务拆分范式）。
```

## §7 答案文件索引（answers/ 目录）

| 文件 | 内容 |
|---|---|
| `answers/T1-llm-stream-shortcircuit.md` | 缓存短路挂点：llm/stream waterfall + 合成 chunk 流 + 事件序列 + 7 条风险（T1 卡内另有内联版，含计划缓存 yield tool-call 变体） |
| `answers/T2-approval-pathways.md` | approval seam 全解剖 + 三模式通路 + 复用/自建清单 + 7 条风险 |
| `answers/T3-plugin-authoring-guide.md` | 插件作者手册 + cordis.yml 挂载 + 语义缓存骨架模板 + 证据索引 |
| `answers/T4-semantic-cache-design.md` | 语义缓存设计：3 插件+1 短路薄壳、Map+TTL 选型、意图词表平移、tools/result 写后失效、embedding seam 接口草案、6 开放问题 |
| `answers/T7-tools-rewrite-mapping.md` | 8 工具映射表 + 技能层扁平化 + 重写拓扑顺序 + 证据索引 |
| `answers/T6-budget-gap-analysis.md` | 预算差距对照表（dsh 计量 vs 旧策略）+ 三级线挂点（pre-step/request/pre-step）+ 复用 llm-retry 结论 + 证据索引 |
| `answers/T5-ontology-guard-design.md` | 门控插件设计 + ctx.ontology seam 草案 + 声明式规则表 + 拒绝语义实证 + 自定义 session event 拒载发现 |
| `answers/T10-repo-scaffold.md` | 仓库布局终稿 + 依赖形态裁定（npm pin rc.6，latest tag 化石坑）+ compat 层设计 + tsdown 最小构建 + 锁版本节奏 |
| `answers/T9-frontend-extension.md` | dsh web UI 技术栈/扩展点确认 + 三选一裁定（纯插件注入）+ GraphPanel/SkillSteps 植入草图 + 证据索引 |
