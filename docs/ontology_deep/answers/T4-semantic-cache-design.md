# T4 答案：语义缓存插件设计（状态：ANSWERED，2026-08-17）

> 由调研子代理产出，遵守 T1（llm/stream 短路）与 T3（插件规范）已裁决结论。禁写应用代码，本文仅设计。

## 0. 总体结构（先给结论）

**三个插件 + 一个共享服务**，而不是一个大插件：

| 组件 | 形态 | 职责 |
|---|---|---|
| `ontology-embedding` | Service 插件，提供 `ctx.ontologyEmbedding` | dashscope OpenAI 兼容 HTTP embedding 客户端，超时/失败返回 `undefined`（降级信号） |
| `semantic-cache` | Service 插件，提供 `ctx.semanticCache` | 纯存储与匹配逻辑（Map+TTL、余弦、双阈值、意图门控、写后失效），**不挂 llm/stream** |
| `plan-cache` | Service 插件，提供 `ctx.planCache`（T4 只定边界，不展开设计） | 计划模板存取与多重校验 |
| `ontology-cache-shortcircuit` | 函数插件（薄壳） | **唯一**的 `llm/stream` listener + `tools/result` 写后失效 listener，按固定顺序咨询 planCache → semanticCache |

拆分理由：dsh waterfall listener 的执行顺序由注册顺序决定，而插件加载顺序由 inject 依赖驱动、**非 cordis.yml 列表顺序**（answers/T3「列表顺序不决定加载序」）。若语义缓存与计划缓存各自挂 `llm/stream`，两者短路优先级不可控。收拢为单一 listener 后优先级成为代码内确定逻辑：计划缓存（能重放工具链）优先于语义缓存（只能回放终答文本）。

---

## 1. Q1 缓存键与作用域：session id 从哪拿、fork 是否共享

**取处（已确认源码）**：
- `llm/stream` listener 收到的 `options: GenerateOptions` 携带 `sessionId?: Branded<'SessionId'>` —— `dsh packages\llm\llm\src\types.ts:349`（JSDoc：*"Session identity stamped by the loop for request routing"*）；`purpose?: 'compaction' | 'session-title'` 在同文件 `:355`。
- 工具侧（写后失效）：`ToolExecution.agent?: Agent`（`packages\core\tools\src\index.ts:325/:361`），`Agent.id: SessionId` 与 `agent.session` 共享同一身份（`packages\core\agent\src\runtime-types.ts:66-70`）。两个挂点拿到的是同一个 SessionId，键空间天然一致。

**缓存键**：`sessionId` 为一级分区键（对应旧 `_entries_by_session`，`core/storage/cache.py:73`）；条目内保留旧的两个签名字段做正交失效——`config_signature`（provider+model，替代旧 `_cfg_signature`）与 `ontology_signature`（本体内容 hash，旧实现是 system prompt 的 sha256 前 16 位，`core/agent/cache.py:63-65`；新实现建议改从 `ctx.ontology` 取版本 hash，T7 已定 ctx.ontology 含失效通知）。

**fork 是否共享：不共享（建议）**。`SessionRuntime.fork(source, boundary?, childSessionId?)` 给子会话独立的 `SessionId`（`packages\core\session\src\index.ts:1081`），以 sessionId 分区的缓存对 fork 子会话自然为空。这是**安全默认**：fork 常用于"从某点分叉试另一条路"，父会话 fork 点之后的写操作已使其缓存不可信，共享会把失效边界搅浑。若日后想优化冷启动，可在 `agent/session-start`（`runtime-types.ts:217`，source 含 resume/clear/compact）时按 fork 边界复制父条目——列入开放问题，首版不做。

---

## 2. Q2 存储选型：dsh storage 抽象 vs 进程内 Map vs ioredis

