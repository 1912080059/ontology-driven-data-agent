# T1 证据预核验（机器生成，2026-08-17 18:38）

来源：`answers/T1-llm-stream-shortcircuit.md`

引用共 19 条，问题 0 条。全部通过存在性+行号范围检查。

> 注意：本脚本只验证文件存在与行号在范围内，并给出行内容快照；
> **行内容是否支撑论断，仍需主对话人工判断。**

- ✔ [dsh] `packages/core/agent/src/runtime-types.ts`
  L231: 'agent/pre-step'(this: Scoped<Agent>, payload: { agent: Agent; messages: UserMessage[]; turn: number; step: number; signal: AbortSignal }, next: () => Promise<P
- ✔ [dsh] `packages/core/agent-loop/src/agent.ts`
  L225: private async preStep(target: InboxTarget, position: { turn: number; step: number }): Promise<PreparedStep> {
  L226: /* v8 ignore next -- private callers establish the running phase before proposing a step */
  L227: if (this.phase.kind !== 'running') throw new Error(`agent "${this.id}": pre-step outside running phase`)
- ✔ [dsh] `packages/core/agent-loop/tests/interception.spec.ts` 存在（无行号引用）
- ✔ [dsh] `packages/core/session/src/index.ts`
  L425: export class Session {
- ✔ [dsh] `packages/core/session/src/types.ts`
  L340: * messages and are eligible to appear on the ordered surface. Only these
  L341: * event types may carry {@link SurfaceOp} and {@link SessionEvent.sourceEventSeqs}.
  L342: */
- ✔ [dsh] `packages/llm/llm/src/message.ts`
  L206: export function createAssistantMessage(
- ✔ [dsh] `packages/core/agent-loop/src/invariant.ts`
  L19: const install: InvariantInstaller = Object.assign((ctx: Context, fail: InvariantFailure) => {
  L20: // Prepend prevents a short-circuiting replay listener from silencing the check.
  L21: ctx.on('llm/stream', (options: GenerateOptions, next) => {
- ✔ [dsh] `packages/core/session/src/invariant.ts` 存在（无行号引用）
- ✔ [dsh] `packages/client/connection/src/client/fixture.ts`
  L406: push({ type: 'assistant/message', surfaceOp: 'append', data: { turn, step: 0, message: assistantMessage(blocks) } })
  L906: case 'assistant/message': {
- ✔ [dsh] `packages/compaction/compaction-basic/src/index.ts`
  L147: ctx.on('agent/pre-step', async (
- ✔ [dsh] `packages/llm/llm/src/index.ts`
  L64: 'llm/stream'(this: LlmRuntime, options: GenerateOptions, next: () => AsyncIterable<StreamChunk>): AsyncIterable<StreamChunk>
- ✔ [dsh] `packages/test-support/llm-replay/src/index.ts`
  L751: : ctx.on('llm/stream', (options: GenerateOptions, _next) => replay(options))
- ✔ [dsh] `packages/llm/llm/src/invariant.ts`
  L36: async function* validateStream(
  L37: source: AsyncIterable<StreamChunk>,
  L38: fail: InvariantFailure,
- ✔ [dsh] `packages/llm/llm/src/types.ts`
  L291: export type StreamChunk =
  L292: | { type: 'block-start'; index: number; blockType: ContentBlockType }
  L293: | { type: 'text-delta'; index: number; text: string }
  L116: export interface FinishReasonMap {
  L117: 'stop': { kind: 'stop' }
  L118: 'tool-calls': { kind: 'tool-calls' }
- ✔ [dsh] `docs/architecture.md`
  L63: ## Turn flow
  L64: 
  L65: A **step** is one model request plus the tools it calls. A **turn** is zero or more steps: it opens before its first input is claimed and closes once nothing is
- ✔ [dsh] `packages/acp/acp/src/codec.ts`
  L15: switch (reason.kind) {
  L16: case 'completed':
  L17: return 'end_turn'
- ✔ [dsh] `packages/core/session/src/invariant.ts`
  L85: fail(`turn/end ${event.data.turn} does not match open turn ${trace.openTurn}`)
  L86: }
  L87: if (trace.openStep !== null) {
- ✔ [dsh] `packages/llm/llm/src/invariant.ts`
  L83: if (!finished) fail('LLM stream ended without a terminal finish chunk')
- ✔ [dsh] `packages/context/time-context/src/index.ts`
  L170: ctx.on('agent/pre-step', async (
