# T8 答案：经验学习与 learned skills → dsh 体系映射（状态：ANSWERED，2026-08-17）

> 由调研子代理产出。遵守 T1（llm/stream 短路 + purpose 语义）、T3（插件规范）、T4（Service+薄壳范式、storage 仅 kv）、T5 Q5（⚠ 自定义 session event 阻断）已裁决结论。纯设计，无应用代码。

## 0. 结论速览

1. **learned skills 可运行期写入并即刻生效**，且有两条官方通道：`ctx.skills.register()`（运行时注册，下一个 model step 即进目录）与"写 SKILL.md 到受 watch 的技能目录"（chokidar watcher + write/edit 工具观察同步失效缓存）。持久化以磁盘文件为准，运行时注册只活到进程结束。
2. **经验注入分三通道、按性质分流**：稳定规则 → `ctx.systemPrompt.section()`（进 system slot，经 `request/header` 落日志、不占对话历史）；随问题变化的动态事实 → `ctx.systemPrompt.context()`（PromptContext，变化时才物化为一条 user/message 快照）；会话内一次性教训 → `agent.inject()`（进对话历史，永久累积）。三者**都满足 model-visible means logged**，差异在"以什么形态、增长多快"。
3. **反思生成不用 `ctx.jobs`**（jobs 包存在但为模型可见的长任务协议设计，会产生 completion notice）；正确形态是：emit 事件（`tools/result`、`session/event` 的 `turn/end`、`agent/status`→idle）触发 + `ctx.effect` 托管的 fire-and-forget async 任务 + `ctx.llm.stream()` 手工单发。
4. **反思 LLM 调用防缓存误伤**：`GenerateOptions.purpose` 是封闭联合 `'compaction' | 'session-title'`，不能自定义 `'reflection'`；正确做法是**既不设 purpose 也不设 sessionId**——T1 短路谓词要求 `purpose === undefined && sessionId !== undefined`，省略 sessionId 即天然豁免。
5. 经验/反思记录**绝不落 session event**（T5 Q5 硬阻断），落自有 JSONL/dsh-storage kv + 运行时 `Events` 域 `ctx.emit` 广播。

---

## 1. Q1 dsh skill 存储格式、激活机制与运行期写入

### 存储格式（SKILL.md 式，且支持纯运行时注册）

- 文件系统 provider（`dsh-skill-filesystem`）接受**目录 bundle `<name>/SKILL.md>` 与平铺 `<name>.md`** 两种形态；技能名强制 kebab-case（`^[a-z0-9]+(?:-[a-z0-9]+)*$`）；**不支持递归 `**/SKILL.md` 发现**。出处：`docs\subsystems\skills.md` "Skill identity" 节；正则常量 `SKILL_NAME` 在 `packages\skill\skill\src\index.ts:21`，校验函数 `isSkillName` L34。
- 扫描根按 rank 合并：`<projectRoot>/.dsh/skills`(100) → `.agents/skills`(200) → `Config.customSkillDirs`(300) → `<dshHome>/skills`(400) → `<agentsHome>/skills`(500) → bundled(600)。出处：`docs\subsystems\skills.md` "Local discovery priority" 表。
- 运行时注册通道：`ctx.skills.register(skill: SkillRegistration)`（`packages\skill\skill\src\index.ts:440`），进注册表自有的 `runtime` provider，rank 250（`RUNTIME_RANK`，index.ts:24；候选组装 L701）。重名 first-wins，重复注册仅 warn + no-op disposer（L445）。返回 Cordis effect disposer——**注销即从目录消失，不持久**。

### 激活机制（目录注入 + 模型按需加载，不是全文注入）

- `dsh-tool-skill` 在**首个 `agent/pre-step`** 把非空完整目录（仅 name+description，XML 转义）作为 durable user-role `<system-reminder>` 注入；此后每个 model step 前对完整快照做 digest 比对，变化则追加**全量替换目录**。出处：`docs\subsystems\skills.md` "Session catalog and tool contract"；源码 `packages\skill\tool-skill\src\index.ts:177-203`（pre-step listener 以 `{kind:'enter', messages:[...decision.messages, ...injections]}` 追加目录消息）、L213-226（每步重取 `ctx.skills.snapshot()`）、L228-236（digest 比对去重）。
- 技能**正文**不进目录：模型调用 `skill({ name })` 工具时才重读完整定义（body-only 编辑不产生目录消息，`docs\subsystems\skills.md` 同节）。
- 任何 provider/运行时变更 emit 未过滤的 `skills/change` 失效事件（`packages\skill\skill\src\index.ts:650` dispatch），消费者自行 refetch snapshot。

