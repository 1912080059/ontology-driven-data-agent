# T5 答案：本体门控插件设计（状态：ANSWERED，2026-08-17）

> 由调研子代理产出，待主对话裁决。遵守 T1/T2 裁决输入：门控只做 `tools/pre-execute` 监听器返回 `{kind:'ask', reason}`，挂起由 `ctx.approval` 承担；缓存重放路径天然经过工具管线无需特判。

## 总体设计

插件名建议 `ontology-guard`（`plugins/ontology-guard/`），职责收敛为四件事：

1. **一个 `tools/pre-execute` waterfall 监听器**：查声明式规则表 → `none`/`low` → `return next()`（不越权替其他 listener 决定 allow）；`high` → 先查会话内 grant store，未授权则渲染危险计划进 `reason`，返回 `{kind:'ask', reason}`（蓄意短路，veto 语义合规，T3 waterfall 纪律）。
2. **一个 `tools/post-execute` 监听器**：对本插件发出过 ask 的 callId（WeakMap<ToolExecution> 跟踪，pre/post 收到同一 exec 对象），若结果为用户拒绝，替换 feedback 为旧项目风格的纠偏文案（"用户拒绝了该高危写操作，已取消执行，不要再尝试"）——弥补 dsh 固定拒绝文案不含引导语的差距（见 Q4）。
3. **依赖 `ctx.ontology` 服务**（`inject = ['ontology', 'tools']`）做危险描述的自然语言化（对象名/动作动词/字段中文标签）。
4. **审计**：运行时 `ctx.emit('ontology/gate-decision', …)`（Events 域，非 session event）；持久审计搭 dsh 自带 `approval/asked`（reason 全文入日志）/`approval/decided` 便车。**自定义 session event 当前不可行**（见 Q5 重要发现）。

不自建：挂起 Promise、UI 面板、回流、超时/取消、审批审计事件——全部 `ctx.approval` 现成（T2）。

---

## Q1 旧 write_policy 规则引擎盘点

| 构件 | 位置（write_policy.py） | 通用性 | 判定 |
|---|---|---|---|
| `WRITE_SKILLS = {"func_execute","add_action"}` | L15 | **绑死旧工具名** | 数据换名：T7 新工具名 executeAction/undoAction/registerAction |
| `_WRITE_SQL_PREFIXES`（8 前缀） | L17 | **通用**（SQL 词法分类） | 原样迁，作 `classifySqlDanger()` 共享助手 |
| `PENDING_CONFIRM_TTL_SECONDS = 600` | L20 | 旧确认状态机专用 | **不迁**——挂起生命周期归 ctx.approval（signal 取消/turn 约束），无 TTL 概念 |
| `_HIGH_DANGER_SQL_PREFIXES`（7 前缀，比 WRITE 少 insert） | L21 | **通用** | 原样迁：insert→low、其余→high |
| `is_write_tool()`：静态集合 + execute_sql 按 SQL 前缀动态判定 | L24-31 | **模式通用**，常量绑名 | 模式 = 规则表里的 `tool 匹配 + 参数谓词` |
| `classify_write_danger()`：默认 high、INSERT 类白名单 low | L34-52 | **默认高危姿态是安全核心，通用** | 绑死处：参数路径 `FuncParams.__action_type__`（L38-39）随 executeAction 的 TS schema 更新 |
| `_load_ontology()` lru_cache(1) + 硬编码路径 | L55-65 | 绑死单文件、无失效 | **废弃**，改 `ctx.ontology.snapshot()` |
| `_object_by_id`/`_object_by_name` | L68-79 | 通用索引 | 收进 ctx.ontology（O(1) Map 索引，别每次线扫） |
| `_field_label()` | L82-89 | 通用意图，**但有实锤 bug** | 读 `obj.get("properties")`（L85），而本体 JSON 里对象类字段键是 **`data_properties`**（SupplyChain JSON L26 起；全文无裸 `"properties"` 键，grep 验证）→ 中文标签查询恒空、静默回退裸字段名。TS 版经 ctx.ontology 读 `data_properties[].comment/display_name` 修复 |
| `_raw_plan()` 参数摘要截断 600 字符 | L92-94 | 通用兜底 | 保留为 describe 失败回退 |
| `describe_write_plan()`：action_id→本体反查→动词/定位/变更字段中文渲染 | L97-148 | 结构通用；`__auto__`/`__action_type__` 等键名绑 executeAction 参数协议 | 迁为 `describePlan(exec.arguments, ontologySnapshot)`，输出压进 ask.reason |
| confirmation.py 整个状态机（token/TTL/resume/reject） | 全文 | 旧架构专用 | **整体不迁**：挂起→ctx.approval；确认后缓存失效→T4 插件挂 tools/post-execute；拒绝后反思→T8 |