**dsh packages/storage 提供什么**（已读全部 README + backend.ts）：
- `ctx.storage`（`@deepseek-ai/dsh-storage`）：命名 backend 注册表 + 数据形态挂载，hub 自身零 IO；当前**唯一数据形态是 `kv`**（`packages\storage\storage\README.md` "kv is the only data shape"）。
- `KvFacet/KvUnit` 契约（`packages\storage\storage\src\backend.ts:30-115`）：`open(descriptor) → loadAll()/putRecord(table,key,value)/deleteRecord/setGlobal`，value 是 opaque JSON，**每次写单条记录、原子且落盘后才 resolve**。
- backend 实现：`storage-json`（JSON 文件）、`storage-sqlite`（SQLite）。
- `ctx.storageDomain`（`@deepseek-ai/dsh-storage-domain`）：zod schema 校验的领域记录层，**权威态在内存、读同步、写串行落盘后 emit `domain/changed`**（`packages\storage\storage-domain\README.md`）。

**能否承载 "embedding 向量 + TTL"**：技术上能（向量就是 JSON 数组，float64 数组 1536 维 ≈ 30KB/条文本形态），但**没有 TTL 概念**——backend 契约只有 put/delete/loadAll，过期得调用方自己扫；且每次 put 都强制落盘，对"会话级、30 分钟 TTL、上限 200 条"的易失缓存是纯开销。

**建议：进程内 Map（首版），不引 ioredis，也不落 dsh storage**。理由：
1. 旧缓存本就是进程内字典 + 锁（`core/storage/cache.py:73-74`），语义为 session-scoped 易失数据，进程死了缓存跟着死是可接受的（旧 plan_cache 注释也写明"无 Redis 时进程内降级"，`config/llm.yaml` plan_cache 段）。
2. dsh 运行时是单进程 Cordis 树，TS 单线程连旧实现的 `threading.Lock` 都不需要了。
3. ioredis 只在"多 host 进程共享缓存"时才有收益，那是部署形态问题（见开放问题），首版引入只增加故障面。
4. 实现规范：Map 建在 `ctx.effect(() => { const m = new Map(); return () => m.clear() })` 内，unload 自动清（T3 effect 纪律）。TTL 用惰性过期（读时过滤，旧 get 的做法 `cache.py:107-112`）+ 容量上限淘汰最旧（`cache.py:167-168`），不起定时器。

**升级路径**：`SemanticCacheService` 的存取接口按 async 设计（即使 Map 实现是同步的），日后要接 Redis/dsh-storage 时只换 Service 实现、shortcircuit 薄壳零改动。

---

## 3. Q3 意图分类：纯函数平移（建议），旧规则清单

**建议：TS 纯函数平移，不上小模型。** 理由：① 该判定在 `llm/stream` 热路径内同步执行，模型判别引入一次额外网络往返，违反"缓存判定不阻塞主链路"原则；② 旧词表刻意宽匹配、向安全侧倾斜（READ 误判 WRITE 只损失命中率，`core/storage/cache.py:9-12` 注释），规则简单可测；③ 旧项目 eval 已验证词表效果（写意图误命中 3.0%→0.0%，`config/llm.yaml` cache 段注释）。小模型判别列为 v2 可选项（离线评估后再决定）。

**旧规则全清单**（`core/storage/cache.py:13-31`，`WRITE_VERBS` 元组，平移为 TS `const WRITE_VERBS: readonly string[]`，匹配逻辑 = lowercase 后 `substring includes` 命中任一即 WRITE，`classify_intent` `cache.py:37-43`）：

- 宽匹配单字：`删`、`改`
- 中文删除类：`移除 清空 清除 作废 撤销 注销 去掉`
- 中文修改类：`更新 变更 编辑 调整 设定 设置`
- 中文新增类：`新增 新建 添加 创建 插入 录入 登记 注册 加一条 加个`
- 中文执行类：`执行 触发 发起 提交`
- 英文：`delete remove drop truncate clear / update modify edit alter / insert create add register / execute trigger submit`