### 运行期写入可行性结论：**可行，两条通道**

| 通道 | 生效时机 | 持久性 | 适用 |
|---|---|---|---|
| `ctx.skills.register()` | register → invalidateCache（index.ts:459 effect 标签 `skills.register()`）→ `skills/change` → tool-skill 下一个 pre-step 重取快照，digest 变化即追加替换目录 | 进程级，重启丢失 | 晋升当场即时生效 |
| 写 `SKILL.md` 到受 watch 目录 | chokidar watch 各扫描根的 bundle/flat 条目增删改；harness 自己的 `write`/`edit` 工具观察**同步失效** provider；外部进程写靠 watcher（`docs\subsystems\skills.md` "Local discovery priority" 末段） | 磁盘持久，重启存活 | learned skills 的事实存储 |

**建议**：晋升流程 = 写盘（`customSkillDirs` 配一个 `learned-skills/` 目录，rank 300）为唯一事实源；由于我们用 node fs 直写而非 harness write 工具，即时性依赖 watcher（异步、有 stability 窗口），若要严格"当场生效"再补一手 `ctx.skills.register()`（幂等：重名 warn 跳过，且磁盘条目 rank 100-300 在同层可与 runtime 250 竞争——**注意 rank 冲突**：`.dsh/skills`(100) 会赢过 runtime(250)，两份内容须一致）。

**与旧机制的语义差**（必须写进设计）：旧 `LearnedSkillStore.build_inject_block` 是 **harness 确定性路由**（triggers 命中即把 runtime 约束行硬注入 system prompt，`core\learning\learned_skills.py:64-71`）；dsh skill 是**模型自主调用**（目录只有 name+description，模型不调 `skill` 工具就看不到 Steps/Failure Recovery/Verification 正文）。确定性弱化是真实回退。缓解：① 把旧 frontmatter 的 `triggers` 写进 description/`whenToUse`（prompt-visible，`SkillSummary.whenToUse`，skill/src/index.ts:63）；② 必须硬保证的一行式 runtime 约束（对应旧 `runtime` 字段）保留在经验注入通道（§2 的 PromptContext），skill 正文只放完整操作手册。

---

## 2. Q2 经验注入：prompt-section vs PromptContext vs `agent.inject()` 对照

三通道的"进不进 session log、以什么形态进"——这是本卡核心辨析：

| 通道 | API | 模型看到的位置 | session log 形态 | 增长特征 |
|---|---|---|---|---|
| prompt-section | `ctx.systemPrompt.section({name, order, text})`（注册面 `packages\core\system-prompt\src\index.ts:338` 起，Cordis 目录见 `docs\subsystems\system-prompt.md`） | system slot，每次 assembly 重算（agent-loop 每 step 调 `assemble`，`packages\core\agent-loop\src\agent.ts:230`） | **经 `request/header` 事件**：header 显式含 `system` 全文（agent.ts:458-462 `canonicalHeader({config, system, tools})`），初次落 `reason:'initial'`、变化才追加 `reason:'change'`（agent.ts:466-469） | 不占对话历史、compaction 不碰；但 section 文本每变一次就追加一条**完整 header**（含全部 system+tools schema） |
| PromptContext | `ctx.systemPrompt.context({name, order, text})`（同上注册面；类型见 `docs\subsystems\system-prompt.md` "Dynamic prompt context"） | 保留历史之后的 durable user-role 快照 | 物化为 `user/message`（source `{kind:'plugin', plugin:'@deepseek-ai/dsh-system-prompt', form:'snapshot'}`），**仅在渲染文本变化时**追加，旧快照被替换语义覆盖；清空时写 CLEARED 标记。出处：`packages\core\agent-loop\src\runtime-context.ts:66-77`（`project()` 去重）、L46-56（跟踪 retained 快照） | 自动去重，变化才多一条 user/message |
| `agent.inject()` | `Agent.inject(message: UserMessage)` = `send(message, 'next-step', false)`（`packages\core\agent-loop\src\agent.ts:130-132`；契约 JSDoc `packages\core\agent\src\runtime-types.ts:135-143`：排队进下个 pre-step、不唤醒 driver、可能错过已 claim 的批次、取消可能丢弃） | 作为下一步的 user 消息进对话 | 被 claim 后成为**永久对话历史** `user/message`，参与 compaction | 每次注入必增一条，不去重 |