### TS 声明式规则表建议

```ts
type Danger = 'none' | 'low' | 'high'

/** 声明式匹配子句：无代码即可覆盖 80% 场景 */
interface RuleMatch {
  argPath: string                        // 点路径，如 'FuncParams.__action_type__' 或 'sql'
  op: 'eq' | 'in' | 'prefix-ci' | 'regex'
  value: string | string[]
}

interface GateRule {
  id: string                             // 审计里引用
  tool: string | string[]                // 工具名（支持多名）
  match?: RuleMatch[]                    // 全部满足才命中；缺省=只按工具名
  danger: Danger
  describe?: 'action-plan' | 'sql-plan' | 'raw'   // 渲染器名（注册制），缺省 raw
}

interface GuardConfig {
  rules: GateRule[]                      // 顺序求值，首条命中即定级
  defaultDanger: Danger                  // 命中写工具但无细则时的兜底，出厂 'high'（默认高危姿态）
  sessionGrantScope?: 'off' | 'per-rule' | 'per-tool'   // "本会话不再问"（自建，见 Q3）
}
```

出厂规则表（对应 T7 新工具名，语义与旧 classify_write_danger 一一对应）：

```yaml
rules:
  - { id: exec-add,    tool: executeAction, match: [{argPath: 'FuncParams.__action_type__', op: eq, value: add}], danger: low,  describe: action-plan }
  - { id: exec-write,  tool: executeAction, danger: high, describe: action-plan }        # update/delete/不可判定 → 默认高危
  - { id: undo,        tool: undoAction,    danger: high, describe: raw }                 # 新增：回滚也是写（旧系统未覆盖，见开放问题）
  - { id: register,    tool: registerAction, danger: low, describe: raw }                 # 对应旧 add_action→low
  - { id: sql-insert,  tool: execute-sql, match: [{argPath: sql, op: prefix-ci, value: insert}], danger: low, describe: sql-plan }
  - { id: sql-danger,  tool: execute-sql, match: [{argPath: sql, op: prefix-ci, value: [update,delete,replace,truncate,drop,alter,create]}], danger: high, describe: sql-plan }
```

说明：① 首条命中即停 + `defaultDanger: high` 复刻旧"默认高危、INSERT 白名单低危"；② execute-sql 规则与 T7 的 SELECT-only 门卫**双保险**（门卫在工具体内拒非 SELECT，规则表在门卫失效/未组合时兜底）；③ `describe` 用注册制渲染器而非内联函数，保持规则表可 schemastery 校验、可放 cordis.yml config。

---

## Q2 `ctx.ontology` 服务 seam 接口草案

T7 已定其为 5 个工具的公共底座（加载+索引+write_capability+原子写+失效通知），门控是第 6 个消费者。按 T3 规范（Service 子类 + declare module + schemastery Config）：