意图规则的**三个消费点**（与旧一致）：① 查询命中后意图不一致判 miss（`cache.py:126-130`）；② WRITE 意图问答对不入缓存（`cache.py:147-149` + `core/agent/cache.py:88-90` 双保险）；③ 统计 `intent_blocked` 计数（`cache.py:128`）。此纯函数放独立模块（如 `plugins/shared/intent.ts`）供 semantic-cache 与 plan-cache 共用。

---

## 4. Q4 写后失效挂哪 + 写工具清单共享

**已确认的 dsh 事件签名**（`packages\core\tools\src\index.ts`）：
- `'tools/post-execute'(exec: ToolExecution, result: Readonly<ToolExecutionResult>, next: () => Promise<PostToolDecision>)` —— **waterfall**（`:175`），语义是"accept/replace/enrich/block 结果"，观察者必须 `await next()` 再放行。
- `'tools/result'(exec: Readonly<ToolExecution>, result: Readonly<ToolExecutionResult>): undefined` —— **emit** 观察事件（`:197`），deep-frozen 最终结果，*"Listener failures are contained"*（JSDoc）。
- `ToolExecutionResult` 判别成败：`isError: false | true`（`:556-577`，`ToolExecutionSuccess.isError: false`）。

**建议：挂 `tools/result`（emit），不挂 post-execute waterfall。** 理由：写后失效是纯观察副作用，不改写结果；emit 模式下 listener 抛错被 dsh 容错兜住，不会因缓存插件 bug 拦断工具管线；也免除 waterfall "必须调 next()" 的纪律负担。失效逻辑：`if (!result.isError && isWriteTool(exec.name) && exec.agent) clearSession(exec.agent.id)` ——与旧行为等价（写工具**成功**后清空该 session 全部条目，`cache.py:171-175` `clear_session`，护栏 C）。计划缓存路径的伪造 tool-call（T1 变体）照常流经 tools 管线（T1 裁决输入），写后失效对缓存重放的写操作**同样生效**，零特判。

**写工具清单与 T5 门控共享**：不各自维护词表。T7 已裁决 `ctx.ontology` 是公共底座（含 write_capability），T5 门控的写工具识别也在其上。建议共享机制二选一，倾向 ①：
1. **`ctx.ontology.isWriteTool(name)`（推荐）**：单一事实源，本体热更新后分类自动跟随；semantic-cache 声明可选依赖 `ctx.get('ontology')`，服务缺席时退化为"保守清空"（任何工具成功即清，宁可多失效）。
2. 共享常量模块 `plugins/shared/write-tools.ts`：无运行时耦合但存在双写漂移风险。

另一个必须失效的时机：**本体变更**。`ctx.ontology` 的失效通知（T7）触发时清全部 session 条目（等价于旧 ontology_signature 不匹配即弃条目，`cache.py:110`——签名校验仍保留作兜底）。

---

## 5. Q5 embedding 失败降级（保留旧行为）

旧行为（`core/agent/cache.py:107-133` `_semantic_embedding`）：embedding 配置缺失 → 跳过；HTTP 异常/超时（timeout=5s，`config/llm.yaml` embedding_timeout）→ log warning + 返回 `None` → 上层视为 miss，继续普通流程。**逐条平移**：

- `ctx.ontologyEmbedding.embed(text)` 契约：**永不 throw**，失败/超时/未配置一律 resolve `undefined`；调用方拿到 `undefined` → 立即 `return next()`。这正是 T1 风险清单第 5 条与 T4 卡硬约束 ② 的要求。
- 超时用 `AbortSignal.timeout(config.embeddingTimeoutMs)`（默认 5000，对齐旧值）并链接 `options.signal`（GenerateOptions 携带 `signal?`，types.ts:346——用户取消时 embedding 请求同步作废）。
- 失败要 emit 诊断（logger warning + 建议自定义 emit 事件 `ontology/embedding-degraded`），否则静默降级会掩盖 embedding 服务长期宕机。
- **写入路径同样降级**：拿不到向量就不入缓存（旧 `set` 对空 embedding 直接 return，`cache.py:143`）。
- 低成本前置优化（移植旧 `_check_recent_answer` 思想，`core/agent/cache.py:25-56`）：embedding 之前先做**精确匹配**（问题文本 strip 后与缓存条目 question 全等）——零网络成本，命中即短路，embedding 只在精确不中时才调。