**结论（按旧行为分流）**：

1. **正式规则库**（旧 `build_experience_section` 的 general 规则 + 写军规，`core\learning\experience.py:370-405`）→ **prompt-section**。旧实现本就是拼 system prompt；规则更新低频，header change 追加可接受；每步重算意味着规则改了下一步立即生效且旧版本不残留上下文。意图门控（写军规仅写意图注入）需要当前问题文本：section provider 只拿 `AssembleContext`（含 `agent` 字段，`docs\subsystems\system-prompt.md` "Assembly context"），由经验插件的 `agent/pre-step` 观察 listener（调 `next()` 放行）把 `payload.messages` 存入自有 Service，provider 回读。**注意**：若把"按问题检索的 top-k 情景经验"也放 section，section 文本随每个问题变 → 每步一条全量 header change，日志膨胀不可接受——**不要这么做**。
2. **按问题检索的情景经验 / learned-skill 一行式约束**（旧 `retrieve()` top-k + `build_inject_block`）→ **PromptContext**。同问题连续多步时文本不变、零追加；换问题才落一条新快照；tool-skill 的目录消息用的是等价 pre-step 注入机制，属同一"目录/快照"范式。
3. **实时反思教训**（旧 `Reflector.reflect` 生成后"同会话立即注入"）→ **`agent.inject()`**。教训本质是一次性会话内事件，进对话历史语义正确（模型后续步骤持续可见、compaction 正常压缩）；`inject` 不唤醒 idle driver——教训只需要在用户下一条消息之后生效，语义吻合。UserMessage 的 `source` 标 `{kind:'plugin', plugin:'ontology-experience'}` 以便 UI/审计辨识。

---

## 3. Q3 反思生成（LLM 调用）的合规位置

### 触发挂点（全部是 emit/契约事件，不阻塞主链）

| 旧信号 | dsh 挂点 | 证据 |
|---|---|---|
| 工具失败（tool_failure） | `tools/result`（emit，deep-frozen 最终结果，listener 抛错被容错）判 `result.isError` | T4 §4 已核实 `packages\core\tools\src\index.ts:197` |
| turn 结束做本 turn 复盘 | `ctx.on('session/event', (session, event) => ...)` 过滤 `event.type === 'turn/end'`（emit 模式，`packages\core\session\src\index.ts:76`）；或 `agent/status` 转 `'idle'`（`packages\core\agent\src\runtime-types.ts:178`，`AgentStatus = 'idle' | 'running'` L50） | 已核实 |
| 用户纠正检测（旧 `is_user_correction`） | `agent/inbox/inserted`（emit，runtime-types.ts:186）拿新 user 消息，与自存的上一条 assistant 文本比对模式词 | 已核实 |

### 执行形态：不用 `ctx.jobs`，用 effect 托管的异步任务