```ts
// plugins/ctx-ontology/src/index.ts
export const name = 'ontology'

declare module '@deepseek-ai/cordis' {
  interface Context { ontology: OntologyService }
  interface Events {
    /** 本体变更后广播（registerAction 写入或 reload）。@mode emit */
    'ontology/updated'(version: number, cause: 'register-action' | 'reload' | 'watch'): void
  }
}

/** 不可变快照：一次决策/一次 SQL 生成全程用同一份，杜绝热更换撕裂 */
export interface OntologySnapshot {
  readonly version: number               // 单调递增，审计事件引用
  objectById(id: string): ObjectType | undefined
  objectByName(name: string): ObjectType | undefined
  actionById(actionId: string): ActionType | undefined
  fieldLabel(objectId: string, field: string): string   // 读 data_properties[].comment/display_name（修复旧 properties bug）
  writeCapability(objectTypeId: string): WriteCapability // 缺省全拒绝（T7 安全核心）
  relMap(): ReadonlyMap<string, RelationType>            // `${srcId}→${dstId}` 复合键（T7 要点）
  nameToTable(name: string): string | undefined
}

export class OntologyService extends Service {
  constructor(ctx: Context, config: Config) { super(ctx, 'ontology') }
  snapshot(): OntologySnapshot                       // 同步返回当前版本（启动时已加载）
  registerAction(def: RegisterActionInput): Promise<RegisterResult>
      // 系统内唯一写路径：tmp+rename 原子写（保留旧 _save_ontology 语义）
      // → 内存重建索引 → version++ → ctx.emit('ontology/updated', v, 'register-action')
  reload(): Promise<OntologySnapshot>                // 显式重载（外部改了 JSON 文件时调用）
}
```

**热更新决策：显式失效为主，fs.watch 为辅（可选开关）。**
- 主通道：`registerAction()` 是系统内唯一写者（T7：注册action.py 是唯一写本体入口），写完自失效自广播——确定性、无竞态，也满足 T7 "queryAction 不能缓存单例、注册后立即可见"的要求（消费者每次取 `snapshot()` 而非缓存引用）。
- 辅通道：`fs.watch` 包在 `ctx.effect(() => { const w = fs.watch(...debounce...); return () => w.close() })` 里（T3 可逆效果规范），仅为**人肉改 JSON 的开发场景**服务，config 缺省关闭——fs.watch 在 Windows 上事件重复/丢失是已知平台行为，不适合作正确性依赖。
- 不做 reload 工具（不给模型暴露 reload 能力）：本体变更是运维/注册动作，不是模型该主动触发的。
- 门控消费方式：每次 pre-execute 决策开头取一次 `snapshot()`，决策与描述全程用它；审计事件带 `snapshot.version`。

---

## Q3 确认流实现要点（对接 T2 结论）

```ts
// 伪代码骨架（按 T3 模板）
export const inject = ['tools', 'ontology']
export function apply(ctx: Context, config: GuardConfig) {
  const asked = new WeakMap<ToolExecution, { ruleId: string; danger: Danger }>()
  const grants = new Map<string, Set<string>>()   // sessionId → granted ruleIds（运行时态，重启即失）

  ctx.on('tools/pre-execute', async (exec, next) => {
    const rule = evalRules(config.rules, exec.name, exec.arguments)
    if (!rule || rule.danger !== 'high') return next()          // 放行路径不越权拍板，留给 hooks/sandbox/guards
    if (granted(grants, exec, rule)) return next()
    if (effectivePolicyIsNever(exec)) return next()             // T2 风险3：policy=never 会把 ask 静默拒绝；"全开"部署应放行而非 ask
    asked.set(exec, { ruleId: rule.id, danger: rule.danger })
    return { kind: 'ask', reason: renderReason(rule, exec, ctx.ontology.snapshot()) }
  })
}
```