---

## 6. Q6 与计划缓存的关系 + embedding 服务化接口草案

**两个缓存 = 两个 Service 插件 + 一个共享短路薄壳**（见 §0 结构表）。不合成一个插件的理由：① 生命周期独立——plan_cache 默认关闭（`config/llm.yaml` plan_cache.enabled=false，"开启前需 eval 标定阈值"），语义缓存默认开启，合并后 disable 粒度丢失；② 数据结构完全不同（问答对 vs valid_paths+SQL 模板+槽位）；③ 校验体系不同（双阈值+意图 vs 四重正交校验）。共享的三样东西各归其位：embedding → `ctx.ontologyEmbedding`；意图分类 → 共享纯函数模块；短路挂点 → shortcircuit 薄壳。

**embedding 服务化：是，命名 `ctx.ontologyEmbedding`**（服务名全应用扁平命名空间须加前缀，T3 规范；不叫 `ctx.embedding` 以防将来官方占用裸名）。接口草案（设计稿，非实现）：

```ts
// plugins/ontology-embedding/src/index.ts —— 接口草案
declare module '@deepseek-ai/cordis' {
  interface Context { ontologyEmbedding: OntologyEmbeddingService }
}

interface EmbedOptions {
  /** 链接调用方取消；默认另加 config.timeoutMs 的超时 */
  signal?: AbortSignal
}

class OntologyEmbeddingService extends Service {
  // super(ctx, 'ontologyEmbedding')
  /** 单文本向量化。任何失败（网络/超时/配置缺失/响应畸形）resolve undefined，永不 throw。 */
  embed(text: string, opts?: EmbedOptions): Promise<number[] | undefined>
  /** 纯函数余弦相似度（长度不等或空向量返回 0，对齐旧 cosine_similarity cache.py:198-204） */
  cosine(a: number[], b: number[]): number
  /** 配置是否可用（model+baseUrl+apiKey 齐备）；缓存插件启动时探测用 */
  readonly available: boolean
}

// Config（schemastery，对齐旧 llm.yaml cache.semantic 的 embedding_* 键）
interface Config {
  model: string          // 旧 embedding_model: qwen3.7-text-embedding
  baseUrl: string        // 旧 embedding_base_url: dashscope compatible-mode/v1
  apiKey: string         // 旧 embedding_api_key（环境变量注入，cordis.yml 用 !!js）
  timeoutMs: number      // 旧 embedding_timeout: 5 秒 → 5000
}
```

HTTP 细节：POST `{baseUrl}/embeddings`（OpenAI 兼容），body `{ model, input }`，响应取 `data[0].embedding`（对齐旧 `_extract_embedding` 的防御性解析，`core/agent/cache.py:136-149`：data 空/embedding 非数组/元素非数值均返回 `undefined`）。fetch 用 `ctx.effect` 内建的 AbortController 保证 unload 时挂起请求被取消。

---

## 7. 配置 schema（schemastery，对齐旧 llm.yaml cache.semantic 段）

```ts
interface Config {
  enabled: boolean            // 默认 true（旧 SEMANTIC_CACHE_ENABLED）
  ttlSeconds: number          // 默认 1800
  threshold: number           // 默认 0.88（复核线）
  directThreshold: number     // 默认 0.95（直出线）
  maxSize: number             // 默认 200（每 session 条目上限）
}
// apply 内 fail-loud 语义校验：0 < threshold <= directThreshold <= 1
```

