# T6 答案：预算插件 —— dsh token-meter 差距分析（状态：ANSWERED，2026-08-17）

> 调研子代理产出，待主对话裁决。dsh 根：`C:\Users\f50012361\deepseek-harness-master\deepseek-harness-master\`；旧项目根：`d:\本体Agent\bentiagent-副本\`。

## 一句话结论

**dsh 只有"计量"没有"策略"**：`ctx.tokenMeter`（`packages\llm\token-meter`）提供会话级累计 token 与上下文压力的精确回放折叠，但全仓**没有任何**预算超限阻断/降级插件，也**完全不算钱**（cost/price/USD 零命中）。旧项目 TokenBudget 的三级线 + model_fallback 降级链 + 费率核算是纯增量，需自建一个 `ontology-budget` 插件；计量层 100% 复用 `ctx.tokenMeter`，降级复用 `agent/request` waterfall 换 `LlmCallConfig`，错误重试复用现成 `@deepseek-ai/dsh-llm-retry`（勿重复造）。

---

## Q1 dsh token-meter：位置、口径、暴露面

**包位置**：`packages\llm\token-meter\`（`@deepseek-ai/dsh-token-meter`）。源码 10 个文件：`src\index.ts`（服务）、`types.ts`、`estimate.ts`（固定启发式：4 字符/token + 结构开销）、`surface-fold.ts`、`projection.ts`、`usage-projection.ts`、`breakdown-projection.ts` 等。

**服务**：单例 `ctx.tokenMeter`（`src\index.ts` L74 `class TokenMeter extends Service`，L81 `super(ctx, 'tokenMeter')`；declare module 合并 L68-71）。**零配置**——`TokenMeterConfig = Record<string, never>`（types.ts L12），任何键都抛错（index.ts L62-66 `validateConfigKeys`）。

**统计口径（三层并存）**：
1. **`measure(session, requestHeader?)`** —— **per-request 压力快照**：从持久日志回放（"Replay-aware"，README L5），返回 `TokenMeasurement{ totalTokens(请求+响应压力), surfaceTokens, baseline, nodes[] }`（types.ts L21-34）。provider usage 仅在"最新成功调用的 canonical envelope 与被测 envelope 一致"时复用，否则整体启发式重估（index.ts L104-108 JSDoc）。
2. **`tokenUsage` 投影** —— **per-session 累计**（预算插件的正确读数）：`{ uncachedInputTokens, outputTokens, cacheReadTokens, cacheWriteTokens }` 四桶不相交（projection.ts L13-17；reasoning 已含于 output 不重复累计 L10-11），键名 `'tokenUsage'`（usage-projection.ts L109）。README §Session projections："carries the **complete durable log's**" 四桶——即整会话累计；失败请求的 usage chunk 也计入，同 (turn,step) 的终值替换样本防双计。
3. **`contextPressure` / `contextBreakdown` 投影** —— 下一请求 prompt 占用预估（`pressureTokens`/`projectedTokens`/`contextWindow`，projection.ts L30-45）与构成拆分（system/tools/messages，L59-65）。README 明示这是 UI 参考值，"nothing in the harness makes decisions from it"。

**投影注册是可选子 fiber**：`ctx.inject(['sessionProjections'], …)` 注册三单元（index.ts L87-92）；组合里没有 projection seam 时只剩 measure 服务。**事件面**：token-meter 不 emit 任何自有事件，只被动消费 `session/event`（index.ts L96-98）惰性同步。seam 表确认：`ctx.tokenMeter` 唯一已知消费者是 `compaction-basic`（`docs\capability-seams.md` L416）。

**缓存命中口径（⚡T1 裁决输入的印证）**：三投影全部由日志中的 **usage chunk / assistant-message usage** 驱动（usage-projection.ts L75 `usageOf(event)`）。我们的 `llm/stream` 短路合成流不带 usage chunk → `tokenUsage` 累计**自然不计缓存命中**——与旧 TokenBudget"cache_hit_discount 打折计入"不同，dsh 口径下命中 = 0 token，**更干净且与实际计费一致**（命中根本没发请求）。预算文档须显式声明此口径。另注意：dsh 的 `TokenUsage` 四桶不相交（`packages\llm\llm\src\types.ts` L130-140、`docs\subsystems\llm-streaming.md` L246：DeepSeek 的 prompt_tokens 折叠缓存命中，适配器已减回），billed input = 三桶之和——旧项目"total - hit + hit×折扣"的算法在 dsh 里应改为 `uncachedInput×P1 + cacheRead×P2 + output×P3` 直接按桶计价，**不再需要 cache_hit_discount 近似**。

## Q2 dsh 有无"超限→阻断"策略插件？

**没有。** `packages\guard\` 组仅两个包：`repeat-tool-reminder`、`timeout-policy`（目录实测）。按目录名搜 `token|meter|budget|quota|limit|cost` 仅命中 `llm\token-meter`（其余为 node_modules 镜像）。llm-retry README "Known Limitations" 反证性明示："deployments **own** provider-specific cost and latency controls"——成本控制被 dsh 明确留给部署方。token-meter README 也明说占用率"not a billing record or **a gating input**"。

## Q3 model_fallback 降级链的挂点

dsh 把"错误恢复"与"配置切换"分在两个正交挂点，旧 `model_fallback.py` 的职责应**拆开**：

| 旧职责 | dsh 挂点 | 证据 |
|---|---|---|
| 瞬时错误重试（LLM_TIMEOUT/RATE_LIMIT/SERVER）| **复用 `@deepseek-ai/dsh-llm-retry`，不自建**。适配器声明 `retryPolicy`，默认 normal 模式重试 `EMPTY_RESPONSE/RATE_LIMIT/SERVER/TIMEOUT/TRANSPORT` 各 2 次 + 指数退避 | `packages\llm\llm\src\retry-policy.ts` L16-24 默认码表；`packages\llm\llm-retry\README.md` L7 |
| 换模型降级（预算触发 / 重试耗尽后切链） | **`agent/request` waterfall 返回替换的 `LlmCallConfig`**：`await next()` 拿机器会用的 config，返回替换值即切换，loop 落 `request/header` 快照 | `packages\core\agent\src\runtime-types.ts` L233-244 JSDoc "return a replacement to switch"；`LlmCallConfig{provider, model, reasoningEffort?, temperature?, maxTokens?, stop?}` 见 `packages\llm\llm\src\call-config.ts` L23-30 |
| 错误驱动的降级决策（should_fallback 语义） | **`agent/request-error` waterfall**：payload 带 `provider + failure(LlmFailure) + retryPolicy`，返回 `{kind:'retry'}` 即令 loop 关失败 turn、开重试 turn；配合在自身状态里标记"下次 `agent/request` 换下一链节点" | runtime-types.ts L246-260；`RequestErrorAction = { kind: 'retry' } \| undefined`（L58）；llm-streaming.md L210 两条错误路径归一为 `LlmFailure` |

**注意**：`llm/stream` **不是**降级挂点——它拿到的 `GenerateOptions` 已深冻结（T1 §3 已锁定），且 llm-retry 明示 "It does not wrap `ctx.llm.stream()`"（README L5）。**内建结论**：dsh adapter 层有内建**重试**（llm-retry + 适配器 retryPolicy），**没有内建跨模型切换**——换链是 `agent/request` 层的空白，正是预算插件要自建的部分。旧 `should_fallback` 的错误码分类（`core\runtime\model_fallback.py` L52-64：五类可降级 + LLM_AUTH 仅当剩余链的 key/url 不同）翻译为对 `LlmFailure.code`（llm-streaming.md L189-198，含 `providerRetryAfterMs`）的判断。

## Q4 dsh telemetry 算钱吗？

**不算。** 全 packages src/README 搜 `costUsd|price|pricing|USD|per_1k|dollar` 零命中；docs 全文同样零命中。`ctx.sessionTelemetry`（`packages\session\session-telemetry` + `-otel` 后端）只做会话记录捕获/脱敏/导出 OTel（`docs\capability-seams.md` L425），无计价字段。旧项目三费率（`config\llm.yaml` L18-20：prompt ¥0.001/1k、cache-hit ¥0.00002/1k、completion ¥0.002/1k）在 dsh 无对应物——**费率表与算钱逻辑整体自建**，且 dsh 的四桶口径让算钱比旧项目更精确（见 Q1 末）。

## Q5 差距对照表与插件职责边界

### 差距对照

| 能力 | dsh 已有 | 旧项目有 | Ontology_deep 需自建 |
|---|---|---|---|
| per-session token 累计 | ✅ `tokenUsage` 投影（四桶，回放精确） | ✅ `TokenBudget.total_tokens`（估算兜底） | ❌ 直接读投影/measure |
| usage 缺失时估算 | ✅ 固定启发式（estimate.ts，自动兜底） | ✅ `estimate_tokens_from_text`（budget.py L84-91） | ❌ 复用 |
| 缓存计费折扣 | ✅ 四桶天然分离 cacheRead | ⚠️ cache_hit_discount 近似（budget.py L26-30） | ❌ 按桶计价取代折扣 |
| 三级线 soft/hard/max | ❌ | ✅ budget.py L44-56 | ✅ **核心自建** |
| 超限阻断下一请求 | ❌（无 guard 包） | ✅ `blocked` 状态 | ✅ 自建（pre-step reject） |
| 预算触发换模型 | ❌ | ✅ `downgraded` → fallback_model | ✅ 自建（agent/request） |
| 错误重试（瞬时） | ✅ llm-retry + retryPolicy | ⚠️ 混在 model_fallback | ❌ 复用 llm-retry |
| 错误驱动跨模型切链 | ❌ | ✅ should_fallback + 链 | ✅ 自建（request-error + request 配合） |
| 费率/算钱 | ❌（零命中） | ✅ observability 三费率 | ✅ 自建（费率表进插件 config） |
| 预算状态持久化 | ✅ 无需——投影从日志回放，天然随 session 恢复 | ⚠️ to_meta 手动存取 | ❌ 免掉 |

### 插件最小职责边界（`ontology-budget`，按 T3 规范）

**复用**：`inject = ['tokenMeter']`；读数 = `tokenUsage` 投影（或每次 `agent/request` 时 `ctx.tokenMeter.measure()`）；估算兜底、持久化、重试全部白吃。
**自建**（全部 <200 行量级）：
1. **config（schemastery）**：`{ softLimit, hardLimit, maxLimit, fallbackChain: LlmCallConfig[], rates: {inputPer1k, cacheReadPer1k, outputPer1k} }`。
2. **三级线挂点**：
   - **soft（警告）→ `agent/pre-step`**：调 `next()` 放行，同时 emit 自定义 session event `ontology/budget-warning`（declaration-merge `SessionEventMap`，`ignorable: true`，供 UI 横幅；每会话一次）。不可注入 assistant/message（T1 封死）。
   - **hard（降级）→ `agent/request`**：`const cfg = await next()`；累计超 hard 时返回 `{...cfg, ...fallbackChain[i]}` 换低价模型——loop 自动落 `request/header`，日志可审计。
   - **max（熔断）→ `agent/pre-step`**：返回 `{kind:'reject'}`，turn 以 `turn/end {kind:'blocked'}` 关闭（T1 已验证语义），同时 emit `ontology/budget-exceeded` 事件说明原因。
3. **算钱**：读 `tokenUsage` 四桶 × 费率表 → `costEstimate`，随 warning/exceeded 事件外发；如需导出走 `ctx.sessionTelemetry`。
4. **错误切链（可选二期）**：`agent/request-error` 监听器移植 should_fallback 码表；与 llm-retry 组合时注意 waterfall 注册顺序（llm-retry README "Recovery policies compose by waterfall order"）。

### 口径声明（写进插件 README）

- 语义/计划缓存命中 = 合成流无 usage = **计 0 token**（期望行为，T1 裁决输入）。
- compaction/session-title 辅助调用照常产生 usage 计入累计（llm-retry 之外它们直调 `ctx.llm.stream()`，README `projectedTokens` 段印证 compaction 不 append usage 但其请求本身计费）——旧项目预算同样不区分，保持一致。
- `contextPressure/projectedTokens` 只用于 UI 占用率展示，**不做 gating 输入**（遵循 token-meter README 的设计意图；gating 只认 `tokenUsage` 累计）。

## 开放问题（留主对话/后续卡）

1. hard 降级后是否要"回升"（累计是会话单调的，降级永不恢复）？旧项目同样不恢复，建议保持。
2. `fallbackChain` 与 llm-retry 的 `always` 模式并存时的优先序需要一条集成测试锁定（waterfall 注册顺序敏感）。
3. subagent 子会话的预算是独立会话累计还是并入父会话？（`packages\subagent\` 未在本卡范围内查证。）

## 证据索引

| 事实 | 出处 |
|---|---|
| token-meter 包与服务名 | `packages\llm\token-meter\src\index.ts` L74-81（`super(ctx,'tokenMeter')`）、L68-71 declare module |
| 零配置、任意键抛错 | 同上 L62-66、`src\types.ts` L12 |
| measure() 语义/usage 复用条件 | `src\index.ts` L100-118 JSDoc、README §Measurement contract |
| tokenUsage 四桶累计、防双计 | `src\projection.ts` L13-17、`src\usage-projection.ts` L107-109、README §Session projections |
| contextPressure/projectedTokens/breakdown | `src\projection.ts` L30-65、README 同节 |
| 投影可选注册、session/event 惰性同步 | `src\index.ts` L87-98 |
| 唯一消费者 compaction-basic | `docs\capability-seams.md` L416 |
| guard 组无预算包 | `packages\guard\` 目录实测（repeat-tool-reminder、timeout-policy） |
| 成本控制留给部署方 | `packages\llm\llm-retry\README.md` Known Limitations |
| agent/request 换 config | `packages\core\agent\src\runtime-types.ts` L233-244 |
| agent/request-error 签名与 RequestErrorAction | 同上 L246-260、L58 |
| LlmCallConfig 字段 | `packages\llm\llm\src\call-config.ts` L23-30 |
| retryPolicy 默认码表/退避 | `packages\llm\llm\src\retry-policy.ts` L14-24 |
| TokenUsage 四桶不相交、DeepSeek 减回缓存 | `packages\llm\llm\src\types.ts` L130-140、`docs\subsystems\llm-streaming.md` L244-262 |
| usage chunk 时序（finish 前） | `docs\subsystems\llm-streaming.md` L164、L208 |
| dsh 全仓无 cost/price/USD | packages src+README、docs 全文检索零命中（2026-08-17 实测） |
| 旧三级线/折扣/估算 | `core\runtime\budget.py` L19-30、L44-56、L63-75、L84-91 |
| 旧降级链/should_fallback | `core\runtime\model_fallback.py` L33-47、L52-64 |
| 旧配置：三级线值/费率 | `config\llm.yaml` L56-65（budget）、L17-20（observability 费率） |