- `packages\jobs\` **存在**（`jobs/`=`ctx.jobs` JobRegistry 抽象、`jobs-local/`=进程内实现、`tool-jobs/`=模型可见控制面，`packages\jobs\README.md` 表格）。但它是**owner-fenced、模型可见的长任务协议**：`start` 在没有 attached job controller 服务该 owner 时**拒绝启动**（`docs\subsystems\jobs.md` L178），完成会走 completion notice 报给模型（README："completion notices"）。反思是**对模型静默**的内部维护任务，走 jobs 会把"正在反思"暴露成模型可见状态——不合用，如实说明后弃用。
- 替代：反思任务 = 普通 async 函数，放 `ctx.effect(() => { const ac = new AbortController(); ...; return () => ac.abort() })` 内托管（T3 effect 纪律），插件卸载即中止。每会话上限（旧 `reflect_max_per_session=1`，`experience.py:41`）以 `agent.id` 为键在 Service 内计数。
- **不要用 `agent.runMaintenance()`**：它要求 agent 完全 idle 且独占（`packages\core\agent-loop\src\agent.ts:142-144` 有活跃工作即 throw），反思常在 turn 进行中（工具失败当步）就要触发。

### LLM 调用规范（衔接 T1 purpose 语义）

- 手工单发走 `ctx.llm.stream(options)`（`packages\llm\llm\src\index.ts:913`；`GenerateOptions.messages` JSDoc 明示 "a hand-built one-shot passes any list"，`packages\llm\llm\src\types.ts:330-333`）。自拼 `{provider, model, messages:[{role:'user', content: 反思prompt}]}`，收集 text-delta 拼终答。
- **purpose 不可自定义**：`purpose?: 'compaction' | 'session-title'` 是封闭字面量联合（types.ts:355），declaration-merge 无法扩展联合类型。反思调用**不设 purpose、也不设 sessionId**（types.ts:349）。这样 T1 缓存短路谓词（`purpose === undefined && sessionId !== undefined` 才考虑短路）自动放行——**规避手段是"省略 sessionId"而非伪造 purpose**。同时我们自己的 shortcircuit 薄壳（T4 §0）必须保持该谓词，反思调用即永不被语义缓存短路，也不会把反思问答污染进缓存（写入路径同样只认带 sessionId 的会话请求）。
- 代价：无 sessionId 的调用不被 token-meter 按会话归集，反思成本对 T6 预算不可见——经验插件自行累计 usage chunk（旧 `usage_recorder` 的等价物）并 emit 运行时事件供预算插件旁听（开放问题③）。
- **反思记录的存储**：⚠ 遵守 T5 Q5 阻断——绝不 append 自定义 session event。落自有存储：首版沿用 JSONL append（旧 `logs/experience.jsonl` 语义零改动、低频写）；备选 `ctx.storage` kv facet（每写落盘、原子，T4 §2 核实——经验库是低频持久审计数据，与语义缓存不同，kv 特性在这里是**优点**）。运行时广播用 `Events` 域 declaration-merge：`ctx.emit('ontology/experience-recorded', {...})`（emit 模式，不落 log，重放不可见——已接受的限制）。

---

## 4. Q4 sanitize 护栏移植清单

全部出自 `d:\本体Agent\bentiagent-副本\core\learning\experience.py` 与 `core\learning\learned_skills.py`，逐条平移为 TS：

| # | 护栏 | 旧出处 | 移植要点 |
|---|---|---|---|
| 1 | **幻觉工具名过滤**：反思文本中出现 snake_case 工具名但不在注册表 → 整条丢弃 | `_TOOL_TOKEN_RE` experience.py:67、`_known_tool_names` L74-80、`sanitize_reflection` L83-106 | 真实工具名来源改为 dsh `ctx.tools` 注册表（T7 已定工具直接注册 `ctx.tools`）；**token 正则须扩展**——TS 工具名可能是 kebab-case/camelCase，按新工具命名约定重写；占位符白名单（L100：valid_paths/object_type_id/action_type）随本体术语表同步维护 |
| 2 | **一次性故障模式丢弃**："开启新会话/token超限"等不构成可复用经验 | `_EPHEMERAL_PATTERNS` experience.py:70 | 直接平移常量；新增 dsh 特有模式（如 compaction/approval 超时类瞬态描述）列开放问题 |
| 3 | **低价值跳过**：pass 且无反思的 online 记录不落库；regression pass 不重复写 | `record()` experience.py:131-160（high_signal 判定 L152-157） | 平移；signal 枚举对齐新事件源（tool_failure ← tools/result isError 等） |
| 4 | **逐字段去重**：(question, tool_seq, outcome, reflection, signal) 重复即跳过 | experience.py:161-166 | 平移 |
| 5 | **生命周期闸门**：新经验一律 candidate；只能由验证闭环 `mark_verified` 晋升；30 天未验证退役；胜率 <0.5（≥4 次试用）淘汰；candidate 检索降权 0.5（影子试用）；retired 永不注入 | `mark_verified` L216-228、`retire_expired` L230-252、`report_usage` L286-320、`retrieve` L254-284 | 平移为 Service 方法；`mark_verified` 仅暴露给离线回归管线调用 |
| 6 | **注入限额**：正式规则 ≤10 条、区块 ≤800 字符；learned skill ≤2 条 ≤600 字符；每会话反思 ≤1 次 | DEFAULT_CONFIG experience.py:33-45 | schemastery Config 字段（T3 规范），默认值原样 |
| 7 | **learned skill 结构校验**：YAML frontmatter 必含 name/runtime；正文必含 `## Steps`/`## Failure Recovery`/`## Verification`；`tools` 列表必须全部真实注册；仅 status=verified 参与路由 | learned_skills.py:16（`_REQUIRED_SECTIONS`）、`_parse` L77-101、`_tools_exist` L117-123、`route` L52-61 | 平移；`_tools_exist` 改查 `ctx.tools` |
| 8 | **（新增，dsh 特有）技能名 kebab-case**：旧 learned skill 名若含下划线/中文须转换，否则 provider 拒收 | `SKILL_NAME` `packages\skill\skill\src\index.ts:21`、`isSkillName` L34 | 晋升写盘前跑 `isSkillName` 校验 + 自动 slug 化 |
| 9 | **（新增，dsh 特有）运行时注册重名防御**：`register()` 重名仅 warn + no-op disposer（skill/src/index.ts:445）；且磁盘 rank(100-300) 与 runtime rank(250) 并存时按层级/rank 竞争 | 同左 | 晋升器保证"写盘内容 = 注册内容"，避免两通道内容漂移 |

