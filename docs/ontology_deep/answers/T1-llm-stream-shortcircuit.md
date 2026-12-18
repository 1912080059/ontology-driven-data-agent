# T1 答案：agent/pre-step 短路 spike（状态：ACCEPTED，2026-08-17）

> 由调研子代理产出，主对话裁决通过。证据均为 dsh 源码文件+行号。

## 结论

**可行，但推荐挂点不是 agent/pre-step 本体，而是 `llm/stream` waterfall 短路（不调 `next()`、yield 合成 chunk 流）。** dsh 对"绕过真实模型直接给答案"有官方生产级先例（test-support 的 llm-replay 正是这样做的），且该路径下 turn/step/user/assistant 全部 session event 由 AgentLoop 自动、合法地落日志，UI 渲染与重放零特判。纯 pre-step 短路（reject 或 enter([])）只能"不花一次模型调用地关掉 turn"，**自身没有输出答案的通道**；若坚持在 pre-step 内手工 append 合成 assistant/message，API 上可行（`Session.append` 是公开 API）但必须自己补齐 step 括号以通过 session-invariant，且无任何生产插件先例。

## 1. pre-step 签名与语义

**Waterfall 签名**（packages/core/agent/src/runtime-types.ts:231，`declare module '@deepseek-ai/cordis'` 的 `Events` 接口内）：

```ts
'agent/pre-step'(this: Scoped<Agent>,
  payload: { agent: Agent; messages: UserMessage[]; turn: number; step: number; signal: AbortSignal },
  next: () => Promise<PreStepDecision>): Promise<PreStepDecision>
```

`PreStepDecision`（同文件 :53）：`{ kind: 'reject' } | { kind: 'enter'; messages: UserMessage[] }`。

**dispatch 与默认 tail**（packages/core/agent-loop/src/agent.ts，`ReactLoopAgent.preStep()` :225-244）：loop 先 `inbox.claim` 出本步消息、`systemPrompt.assemble` 完成 prompt 组装，**然后**才 dispatch waterfall；`next()` 的默认实现返回 `{ kind: 'enter', messages: claimed(+runtimeContext) }`。即 listener 拿到的 `messages` 是已从 inbox 认领的深冻结 `UserMessage[]`，可整体替换（返回自己的 enter）或原样放行（调 `next()`）。

**reject 的精确语义**（agent.ts `turn()` :246-320）：`decision.kind === 'reject'` → `turnEnds = { kind: 'blocked' }`（:268）→ 直接 `return false`，finally 中 `session.append('turn/end', { turn, reason })`（:319）。测试证据（packages/core/agent-loop/tests/interception.spec.ts，"reject closes the claimed prompt turn without a step or model call" :238-255）：日志仅 `turn/start → turn/end(blocked)`，**没有 user/message、没有 step/start、模型 0 次调用**；被认领的用户消息就地蒸发（runtime-types.ts `'agent/inbox/claimed'` 的文档注释明确说 "it is neither discarded nor re-emitted as a user/message"）。

**enter([]) 首步的精确语义**（agent.ts :273-277）：`phase.step === 0 && decision.messages.length === 0` → `turnEnds = { kind: 'completed' }`，同样无 step 关 turn——这正是 architecture.md:88 "a rejected or empty first claim still closes a durable turn that spent no step" 的两个分支；区别是 turn/end reason 为 `completed`（比 `blocked` 语义更干净）。

**enter(messages) 的精确语义**（agent.ts :279-285）：loop `append('step/start')` 后把 decision.messages **逐条** `append('user/message', message, { surfaceOp: 'append' })` 再发请求——重写的消息就是落日志、进模型的消息。

## 2. 合成 assistant/message 的官方途径