**双阈值语义迁移注意**：旧实现 `direct` 标志区分"直接命中"与"进 LLM 复核的 partial 命中"（`cache.py:133-139`；llm.yaml 注释：direct_threshold 以下由 LLM 复核兜底实体替换误命中）。在 llm/stream 短路架构下 **partial 复核不能再"喂给主 LLM 顺便复核"**（短路即不调模型）。首版建议：**仅 `score >= directThreshold` 才短路**；`threshold <= score < directThreshold` 的命中只 emit `ontology/cache-hit`（`mode: 'shadow'`）供观测，不短路。复核机制列开放问题。

## 8. 数据结构

```ts
interface CacheEntry {          // 对齐旧 CacheEntry（cache.py:46-54）
  question: string
  answer: string                // 终答文本（从 assistant/message 提取）
  embedding: number[]
  createdAt: number             // epoch ms
  configSignature: string       // provider + model
  ontologySignature: string     // ctx.ontology 版本 hash
  intent: 'READ'                // WRITE 永不入缓存，故恒为 READ
}
// 存储：Map<SessionId, CacheEntry[]>，惰性过期 + 超限淘汰最旧
```

**answer 的采集**：旧实现在 agent loop 末尾拿 final answer 写缓存（`core/agent/cache.py:78-101`）。新架构在 shortcircuit 薄壳内监听会话事件流中的 `assistant/message`（或在 llm/stream 未短路分支收集 `next()` 流的 text block 聚合）——推荐后者：同一个 listener 内 `for await` 转发 chunk 时顺带聚合 text-delta，流以 `finish{stop}` 收尾且无 tool-call block 时视为终答，写入缓存。这样不需要额外订阅 session 事件，且天然拿到与该次提问配对的回答。**多步 turn（含工具调用）的中间流不入缓存**（有 tool-call block 即跳过），只缓存"纯文本终答"，与旧语义一致（旧项目只缓存最终 answer）。

## 9. 时序图（文字版）

**A. 命中直出**：
```
loop 发起请求 → llm/stream waterfall → shortcircuit listener:
  1. options.purpose !== undefined || !options.sessionId → return next()   [硬约束①]
  2. 提取最后一条 user 文本 q；classify_intent(q) === WRITE → return next()  [护栏A查询侧]
  3. planCache.match(...) 命中 → yield 伪 tool-call 流（T1 变体，走工具管线）
  4. 精确匹配命中 → 跳过 embedding，直接第 6 步
  5. embed(q) === undefined → return next()                                [硬约束②降级]
  6. semanticCache.get(sessionId, vec, sigs, q)：TTL/签名过滤 → 余弦最优 →
     < directThreshold → return next()（threshold 区间另 emit shadow 事件）
     意图不一致 → intent_blocked++，return next()
  7. 命中：emit 'ontology/cache-hit' 自定义 session event（ignorable）      [硬约束③]
  8. yield block-start → text-delta(answer) → block-end → finish{stop}
     （loop 自动 append assistant/chunk×N + assistant/message，T1 事件序列）
```

**B. 未命中回填**：
```
上述 1-6 未中 → const stream = next() → for await 转发 chunk 给 loop，
同时聚合 text-delta；流结束：无 tool-call block 且 finish{stop} 且 answer 非空
且 classify_intent(q) === READ 且 vec 存在 → semanticCache.set(...)        [护栏B写入侧]
```

**C. 写后失效**：
```
任意工具执行完 → 'tools/result' (emit) → listener:
  result.isError === false && ctx.ontology.isWriteTool(exec.name) && exec.agent
  → semanticCache.clearSession(exec.agent.id) （+ planCache 同步清）        [护栏C]
本体变更通知（ctx.ontology）→ clearAll()
```

## 10. 开放问题清单