要点逐条：
1. **reason 承载全部危险描述**（T2 已定 `ApprovalRequest` 不带工具参数，index.ts L158-186）：`renderReason` = 移植 `describe_write_plan`，产出"操作：修改【企业】（更新企业信息）／定位：id = xx／变更字段：法人代表ID(legal_person_id) → yy"式多行文本 + 兜底 `_raw_plan`（600 字符截断保留，防超长 SQL 撑爆 UI headline）。reason 会原样出现在 Web ApprovalPanel headline 与 `approval/asked` 审计事件（T2 §1/§3），一份文本三处复用。建议首行放一句话结论、后续行放细节，适配 headline 渲染。
2. **挂起零自建**：registry 收到 ask → `serviceAsk` → `ctx.approval.request({agent, toolName, callId, reason, signal: exec.signal})`（tools/index.ts L1704-1710）——signal 取消、open-turn 校验、审计成对事件全自动。旧 confirmation.py 的 token/TTL/resume 状态机整体丢弃。
3. **放行路径必须 `return next()` 而非 `{kind:'allow'}`**：waterfall 纪律（T3），返回 allow 会短路掉后面的 hooks/permission/sandbox 监听器；只有 ask（和未来可能的 deny）才蓄意短路。monotonic guards 在 pre-execute 之后仍会跑（pipeline 图：`approval -->|allowed-once| guards`），门控放行不等于最终放行。
4. **"本会话不再问"自建 grant store**（T2 已定 outcome 只有 allowed-once，连环高危写会连环弹窗）：插件内 Map（sessionId→ruleIds），在 `tools/result` 观察到 allowed 后按 config.sessionGrantScope 记录。纯运行时态：session 重放/重启不恢复授权（fail-closed 方向，安全）。
5. **policy=never 特判**（T2 风险 3）：`danger-full-access` 类部署下 ask 会被自动拒绝而非放行；若部署意图是"全开不拦"，门控须读 effective policy（`effectiveApprovalPolicy(events)`，user-approval 模块级导出）主动放行。做成 config 开关 `respectNeverAsFullOpen: boolean`，出厂 false（保守：never=拒绝）。
6. **headless**：SDK JSON-RPC 无 approval 往返（T2 缺口）→ `unavailable` → deny，fail-closed 自动成立，门控无需额外代码。

---

## Q4 拒绝语义：模型收到什么

**dsh 机制（源码实证）**：pre-execute/approval 产生的 deny 不进工具体，registry 直接物化为模型可见的 tool result（`packages\core\tools\src\index.ts` `prepareExecution` L1486-1499）：

```ts
const denialReason = decision.kind === 'allow' ? this.guardReason(exec) : decision.reason
if (denialReason !== undefined) {
  return … result: this.materializeFinalResult({
    content: [{ type: 'text', text: `Error: ${denialReason}` }],
    isError: true,
    error: { message: denialReason },
  })
}
```

approval outcome → reason 的映射写死在 `serviceAsk`（同文件 L1689-1728）：
- `rejected` → `the user rejected tool "<name>"`（L1716）
- `cancelled` → `approval for tool "<name>" was cancelled`
- `unavailable` → `tool "<name>" requires approval, but no approval channel is available`（L1724）
- 未组合 ApprovalService → `<ask.reason> ?? tool "<name>" requires approval (not yet supported)`（L1695）

三种非放行 reason 文本可区分（JSDoc 明说 "so the model can tell a human 'no' from an absent approval channel"），且 denied 结果**仍流经 tools/post-execute**（pipeline 图 `denied --> post`）。