- **官方 API 存在**：`Session.append`（packages/core/session/src/index.ts，`class Session` :425，`append<T extends SessionEventType>()` :604）是公开方法，pre-step payload 里 `agent.session` 可直接调用；`assistant/message` 是 `SurfaceEventType`（packages/core/session/src/types.ts :340-343），append 时必须携带 `SurfaceIntent`（`surfaceOp: 'append'`），`sourceEventSeqs` 可缺省。消息体用 `createAssistantMessage`（packages/llm/llm/src/message.ts :206）构造，`source` 必填 `provider/model`。
- **进派生历史无障碍**：`deriveMessages()`（session/index.ts :726）只按 surface 节点投影，合成事件一旦 append 即进入后续所有请求的历史，且自动满足 "model-visible means logged" 断言（packages/core/agent-loop/src/invariant.ts :19-56：挂 `llm/stream` global+prepend，校验 `options.messages` 与 `session.deriveMessages()` JSON 全等）。
- **但有硬约束**：session-invariant（packages/core/session/src/invariant.ts，`validateEvent`）要求 `assistant/message` 必须 `requireOpenStep`（:117-120，命中当前 open turn+step），`step/start` 必须在 open turn 内且编号等于 nextStep（:95-106），`turn/end` 时 openStep 必须已闭合（:85-93）。即在 pre-step 里合成，必须自己补一对 `step/start`/`step/end` 括号包住 `user/message` + `assistant/message`。`user/message` 本身无位置约束（:145 `case 'user/message': break`）。
- **先例情况**：生产代码中 append `assistant/message` 的只有 AgentLoop 自己（agent-loop/src/agent.ts :381-390）；全仓搜索无任何插件在 loop 外这么做。客户端测试 fixture 有直接合成 `assistant/message`（无 chunk）供 UI 渲染的用法（packages/client/connection/src/client/fixture.ts :406、:906 `case 'assistant/message'`），证明 UI 投影不依赖 assistant/chunk 存在。plugin 在 pre-step 内写 session log 的官方先例是 compaction-basic（packages/compaction/compaction-basic/src/index.ts :147 起，pre-step listener 内执行 compaction 写 surface replace 事件后 `return next()`）。

## 3. 备选挂点评估（agent/request 伪流）

**`agent/request` 本身做不到**：其 waterfall 签名（runtime-types.ts :244）的 `next(): Promise<LlmCallConfig>` 只承载调用配置（provider/model/采样参数），文档明说 "this waterfall cannot mutate messages"——没有任何返回流的通道。

**正确的伪流挂点是 `llm/stream`**（packages/llm/llm/src/index.ts :64）：

```ts
'llm/stream'(this: LlmRuntime, options: GenerateOptions, next: () => AsyncIterable<StreamChunk>): AsyncIterable<StreamChunk>
```

文档原文："call `next()` to reach the resolved adapter's stream, **or yield your own chunks to short-circuit**"。dispatch 点在 `LlmRuntime.streamWithRegistration`（同文件 :917-927）。

**官方先例（test-support）**：
- **llm-replay**（packages/test-support/llm-replay/src/index.ts :751）：`ctx.on('llm/stream', (options, _next) => replay(options))` —— catch-all、不调 `next()`，从录制的 `assistant/chunk` 重放整条流；`replayEntry`（:648-685）演示了合成 chunk 流的完整写法（含 throw/hang 变体）。它还有备选形态：注册 `ReplayAdapter` 到 `ctx.llm.registerAdapter`（:750）。
- **llm-mock-server**（packages/test-support/llm-mock-server/）与 agent-loop 测试用的 `MockAdapter`（interception.spec.ts 等）为 adapter 级 stub 先例。

**合成流必须遵守流语法**（packages/llm/llm/src/invariant.ts `validateStream` :36-88，global+prepend 包裹每条流）：block-start/delta/block-end 按 index 配对、usage 至多一次且在 finish 前、必须以终结 `finish` 收尾。最小合法序列（`StreamChunk` 定义见 packages/llm/llm/src/types.ts :291-303；`FinishReason` :116-125）：

```
{ type: 'block-start', index: 0, blockType: 'text' }
{ type: 'text-delta',  index: 0, text: '<缓存答案>' }
{ type: 'block-end',   index: 0, block: { type: 'text', text: '<缓存答案>' } }
{ type: 'finish',      reason: { kind: 'stop' } }
```

**兼容性**：agent-loop-invariant 与 llm-invariant 都是 prepend listener，先校验后 `next()` 进入我们的短路 listener，互不冲突；`GenerateOptions` 携带 `messages`（types.ts :331）与 `sessionId`（:349），足够做缓存 key 匹配。