1. **partial 命中复核**（§7）：旧 direct/partial 双模式中 partial 的"LLM 复核"在短路架构下无处安放。选项：a) 仅 direct 短路（首版）；b) partial 时把缓存答案作为提示注入（需走 logged 通道，涉及 T8 的注入机制）；c) 独立小模型复核调用。需 eval 数据决策。
2. **fork 子会话缓存预热**（§1）：`agent/session-start` 时按 fork 边界复制父条目是否值得做？首版不做。
3. **多进程部署**：若 Ontology_deep 以多 host 进程 + Web 前端部署，进程内 Map 会导致各进程缓存孤岛。届时再评估 ioredis backend（Service 接口已按 async 预留）。
4. **`ontology/cache-hit` 事件 schema**：declaration-merge 进 `SessionEventMap` 的字段设计（similarity/cachedQuestion/mode: direct|shadow）需与 T5 审计事件、T9 UI 徽标协同定稿。
5. **精确匹配窗口**：旧 `_check_recent_answer` 限最近 40 条消息（`core/agent/cache.py:18`）；新版精确匹配落在缓存条目上（受 TTL/maxSize 约束），是否还需要独立的"对话历史精确回看"待定——dsh 的 deriveMessages 历史在 options.messages 里现成可查。
6. **token 口径**：合成流不带 usage → 命中零计费（T1 风险 3，T6 已被告知），预算文档需注明。

## 11. 证据索引

| 事实 | 出处 |
|---|---|
| GenerateOptions.sessionId / purpose 定义 | dsh `packages\llm\llm\src\types.ts:320-356`（sessionId :349，purpose :355） |
| Agent.id 即 SessionId、agent.session | dsh `packages\core\agent\src\runtime-types.ts:66-70` |
| session fork 子会话独立 id | dsh `packages\core\session\src\index.ts:1081` `fork(source, boundary?, childSessionId?)` |
| tools/pre-execute、post-execute waterfall 签名 | dsh `packages\core\tools\src\index.ts:152/:175` |
| tools/result emit 观察事件（failures contained） | dsh `packages\core\tools\src\index.ts:197` |
| ToolExecution.agent、ToolExecutionResult.isError | dsh `packages\core\tools\src\index.ts:325/:361/:556-577` |
| storage hub：kv 唯一形态、backend 注册表 | dsh `packages\storage\storage\README.md`、`src\backend.ts:30-115` |
| storage-domain：zod 记录、内存权威态、domain/changed、无 TTL | dsh `packages\storage\storage-domain\README.md` |
| 旧 WRITE_VERBS 词表 + classify_intent | 旧 `core/storage/cache.py:13-43` |
| 旧双阈值/TTL/签名过滤/意图校验/direct 标志 | 旧 `core/storage/cache.py:95-139` |
| 旧写入隔离（WRITE 不入缓存） | 旧 `core/storage/cache.py:147-149`、`core/agent/cache.py:88-90` |
| 旧写后失效 clear_session | 旧 `core/storage/cache.py:171-175` |
| 旧 embedding 降级（异常→None→miss） | 旧 `core/agent/cache.py:107-133` |
| 旧 embedding 响应防御解析 | 旧 `core/agent/cache.py:136-149` |
| 旧配置默认值（threshold 0.88/direct 0.95/ttl 1800/max 200/timeout 5s） | 旧 `config/llm.yaml` cache.semantic 段 |
| plan_cache 默认关闭、进程内降级先例 | 旧 `config/llm.yaml` plan_cache 段 |
| 短路挂点/合成 chunk 序列/硬约束 ①-④ | `answers/T1-llm-stream-shortcircuit.md` |
| 插件规范（schemastery/effect/服务前缀/inject） | `answers/T3-plugin-authoring-guide.md` |
| ctx.ontology 公共底座（write_capability+失效通知） | `answers/T7-tools-rewrite-mapping.md`（DISCUSSION §3 摘要） |