**与旧项目对照**：
- 旧拒绝路径（confirmation.py `_reject_pending_action` L104-125）给模型的是一条 user message："[确认门控] 用户拒绝了挂起的高危写操作，已取消执行。**不要再尝试该操作**" + 触发实时反思。dsh 固定文案只有 `the user rejected tool "X"`，**缺"不要再试"引导语**。补法：门控在 pre-execute 返回 ask 时用 WeakMap 标记 exec，在 `tools/post-execute` 对被标记且 isError 的结果做 `block/replace feedback`，附上纠偏文案与被拒计划摘要（denied 过 post 是官方管线保证）。反思联动归 T8。
- 旧 `extract_write_denied`（confirmation.py L14-21）识别的是**另一层拒绝**：后端写能力门卫的 `error_code == 'write_capability_denied'` 响应体。T7 已定该门卫作为域内失败进 TS executeAction 工具的 canonical value（`{success:false, error_code:'write_capability_denied', updatable_fields}`），模型直接从 tool result 读到可更新字段清单自行纠正——不经过 approval，与门控插件无耦合。两层拒绝（用户拒绝 vs 能力拒绝）在新架构里天然分离，无需 extract 函数。
- 超时/取消默认拒绝：T2 已确认 fail-closed（signal abort → `cancelled` → deny），无 TTL 概念，`PENDING_CONFIRM_TTL_SECONDS` 不迁。

---

## Q5 审计事件方案（含一个重要发现）

**dsh 已自带**（零成本获得）：`approval/asked {id, toolName, callId?, reason?}` + `approval/decided {id, outcome}` 成对落 session log（user-approval index.ts L44-59 声明、L267/L274 append），log-only 不进模型上下文。门控的 reason（危险计划全文）随 asked 入日志——**high 危路径的持久审计已闭环**。

**缺口分析**：
1. 自动放行（none/low、grant 命中、policy 特判放行）与未来可能的自动 deny **不产生任何 approval 事件**——审计只见"问过的"，看不见"放过的"。
2. 结构化字段缺失：danger 级别、命中规则 id、对象类型、ontology snapshot version 只能以散文形式挤在 reason 里。

**重要发现：自定义 session event 目前对 out-of-tree 插件不可用**（T1 风险 4 的 "emit 自定义 session event 标 ignorable" 建议**不可实现**，需修正）：
- 持久化读路径拒绝未知事件类型：`packages\session\session-persistence\src\coordinator.ts` L1063-1064——`KNOWN_SESSION_EVENT_TYPES.has(type) || event.ignorable === true` 否则整个 log **拒绝加载**。
- `KNOWN_SESSION_EVENT_TYPES` 是**仓内生成物**（`packages\core\session\src\known-event-types.ts` L1-18，gen-persistence-catalog 脚本产出），out-of-tree 插件的 declaration-merge 不会进该集合；该文件注释明说："Downstream (out-of-repo) plugin events are outside this list by construction; **a registration surface for them is deferred** until such a consumer exists."
- 而 `Session.append()` 的公开签名**没有设置 ignorable 的入口**（`packages\core\session\src\index.ts` L606-640：envelope 只组装 type/seq/time/data+surface 元数据；`ignorable?: true` 仅存在于 types.ts L422 的信封类型与 seed/load 校验 L226/239）。
- 结论：若 ontology-guard append `ontology/gate-decision` session event，**当前会话能跑，但该 session log 从此无法被任何 harness 重载/重放/fork**（unsupported 抛错）。这是硬阻断。

**方案（三层）**：
1. **运行时事件（推荐，立即可用）**：declaration-merge 进 **`Events`**（非 SessionEventMap），`ctx.emit('ontology/gate-decision', payload)`，emit 模式：
   ```ts
   interface Events {
     /** 每次门控决策广播（不落 session log）。@mode emit */
     'ontology/gate-decision'(d: {
       decision: 'pass' | 'ask' | 'granted-pass'
       toolName: string; callId?: CallId
       danger: Danger; ruleId?: string
       objectTypeId?: string; actionType?: string
       ontologyVersion: number
     }): void
   }
   ```
   供 telemetry/自有前端/测试断言实时消费；接受"不持久、重放不可见"的限制。