## 4. 推荐方案：挂点 + 事件序列

**推荐：`llm/stream` waterfall 短路（llm-replay 模式）**。用 `agent.ctx.on('llm/stream', ...)`（agent 作用域注册，见 runtime-types.ts `Agent.ctx` 文档）或全局注册按 `options.sessionId` 过滤；命中缓存 → 不调 `next()`，yield 上述最小 chunk 序列；未命中 → `return next()`。

缓存命中时的完整 session event 序列（**全部由 AgentLoop 自动 emit**，见 agent.ts :255/:279/:283/:349/:382/:292/:319 与 docs/architecture.md:63-81 Turn flow 图）：

```
turn/start → step/start → user/message(surfaceOp:append)
→ request/header(initial|change，首个请求时) → request/context(首次)
→ assistant/chunk × N → assistant/message(surfaceOp:append, sourceEventSeqs=chunk seqs)
→ step/end → turn/end{kind:'completed'}
```

该序列与真实模型回答逐字节同构：UI 流式渲染、`deriveMessages()` 重建、fork/resume/重放、ACP `end_turn`（packages/acp/acp/src/codec.ts :15-34）全部免费获得。

**备选（仅当要求连 prompt assembly/请求构建也跳过时）**：pre-step 内手工合成——listener 中依次 `session.append('step/start',{turn,step})` → `append('user/message', claimed[i], {surfaceOp:'append'})` → `append('assistant/message',{turn,step,message},{surfaceOp:'append'})` → `append('step/end',{turn,step})`，然后 `return { kind: 'enter', messages: [] }`（首步走 completed 关 turn，agent.ts :273-277；不要用 reject，那会落 `blocked`）。事件序列：`turn/start → step/start → user/message → assistant/message → step/end → turn/end{completed}`——通过 session-invariant 全部检查，但无先例、无 assistant/chunk。注意：pre-step dispatch 前 system prompt 已 assemble（agent.ts :229-232），此方案省不掉那次组装，只省 LLM 调用与请求构建。

## 风险清单

1. **pre-step reject 会吞掉用户消息**：reject 路径不落 `user/message`（interception.spec.ts :238-255 断言 `log.some(e => e.type === 'user/message')` 为 false）——缓存命中若走 reject，用户输入从日志消失，UI/重放都看不到这次提问。必须自行 append 或改用 enter([])。
2. **手工合成必须自管 step 括号**：session-invariant 要求 assistant/message 在 open step 内、turn/end 前 step 必须闭合（packages/core/session/src/invariant.ts :85-120）；漏一条 step/end 即 invariant fail。llm/stream 方案无此风险。
3. **合成流必须以 finish 终结且语法合法**：llm-invariant `validateStream`（packages/llm/llm/src/invariant.ts :83 "LLM stream ended without a terminal finish chunk"）global 装载时会打爆不合法伪流。
4. **provenance 语义**：llm/stream 短路下 loop 用 `request.provider/request.model` 标注合成消息来源（agent.ts :376-380 `createAssistantMessage source`）——缓存答案会被标成该模型产出；如需区分"缓存命中"，须另加自有 session event（`SessionEventMap` merge 扩展 + `ignorable: true`，types.ts :425-435）或在内容里标记。
5. **enter([]) 的 completed 短路仅限首步**：`phase.step === 0` 分支（agent.ts :274）只在 turn 第一个 proposed step 生效；tool 循环中段 enter([]) 走的是 `turnEnds && messages.length===0` 的 break（:271），依赖上一步的 stepEnd。缓存场景恰为首步，但实现时要防误用。
6. **`agent/pre-step` waterfall 不调 `next()` 的连带效应**：短路会跳过排在后面的 pre-step listener（time-context、agent-instructions、compaction pressure 等都挂在此，见 packages/context/time-context/src/index.ts :170、packages/compaction/compaction-basic/src/index.ts :147）；llm/stream 方案保留整条 pre-step 链，行为最接近真实请求。
7. **无 usage 记账**：伪流不 yield usage 时 `assistant/message` 不带 `usage` 字段（types.ts :268-274 注明可缺席，合法），但 token-meter/成本统计会当作零消耗——需产品侧确认可接受。