---

## 5. 映射对照总表（旧概念 → dsh 机制）

| 旧概念 | dsh 归宿 | 关键差异 |
|---|---|---|
| `ExperienceStore`（JSONL 情景库） | 自研 `ctx.ontologyExperience` Service（T4 §0 范式），存储首版 JSONL / 备选 dsh-storage kv | 存储语义不变；事件广播降级为运行时 Events（T5 阻断） |
| `build_experience_section`（规则注入 system prompt） | `ctx.systemPrompt.section()`（稳定规则）+ `ctx.systemPrompt.context()`（按问题检索部分） | 分流以控制 request/header 与快照增长 |
| `Reflector`（失败→LLM 教训→同会话注入） | emit 事件触发 + effect 托管 async + `ctx.llm.stream()` 手工单发（无 purpose 无 sessionId）+ `agent.inject()` 注入教训 | 不用 ctx.jobs；教训进对话历史（与旧行为一致） |
| `sanitize_reflection` 等闸门 | TS 纯函数模块，工具名源 `ctx.tools` | 见 §4 清单 |
| `LearnedSkillStore`（skills/learned/*/SKILL.md + 确定性路由注入） | dsh skill 体系：SKILL.md 落 customSkillDirs + watcher/`ctx.skills.register()`；目录注入 + 模型按需 `skill` 工具加载 | **确定性→模型自主**的语义回退；一行式 runtime 约束保留在 PromptContext 通道兜底 |
| `report_usage` / `mark_verified`（胜负统计与晋升） | Service 方法；晋升动作 = 写 SKILL.md + （可选）register | 不变 |

## 6. 挂点清单（插件结构，按 T3 骨架）

```
plugins/ontology-experience/        # Service 插件：ctx.ontologyExperience
  ├─ 提供：record/retrieve/reportUsage/markVerified/sanitizeReflection、
  │        currentQuestion(agentId) 读写（供 section provider 用）
  ├─ 存储：JSONL append（ctx.effect 内持 fd/清理）
  └─ Config(schemastery)：maxRules=10, maxInjectChars=800, reflectMaxPerSession=1,
     retireMinTrials=4, retireWinRate=0.5, candidateRetentionDays=30, ...

plugins/ontology-reflection/        # 函数插件（薄壳）
  ├─ inject = ['ontologyExperience', 'llm', 'agents', 'tools']
  ├─ ctx.on('tools/result', ...)          # emit：isError → 收集失败信号
  ├─ ctx.on('session/event', ...)         # emit：turn/end → 判定是否触发反思
  ├─ ctx.on('agent/inbox/inserted', ...)  # emit：用户纠正检测
  ├─ ctx.effect 托管的 async 反思任务：ctx.llm.stream({provider, model, messages})
  │    ——不设 purpose/sessionId（豁免缓存短路）
  ├─ 产出：sanitize → store.record(candidate) → agent.inject(教训 UserMessage,
  │    source {kind:'plugin', plugin:'ontology-experience'})
  └─ ctx.emit('ontology/experience-recorded', {...})   # Events 域，不落 session log

plugins/ontology-experience-prompt/ # 函数插件（薄壳）
  ├─ inject = ['ontologyExperience', 'systemPrompt']
  ├─ ctx.on('agent/pre-step', (payload, next) => { 记录当前问题; return next() })
  ├─ ctx.systemPrompt.section({ name:'ontology-experience-rules', order:150,
  │    text:(c)=>正式规则+意图门控 })
  └─ ctx.systemPrompt.context({ name:'ontology-episodic', order:?, 
       text:(c)=>top-k 情景经验 + learned-skill 一行式约束 })

plugins/ontology-skill-promotion/   # 函数插件（薄壳，离线/命令触发为主）
  ├─ inject = ['ontologyExperience', 'skills', 'tools']
  ├─ 晋升：校验（§4 #7/#8）→ 写 SKILL.md 至 customSkillDirs → ctx.skills.register()（即时生效）
  └─ 依赖 skill-filesystem 的 customSkillDirs 配置指向 learned-skills 目录
```

## 7. 风险 / 开放问题

1. **确定性路由回退**（§1 末）：dsh skill 是模型自主调用，旧 triggers 硬路由消失；PromptContext 兜底行能否维持旧行为的可靠度需 eval 验证。
2. **`purpose` 封闭联合**：向上游登记需求——开放 purpose 为品牌字符串或增 `'plugin-auxiliary'` 类，使插件辅助调用可被路由/计费策略识别（与 T5 的 session event 注册面诉求同一批提）。
3. **反思调用不进会话计费**：无 sessionId → token-meter 不归集；T6 预算口径须注明"反思成本单独记账"，经验插件自报 usage。
4. **watcher 时延**：外部 fs 直写 SKILL.md 依赖 chokidar（有 stability/polling 窗口，`docs\subsystems\skills.md`）；严格即时性靠 register 双写，但引入两通道一致性负担（§4 #9）。
5. **section 频变的日志成本**：request/header change 含全量 system+tools（agent.ts:458-469），任何放进 section 的高频变化内容都会放大日志——设计纪律：section 只放低频稳定文本。
6. **`agent.inject()` 可丢**：契约明示 cancellation/disposal 可丢弃 pending context、可能错过已 claim 的批次（runtime-types.ts:135-142）——教训注入是尽力而为，store 落库才是权威记录；不可把关键安全规则依赖 inject 通道。
7. **每会话反思计数的作用域**：子代理/fork 会话是否共享计数与经验注入？建议 fork 子会话独立计数、共享只读经验库（与 T4 fork 不共享缓存的保守姿态一致）。

## 证据索引

dsh（`C:\Users\f50012361\deepseek-harness-master\deepseek-harness-master\`）：
- `packages\skill\skill\src\index.ts`：SKILL_NAME 正则 L21、RUNTIME_RANK=250 L24、isSkillName L34、SkillSummary.whenToUse L63、SkillRegistration L95-103、registerProvider L391、register() L440（重名 warn L445、effect 标签 L459）、skills/change dispatch L650、runtime 候选组装 L701
- `packages\skill\tool-skill\src\index.ts`：inject 声明 L25、pre-step 目录注入 L177-203（enter messages 追加）、每步 snapshot L213-226、digest 去重 L228-236
- `docs\subsystems\skills.md`：扫描根 rank 表、SKILL.md/平铺格式与 kebab-case、chokidar watcher 与 write/edit 同步失效、"Session catalog and tool contract"（目录消息是 session history）
- `packages\core\system-prompt\src\index.ts:338`：`ctx.systemPrompt` section/context/variable/assemble 注册面（经 `docs\subsystems\system-prompt.md` 生成目录引用）
- `packages\core\agent-loop\src\runtime-context.ts`：PromptContext 物化为 user/message 快照、变化才追加（project() L66-77、retained 跟踪 L46-56、CLEARED L13）
- `packages\core\agent-loop\src\agent.ts`：inject=send(next-step,false) L130-132、assemble 调用 L230、canonicalHeader 含 system L458-462、request/header initial/change 落日志 L466-469、runMaintenance 独占前提 L142-144
- `packages\core\agent\src\runtime-types.ts`：AgentStatus L50、Agent.inject 契约 L135-143、agent/status L178、agent/inbox/inserted L186
- `packages\core\session\src\index.ts:76`：`session/event` emit 声明
- `packages\jobs\README.md` + `docs\subsystems\jobs.md`：ctx.jobs JobRegistry（L169-190）、start 无 controller 拒绝（L178）、completion notice 模型可见
- `packages\llm\llm\src\index.ts:913`：`LlmRuntime.stream(options)` 手工调用面
- `packages\llm\llm\src\types.ts`：sessionId L349、purpose 封闭联合 L355、hand-built one-shot L330-333

旧项目（`d:\本体Agent\bentiagent-副本\`）：
- `core\learning\experience.py`：DEFAULT_CONFIG L33-45、_TOOL_TOKEN_RE L67、_EPHEMERAL_PATTERNS L70、sanitize_reflection L83-106、record 闸门 L131-166、mark_verified L216、retire_expired L230、retrieve 影子试用 L254-284、report_usage L286-320、build_experience_injection L370-405、Reflector/_REFLECT_PROMPT L414-500
- `core\learning\learned_skills.py`：_REQUIRED_SECTIONS L16、route（verified+triggers）L52-61、build_inject_block L64-71、_parse 校验 L77-101、_tools_exist L117-123