2. **持久审计搭便车**：high 路径靠 approval/asked+decided（已含 reason 全文与 callId）；需要结构化时把紧凑标头编进 reason 首行（如 `[rule:exec-write danger:high onto:v7]`）——丑但零风险，UI headline 建议渲染时剥离。
3. **上游诉求（登记开放问题）**：向 dsh 提"插件 session event 注册面 / append 时可标 ignorable"需求——known-event-types.ts 注释表明官方已预留此演进方向，Ontology_deep 正是那个 "such a consumer"。落地后再把 gate-decision 升级为持久事件，同时惠及 T4 的 `ontology/cache-hit`（**同受此阻断，T4 设计时须知会**）。

---

## 开放问题

1. **undoAction 危险级别**：回滚是写操作但语义是"恢复原状"，出厂定 high（默认高危姿态）还是 low（降低误操作补救摩擦）？建议 high，等实际体验再调。
2. **registerAction 定级**：旧 add_action→low，但注册 action 会扩大未来写面（可注册出 delete action）；是否升 high 或按 `action_type` 细分（注册 delete 类 action→high）？
3. **reason 多行文本在 ApprovalPanel 的渲染效果**未实测（headline 可能只显示首行）；需要 UI spike 确认后决定 describe 渲染器的行数预算。
4. **T4 连锁修正**：`ontology/cache-hit` 自定义 session event 同样被 KNOWN_SESSION_EVENT_TYPES 阻断，T4 卡的 T1 裁决输入第③条需按本卡 Q5 方案降级为运行时 Events 或搭 approval 便车（T4 无 approval 可搭，只剩运行时事件）。
5. **grant store 与子代理**：fork/delegation 出的子 session 是否继承父会话的 grant？初始建议不继承（fail-closed）。
6. **规则表放哪**：cordis.yml config（部署可改）vs 插件内置出厂表+config 覆盖。倾向后者：内置表跟工具 schema 同仓演进，config 只允许追加/覆盖 danger。

## 证据索引

旧项目（d:\本体Agent\bentiagent-副本\）：
- core\agent\write_policy.py：WRITE_SKILLS L15、_WRITE_SQL_PREFIXES L17、PENDING_CONFIRM_TTL L20、_HIGH_DANGER_SQL_PREFIXES L21、is_write_tool L24、classify_write_danger L34、_ONTOLOGY_FILE L55、_load_ontology L60、_field_label L82（**L85 读 `properties` 与 JSON 实际键 `data_properties` 不符，标签静默失效**）、_raw_plan L92、describe_write_plan L97
- core\agent\confirmation.py：extract_write_denied L14-21、_resume_pending_action（token/TTL 校验、确认后执行+缓存失效）、_reject_pending_action L104-125（拒绝文案+反思）
- ontology_backend\SupplyChain（供应链）.json：object_types[0] 含 write_capability L14-19、**data_properties** L26 起（全文无裸 `"properties"` 键）；action_types L7373 起（action_id/action_type：add/modify/delete/update）

dsh（C:\Users\f50012361\deepseek-harness-master\deepseek-harness-master\）：
- docs\tool-execution-pipeline.md：pre→ask→approval→guards 管线图、`denied --> post`、"ctx.approval resolves asks before monotonic guards"
- packages\core\tools\src\index.ts：denialReason→`Error: ${reason}` isError 物化 L1486-1499；serviceAsk L1689-1728（rejected 文案 L1716、unavailable L1724、无服务降级 L1693-1697）
- packages\interaction\user-approval\src\index.ts：SessionEventMap 合并声明 L35-59（approval/asked L44、approval/decided L55）、append L267/L274、'approval/request' waterfall 声明 L22-31
- packages\session\session-persistence\src\coordinator.ts：assertEventsSupported L1062-1065（未知且非 ignorable → 拒载整个 log）
- packages\core\session\src\known-event-types.ts：L9-18 注释（out-of-repo 插件事件注册面 deferred）+ 43 个已知类型清单
- packages\core\session\src\index.ts：append 签名 L606-640（envelope 无 ignorable 入口）；types.ts L422 `ignorable?: true`
