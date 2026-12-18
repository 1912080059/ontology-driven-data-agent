# T2 证据预核验（机器生成，2026-08-17 18:38）

来源：`answers/T2-approval-pathways.md`

引用共 23 条，问题 3 条。**存在问题引用，裁决时优先人工复核 ❌/⚠ 项。**

> 注意：本脚本只验证文件存在与行号在范围内，并给出行内容快照；
> **行内容是否支撑论断，仍需主对话人工判断。**

- ✔ [dsh] `packages\interaction\README.md` 存在（无行号引用）
- ✔ [dsh] `packages\interaction\user-approval\src\index.ts`
  L192: export class ApprovalService extends Service {
- ✔ [dsh] `docs\subsystems\approval.md` 存在（无行号引用）
- ✔ [dsh] `packages\interaction\user-approval\src\types.ts`
  L29: export type ApprovalOutcome = 'allowed-once' | 'rejected' | 'cancelled' | 'unavailable'
- ✔ [dsh] `packages\hooks\hooks-claude-code\src\index.ts`
  L238: ctx.on('tools/pre-execute', async (exec, next): Promise<PreToolDecision> => {
  L239: const turn = lastTurn(exec.agent)
  L240: const merged = await runPoint('PreToolUse', exec.name, preToolPayload(ctx, exec), { ...exec.agent ? { agent: exec.agent } : {}, turn, signal: exec.signal })
- ✔ [dsh] `packages\hooks\hooks-codex\src\index.ts`
  L225: ctx.on('tools/pre-execute', async (exec, next): Promise<PreToolDecision> => {
- ✔ [dsh] `packages\core\tools\src\index.ts`
  L1689: private async serviceAsk(
  L1690: exec: ToolExecution,
  L1691: ask: Extract<PreToolDecision, { kind: 'ask' }>,
- ⚠ [dsh] `packages\sandbox\sandbox\src\escalation.ts`
  L203: !! 超出文件行数（共 189 行）——引用可疑
- ✔ [dsh] `packages\interaction\permission-presets\src\index.ts`
  L273: this.apply(agent.session, name, (policy) =>{  this.ctx.approval.setPolicy(agent, policy) })
- ✔ [dsh] `packages\core\tools\src\index.ts`
  L152: 'tools/pre-execute'(this: Scoped<ToolRuntime>, exec: ToolExecution, next: () => Promise<PreToolDecision>): Promise<PreToolDecision>
- ✔ [dsh] `docs\tool-execution-pipeline.md`
  L38: pre -->|ask| approval
  L39: approval -->|allowed-once| guards
  L40: approval -->|rejected, cancelled, unavailable| denied
- ✔ [dsh] `packages\host\apiproxy\src\api-proxy.ts`
  L1422: ctx.on('approval/request', (req, next) => {
- ⚠ [dsh] `packages\host\apiproxy\src\api\events.ts`
  L72: | { type: 'approval/requested'; sessionId: SessionId; approvalId: ApprovalRequestId; toolName: string; callId?: CallId; reason?: string }
  L690: !! 超出文件行数（共 155 行）——引用可疑
  L691: !! 超出文件行数（共 155 行）——引用可疑
  L692: !! 超出文件行数（共 155 行）——引用可疑
- ✔ [dsh] `packages\client\runtime\src\client\sessions\session.ts`
  L488: const { type: _type, sessionId: _sid, ...payload } = frame
  L489: this.mint(new PendingWait('approval', rpcId, this.sessionId, payload, m => this.api.respond(m)))
  L490: this.notifier.markDirty()
- ✔ [dsh] `packages\client\runtime\src\client\sessions\pending.ts` 存在（无行号引用）
- ✔ [dsh] `packages\client\ui-conversation\src\client\skeleton\ApprovalPanel.tsx` 存在（无行号引用）
- ✔ [dsh] `packages\host\apiproxy\src\api\approvals.ts`
  L17: export interface ApprovalResponsePayload {
  L18: sessionId: SessionId
  L19: approvalId: ApprovalRequestId
- ✔ [dsh] `packages\sdk\protocol\src\types.ts` 存在（无行号引用）
- ✔ [dsh] `packages\sdk\server\src\server.ts`
  L190: async handleRequest(method: string, params: Record<string, unknown> | undefined): Promise<unknown> {
  L191: switch (method) {
  L192: case 'initialize':
- ✔ [dsh] `packages\sdk\protocol\src\transport.ts`
  L34: export interface JsonRpcTransportPeer {
  L35: /**
  L36: * Send a request and await its response.
- ✔ [dsh] `packages\sdk\server\src\index.ts`
  L61: maxTokensAsSuccess: resolvedConfig.maxTokensAsSuccess,
  L62: })
  L63: 
- ✔ [dsh] `packages\acp\acp\src\index.ts`
  L215: ctx.on('approval/request', (request, next) => {
  L216: const record = ownedRecord(request.agent)
  L217: if (record === undefined || request.callId === undefined) return next()
- ⚠ [dsh] `packages\acp\acp\README.md`
  L217: !! 超出文件行数（共 81 行）——引用可疑
