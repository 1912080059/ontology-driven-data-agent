# T2 答案：人在环确认通路（状态：ACCEPTED，2026-08-17）

> 由调研子代理产出，主对话裁决通过。证据均为 dsh 源码文件+行号。

## 结论

dsh 已有一个完整、可直接复用的人在环确认机制：**`@deepseek-ai/dsh-user-approval`**（`ctx.approval` seam）。工具管线的官方挂起模式是：`tools/pre-execute` waterfall 返回 `{kind:'ask'}` → tools registry 调 `ctx.approval.request()` → 触发 `approval/request` answerer waterfall，由 answerer 返回一个**悬挂的 Promise** 直到人/机决定。Web 模式全链路（host answerer → MuxFrame 推送 → ApprovalPanel → RPC 回流）已现成；ACP 自动化模式有 `session/request_permission` 往返；**SDK JSON-RPC 模式没有 approval 往返方法**（只能旁观审计事件），是移植"本体门控"时唯一需要自建的通路。本体门控插件本身只需实现一个 `tools/pre-execute` 监听器（判定高危写 → 返回 ask），其余全部复用。

## 1. dsh 现有 approval 机制盘点

**包**：`@deepseek-ai/dsh-user-approval`，目录 `packages\interaction\user-approval\`（interaction 平面总览见 `packages\interaction\README.md` 的表格：`user-approval/` → "Coordinates one-shot approval decisions"，ctx key `ctx.approval`）。

**服务**：`ApprovalService`（`packages\interaction\user-approval\src\index.ts`，类定义约 L192，`super(ctx, 'approval')`）。核心 API（同文件，及 `docs\subsystems\approval.md`）：
- `async request(req: ApprovalRequest): Promise<ApprovalOutcome>`（约 L257）
- `setPolicy(agent: Agent, policy: ApprovalPolicy): void`、`overrideOf(session): ApprovalPolicy | undefined`
- 模块级 `setApprovalPolicy(session, policy)`、`effectiveApprovalPolicy(events)`

**类型**（`packages\interaction\user-approval\src\types.ts` L29 + index.ts）：
- `ApprovalOutcome = 'allowed-once' | 'rejected' | 'cancelled' | 'unavailable'`（唯一放行值是 `allowed-once`，其余 fail-closed）
- `ApprovalRequest { agent, toolName, callId?, reason?, signal? }`（index.ts 约 L158–186；**故意不带工具参数**，UI 靠 `callId` 关联已流式展示的 tool call）
- `ApprovalPolicy = 'ask' | 'never'`（约 L96；`'never'` 在 dispatch 前确定性 `rejected`）

**事件**：
- `approval/request` — **waterfall**，answerer 链（index.ts L23–33；scope 过滤：agent-scoped 监听器只收自己 agent 的请求）
- Session 审计事件（log-only，不进模型上下文）：`approval/asked`、`approval/decided`（成对，`ApprovalRequestId` 关联）、`approval/policy`（index.ts L36–75）

**ask 的生产者（`tools/pre-execute` 监听者）先例**：`packages\hooks\hooks-claude-code\src\index.ts` L238–242（hook 决策 `'ask'` → 返回 `{kind:'ask', reason}`）、`packages\hooks\hooks-codex\src\index.ts` L225。

**直接消费者**：
- `packages\core\tools\src\index.ts` `serviceAsk()`（L1689–1728）— 管线的 ask 解析
- 沙箱升级：`packages\sandbox\sandbox\src\escalation.ts`（`approveEscalation`/`EscalationAsk`），被 tool-bash L203、tool-pwsh L211、tool-fs sandbox.ts L77 使用
- `packages\interaction\permission-presets\src\index.ts` L273：preset 切换调 `ctx.approval.setPolicy`。预设捆绑 `sandbox/mode`+`approval/policy`（README：`workspace-write`→`ask`，`danger-full-access`→`never`）

**已知限制**（user-approval README "Known Limitations"）：只有 one-shot（无 `allow-always`/授权记忆）；请求必须在 open turn 内；请求不携带工具参数；包本身不内置任何 answerer（headless 未组合时 → `unavailable` fail closed）。

## 2. pre-execute 挂起等待的官方模式

官方模式**不是**在 pre-execute 监听器里自己悬挂 Promise 等 UI，而是"**返回 ask 决策，把挂起交给 approval seam 的 answerer**"：

1. `tools/pre-execute` 是 async waterfall，签名 `(exec: ToolExecution, next) => Promise<PreToolDecision>`（`packages\core\tools\src\index.ts` L152）；`PreToolDecision = {kind:'allow'} | {kind:'deny';reason} | {kind:'ask';reason?}`（L584–591）。
2. registry 的 `prepareExecution()`（L1474–1485）：waterfall 返回 `ask` → `await this.serviceAsk(exec, gate)` → `ctx.get('approval').request({agent, toolName, callId, reason, signal})`（L1706）。
3. `ApprovalService.request()` 先 append `approval/asked` 审计，再 dispatch `approval/request` waterfall；**answerer 返回的未 resolve 的 Promise 就是挂起载体**。整个 tool call 在管线里悬停，agent loop 不动。
4. 结果映射（`serviceAsk`，L1714–1727）：`allowed-once`→allow 继续走 monotonic guards；`rejected`/`cancelled`/`unavailable`→deny（各带可区分的 reason 文本给模型）。
5. 取消：tool call 的 `exec.signal` abort → service 内 signal race → `'cancelled'`（user-approval index.ts `decide()`，迟到的 answerer 结果被丢弃）。

官方管线图佐证：`docs\tool-execution-pipeline.md` L38–41（`pre -->|ask| approval`，`approval -->|allowed-once| guards`，`approval -->|rejected, cancelled, unavailable| denied`）及 L60（"`ctx.approval` resolves asks before monotonic guards"）。

硬约束：`request()` 要求 open turn（`hasOpenTurn`，index.ts 约 L127；违反直接 throw）；组合中无 ApprovalService 时 registry 降级为 deny（L1693–1697）。

## 3. Web UI 通路

**host 侧 answerer**：`packages\host\apiproxy\src\api-proxy.ts` L1422 `ctx.on('approval/request', ...)`：
- 从 session events 反查本次请求的 `approvalId`（最新的、未 decided、未被其它 pending 认领、callId 匹配的 `approval/asked`，L1436–1459）
- 建 `PendingApproval{rpcId, sessionId, approvalId, toolName, callId?, reason?, resolve}` 存入 `pendingApprovals` Map（L679/L1131/L1474–1483）
- 向所有 mux 订阅队列推 `MuxFrame {type:'approval/requested', ...}`（帧定义 `packages\host\apiproxy\src\api\events.ts` L72；`requestedFrame()` L690–694）
- **断线恢复**：mux 重开时重放所有 still-pending requested 帧（同 rpcId，L3447）
- abort → settle `'cancelled'`；决议后广播 `{type:'approval/resolved', ...}`（L1467；events.ts L73）；网关 teardown 把所有 pending settle 成 `'cancelled'`（L1419–1421）

**浏览器侧**：
- `packages\client\runtime\src\client\sessions\session.ts` L488–497：收到 `approval/requested` 帧 → `mint(new PendingWait('approval', rpcId, sessionId, payload, m => this.api.respond(m)))`；收到 `approval/resolved` → settle 对应 pending
- `PendingWait`（`packages\client\runtime\src\client\sessions\pending.ts`）：`respond(result)` 把结果包进 `{type:'client-response', rpcId, result}` 信封回送（L78–82）
- UI 组件：`packages\client\ui-conversation\src\client\skeleton\ApprovalPanel.tsx` — composer 接管面板（"Waiting for approval" 条、`reason` 做 headline、经 `callId` 从已流式的 tool call 解析 command 展示、refuse/allow 按钮、一次性 latch）

**回流**：用户点击 → `PendingWait.respond()` → POST `/api/respond`（`RpcReceipt`）→ host `respond(message)`（api-proxy.ts L3696–3710）：按 rpcId 查 `pendingApprovals` → `approvalResponsePayloadSchema` 校验 `{sessionId, approvalId, outcome:'allowed-once'|'rejected'}`（`packages\host\apiproxy\src\api\approvals.ts` L17–21）→ `approval.resolve(outcome)` → answerer Promise resolve → 审计 `approval/decided` → 管线放行/拒绝。

## 4. JSON-RPC/headless 通路

**协议里没有 approval 往返**。证据：
- `packages\sdk\protocol\src\types.ts`：`HarnessSdkRequestMap` 只有 `initialize`、`session/prompt`、`shutdown`（约 L96–100）；`HarnessSdkNotificationMap` 只有 `session.event`、`session.status`、`subagent.started`、`subagent.finished`
- `packages\sdk\server\src\server.ts` `handleRequest()` L190–199：switch 三个 case，未知方法直接 throw
- 对 `packages\sdk` 全目录 grep `approval|approve`：无匹配

**headless 现状**：无 answerer → `unavailable` → deny；或部署配 `policy:'never'` 确定性拒绝。SDK 客户端能**旁观**审批审计（server.ts L73–76 无过滤转发所有 `session/event`）但没有回答通道。

**扩展点**：
- 传输层支持双向请求：`JsonRpcTransportPeer.request(method, params)` server→client 可用（`packages\sdk\protocol\src\transport.ts` 约 L34–50），当前 server 只用 `notify`
- 但 transport 实例是 `apply()` 的局部变量（`packages\sdk\server\src\index.ts` L61–86），不挂 ctx；且 `onRequest` 是单 handler 替换式——**无法从外部插件"外挂"新方法**，要加 approval 往返只能改/fork `sdk-jsonrpc-server`，或自建插件走独立通道
- **现成替代**：ACP 模式已有完整往返——`packages\acp\acp\src\index.ts` L215–230 `ctx.on('approval/request', ...)` → `conn.requestPermission({...options:[allow-once, reject-once]})`；协议方法 `session/request_permission`（`packages\acp\acp\README.md`）。注意它只答自己拥有的 agent，且**无 callId 的请求会 `next()` 委让**（L217）

## 5. 本体门控确认通路设计建议

**复用清单**：
1. `ctx.approval` seam 全套：`request()`、outcome 词汇、`approval/asked`/`decided` 审计、`ask`/`never` policy、signal 取消语义——零改动
2. 官方 ask 路径：本体门控插件 = 一个 `tools/pre-execute` waterfall 监听器，判定高危写后返回 `{kind:'ask', reason: <危险计划摘要文本>}`（模仿 hooks-claude-code L238–242）；`reason` 会原样出现在 Web 面板 headline 和审计事件里
3. Web 全链路（apiproxy answerer + MuxFrame + ApprovalPanel + `/api/respond` 回流 + 断线重放）——零改动
4. ACP 模式 `session/request_permission`——零改动
5. `permission-presets` 做会话级"总开关"（ask/never）

**自建清单**：
1. 本体门控 pre-execute 监听器本体（高危判定 + 计划摘要渲染进 `reason`）——核心新增
2. 富计划展示（若一段 `reason` 文本不够）：`ApprovalRequest` 不带参数负载，Web 面板靠 `callId` 关联 tool call args；若本体计划不在 tool args 里，需自定义 session 事件 + 前端组件，或把计划序列化进 `reason`
3. **SDK/headless 确认通路**（协议缺口）：四选一——(a) fork/扩展 `sdk-jsonrpc-server`，注册 answerer 并用 transport 的 server→client `request()` 加自定义方法做往返；(b) 独立插件 + 独立通道（socket/HTTP）；(c) 改用 ACP 传输（往返现成）；(d) 纯无人值守就接受 `never`/fail-closed 拒绝
4. 若需要"本次会话都允许"：outcome 只有 `allowed-once`，需自建 grant store 或用 preset 切 policy

**三模式通路图（文字版）**：
- **Web**：模型发高危 tool call → `tools/pre-execute` → 门控返回 `{kind:'ask', reason:危险计划}` → registry `serviceAsk` → `ctx.approval.request()`（append `approval/asked`）→ `approval/request` waterfall → apiproxy answerer 挂 `PendingApproval` 推 MuxFrame → 浏览器 `ApprovalPanel` 展示 → 用户点 allow/refuse → POST `/api/respond` → resolve → `approval/decided` + 广播 → `allowed-once`→放行 / `rejected`→deny 给模型。
- **SDK/JSON-RPC headless**：同上到 waterfall；现状无 answerer → `unavailable` → deny。自建后：自定义 answerer → server→client 自定义 JSON-RPC request → 客户端展示并决策 → response 回 outcome → 同 Web 后半程。
- **ACP**：同上到 waterfall → ACP bridge answerer（仅自有 agent、须有 callId）→ `session/request_permission` → 客户端应答 → outcome 映射 → 放行/拒绝。

## 风险清单

1. **open-turn 硬约束**：`approval.request()` 在 turn 外直接 throw——门控只能在工具调用生命周期内问，不能做"事前离线审批/事后补批"（README 明说 durable out-of-turn approval 是 deferred work）。
2. **单终端 answerer 约定**：README——"compose one terminal answerer per deployment"。apiproxy answerer 对所有 agent 生效；自建 SDK answerer 同时挂载会竞争，需按部署（bundle）互斥组合。
3. **`danger-full-access` preset 语义反直觉**：该 preset 把 policy 设为 `never`，`never` 是**自动拒绝**而非自动放行。本体门控自产的 ask 在该模式下会被静默拒绝——若期望"全开=不拦"，门控监听器需自行读取 policy/preset 决定返回 `allow` 而非 `ask`。
4. **无参数负载 + 无持久授权**：`ApprovalRequest` 不带 tool args；只有 `allowed-once`，批量高危操作会连环弹窗。
5. **挂起期健壮性**：自建 SDK answerer 必须复刻 apiproxy 三件事——abort→cancelled、断线重放 pending、teardown 全量 settle cancelled，否则 Promise 永挂、turn 卡死。
6. **审计关联是 answerer 的活**：`approvalId` 反查配对逻辑（并发 ask 下按 callId 对称配对）在 answerer 侧实现；自建需复刻。
7. **SDK 扩展只能侵入式**：`onRequest` 单 handler + transport 局部变量，没有官方"追加 JSON-RPC 方法"的插件式扩展点，fork 后自担与上游协议演进的合并成本。
