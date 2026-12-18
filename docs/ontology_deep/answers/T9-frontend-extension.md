# T9 前端：dsh web UI 扩展点 + 自有特色件植入

> 调研日期：2026-08-17。dsh 根：`C:\Users\f50012361\deepseek-harness-master\deepseek-harness-master\`。
> 决策前提 D6：风格按 dsh、功能按旧项目（GraphPanel / SkillSteps 为特色件）。

---

## Q1 dsh Web UI 技术栈与目录

**浏览器应用 = `apps\web`**（`apps\` 下只有 `cli/` 与 `web/`）。但它是**壳中壳**：`apps\web\src\main.ts` 全文仅 10 行——找 `#root` 后 `new AppWebEntry(el).run()`，一切逻辑在 `@deepseek-ai/dsh-client-web`（`apps\web\src\main.ts` L1-10，文件头注释明言 "thin bootstrap over the shell library"）。

- **技术栈**：React 18 + Vite 6 + TS（`apps\web\package.json` dependencies: `react ^18.2.0`；scripts: `vite build`）。构建产物 dist 由 `apps/cli` 的 `dsh web` 命令伺服（package.json description）。
- **组件体系**：不是单体 React 应用，而是 **Cordis 客户端插件树 + slot 注册表**。40+ 个 `@deepseek-ai/dsh-client-ui-*` 特性包（`packages\client\README.md` 表格：ui-conversation / ui-tool / ui-trajectory / ui-sidebar / ui-settings…），每个包通过 `ctx.slots.register({name, key}, Component)` 把 React 组件贡献进声明过的 slot；SlotMap 用 declaration merging 扩展（`packages\client\ui-slots\README.md`）。
- **状态管理**：无 Redux/Zustand。三层：① slot 自带 store 座位（`defineStore` + selector hook + draft-transform actions，ui-slots README "store family" 段）；② 会话数据走 **ConversationNode 引擎**（durable session event → Context/State → keyed view node，见 Q2）；③ 浏览器↔Host 经 `client/connection` RPC（client README 表格行）。
- **插件装载关键事实**：Node 侧扫描 Loader entries 里带 **`dsh.client`** 字段的包，解析其 `exports["./client"]` 的构建产物，经 `/plugins` 伺服进浏览器懒加载 CJS 模块表（`packages\client\modules\README.md` "The Node half scans enabled Loader entries for web `dsh.client` packages…serves it under `/plugins`"）。**⇒ 新增客户端插件 = 发一个普通包 + cordis 组合里加一行，无需重建 `apps\web` 前端 dist**。
- **bundle 组合**：`packages\bundle\web-app\cordis.patch.yml` 骑在 `dsh-base` 上，插入 Web host 行 + 浏览器插件名册 + HMR 链 + `web-runtime` 胶水插件（`packages\bundle\web-app\README.md` 首段）。

## Q2 ConversationNodeDefinition + keyed renderer

流程（全部出自 `docs\cookbook\adding-a-conversation-node.md`）：

1. **事件族设计**：稳定业务 id + start/update 角色；`declare module '@deepseek-ai/dsh-session/types' { interface SessionEventMap {...} }` 声明合并注册自定义事件（cookbook §2 示例 `review/start|progress|end`）。
2. **Definition**：`{ kind, target:'chat', match(event)→{id,role}, start, update, publication, buildViewNode }`；`match` 只做身份提取，引擎按 `(kind,id)` 定位 Context，O(1) 追加路径（cookbook §4 表格）。
3. **注册两步**（cookbook §2 尾部 `apply`）：
   ```
   ctx.conversationEvents.register(reviewDefinition)
   ctx.slots.inject('conversation.chat.node', () => ctx.slots.register(
     { name: 'conversation.chat.node', key: 'review-job' }, ReviewNodeView))
   ```
4. **重放/分页/直播**三条摄入路径引擎兜底，Definition 只需保证 State 从升序 seq 确定性重建（cookbook §1、§4）。

**能否承载复杂交互组件（cytoscape 等）？可以。** keyed renderer 就是普通 React 组件（cookbook 示例 `ReviewNodeView({node}: ChatNodeViewProps<'review-job'>)`），拿到 `node.data` 后内部随意用 useRef/useEffect 挂 cytoscape 实例——与旧 `GraphPanel.tsx` L64-70（`cytoscape({container: containerRef.current…})`）的写法完全同构。约束只有三条：renderer 只消费 `node.data` 与受限 Location hooks、不得扫 Session 窗口（cookbook §5 第 6 条）；高频增量用 `publication:'animation-frame'` 合流；`context.key` 保持 React identity 稳定（cytoscape 实例不被无谓重建）。

## Q3 GraphPanel 数据流：结构化 payload vs 自定义 session event

**旧数据流**：`core/tools/tool_executor.py` L41 `_extract_graph_data` 从 `semantic_retrieval` 结果的 `valid_paths` 归并出 `{nodes:[{id,label,properties}], edges:[{id,source,target,label}]}`；L142-149 在工具成功后额外 `emit({type:'graph_update', data})` SSE 事件给前端。

**dsh 里两条合法通路都存在**：

| 通路 | 机制 | 证据 |
|---|---|---|
| A. 工具结果结构化 payload | `tool/result` 本就是 durable session event；业务包向 keyed slot `tool.call.toolview` 注册自家 wire tool name 的原子视图，renderer 拿 frozen `ToolCallBlock`（含结果）自行渲染 | `packages\client\ui-tool\README.md` "Atomic Tool views" 代码块 + "`ui-skill` demonstrates a business-owned registration" |
| B. 自定义 session event | `SessionEventMap` declaration-merge（T1 答案 L85 已确认此手法，建议 `ignorable: true`——`packages\core\session\src\types.ts` L414-421：读者可安全跳过，不破坏重放）+ ConversationNodeDefinition | cookbook §1-2；types.ts ignorable 注释 |

**建议：通路 A 为主**。理由：① `semantic_retrieval` 重写为 TS 工具后，`valid_paths` 已在 `tool/result` payload 里持久化，旧 `_extract_graph_data` 的归并逻辑迁成 renderer 内的**纯函数**（客户端派生，零新事件、重放/分页天然正确）；② 通路 B 需要 Host 侧再 emit 一份派生数据，违反"单一事实源"，仅当图谱要脱离工具卡片独立成节点/侧栏时才需要。侧栏放大视图可由 toolview 组件自己 portal/弹层实现，不必升格为独立 Node。

## Q4 SkillSteps 的 dsh 等价物

**已有，且更强：`ui-tool` 包**。`ui-conversation` 把每个 `tool-call` Node 派给 `conversation.chat.node`，`ui-tool` 渲染 `ToolCallTree`（含递归 subCalls、选中态、running/successful/failed/interrupted 四生命周期状态、打开文件/检查调用回调），未注册工具名走 generic card（`ui-tool\README.md` 首段 + "Rendering contract"）。另有 `ui-trajectory` 提供"agent 活动的替代视图"（client README 表格行）。

**与旧 SkillSteps（`frontend\src\components\SkillSteps.tsx`）逐项对差**：

| 旧 SkillSteps 特性 | dsh ui-tool | 差距 |
|---|---|---|
| 四状态图标（thinking/calling/done/error） | 四生命周期状态，来自 frozen call/result slice | ≈0 |
| 时长 `duration_ms` | 生命周期含起止（generic card 展示） | ≈0 |
| 中文技能名 `SKILL_LABELS` 映射 + 结果详情折叠 | generic card 是英文通用样式 | **唯一实差**：为 8 个本体工具各注册 `tool.call.toolview` 原子视图（或 1 个共享视图），几十行/个 |
| 步骤流时间线整体 | ToolCallTree 天然按序成流 | ≈0 |

结论：**SkillSteps 不需要移植整件**，只需按 `ui-skill` 先例注册本体工具的 keyed 原子视图做中文化/美化。

## Q5 三选一裁定建议

**选 C：纯插件注入自定义节点（+自有 cordis patch），不 fork、不自建前端仓库。**

| 方案 | 评价 |
|---|---|
| A. 自有前端仓库 | ❌ 违反 D6"风格按 dsh"与 D1"吃生态进化"；要自己重做 session 重放/分页/RPC/主题/设置全套 |
| B. fork dsh web-app | ❌ 没必要：`apps\web` 本体只有 10 行；bundle 是 cordis.patch.yml 声明式组合，官方机制就是"骑在 dsh-base 上加行"——我们再骑一层即可 |
| C. 纯插件注入 | ✅ 官方唯一预期扩展路径：`dsh.client` 包经 `/plugins` 动态装载（modules README），无需重建 dist；HMR 链现成（web-app README "always-on client-plugin reload chain"） |

**Ontology_deep 前端形态**（喂给 T10 布局）：新仓库 `plugins/` 下加一个 `ontology-ui` 包（含 client half），cordis.yml 以 `dsh-web-app` bundle 为底 patch 进插件名册；不新建 `web/` 顶层目录。

## GraphPanel / SkillSteps 植入方案草图

```
plugins/ontology-ui/
├─ src/client/
│  ├─ index.ts            # apply(ctx): 注册全部 toolview + （可选）graph 独立节点
│  ├─ graph/
│  │  ├─ extract.ts       # 移植 _extract_graph_data 为纯函数：valid_paths → {nodes,edges}
│  │  └─ GraphView.tsx    # 移植 GraphPanel：cytoscape 挂 useRef 容器，消费 props 里的 frozen 工具结果
│  └─ toolviews/
│     ├─ SemanticRetrievalRow.tsx   # tool.call.toolview key='semantic-retrieval'：摘要行 + 内嵌/弹层 GraphView
│     └─ OntologyToolRow.tsx        # 其余 7 工具共享中文化卡片（SKILL_LABELS 迁入 locale）
└─ package.json           # 带 dsh.client 字段 + exports["./client"]
```

- 注册样板照抄 `ui-tool` README："`ctx.slots.inject('tool.call.toolview', () => ctx.slots.register({name:'tool.call.toolview', key:'<wire tool name>'}, Row))`"。
- GraphView 的数据不走新事件：renderer 里 `extract(block.result)`，与 UI 状态（选中节点/悬停）留在组件本地 state——与旧 GraphPanel.tsx 现状一致（useState L47-53）。
- 若日后要"跨工具聚合本体图谱侧栏"，再升级为通路 B：自定义 `ontology/graph-update` 事件（`ignorable: true`）+ ConversationNodeDefinition，届时 Host 侧 emit 点在工具 post-execute。

## 开放问题

1. `tool.call.toolview` 的 `ToolCallOwnerProps.block` 中工具结果的具体字段形态（结构化 JSON 还是已扁平化文本）未读源码核实——ui-tool README 提到 "malformed wire card data fall back to flattened Tool result text"，暗示存在结构化 wire card 通道；实现前需读 `packages\client\ui-tool\src` 确认。
2. cytoscape 作为浏览器插件 bundle 的依赖体积（~400KB）是否触碰 modules 的 "build-time bundle purity gate"（modules README），需在 T10 构建配置里验证。

## 证据索引

| 结论 | 证据 |
|---|---|
| apps/web 是 10 行壳 | `apps\web\src\main.ts` L1-10；`apps\web\package.json` description/scripts |
| React18+Vite+TS | `apps\web\package.json` dependencies/devDependencies |
| 插件树+slot 体系 | `packages\client\README.md` 包表格；`packages\client\ui-slots\README.md` register/SlotMap/store 段 |
| dsh.client 动态装载免重建 | `packages\client\modules\README.md` "Node half scans…`dsh.client` packages…`/plugins`" |
| bundle 声明式组合 | `packages\bundle\web-app\README.md` 首段 cordis.patch.yml over dsh-base |
| Definition 注册两步 | `docs\cookbook\adding-a-conversation-node.md` §2 apply 代码块 |
| renderer=普通 React 组件 | 同上 §2 `ReviewNodeView`；§5 第 6 条约束 |
| toolview keyed slot | `packages\client\ui-tool\README.md` "Atomic Tool views" 代码块 |
| ui-tool 生命周期/树 | 同上首段 + "Rendering contract" |
| ignorable 自定义事件 | `packages\core\session\src\types.ts` L414-421；answers/T1 L85 |
| 旧 graph 数据流 | `core\tools\tool_executor.py` L41-99（_extract_graph_data）、L142-149（graph_update emit） |
| 旧组件现状 | `frontend\src\components\GraphPanel.tsx` L2/L64-70；`SkillSteps.tsx` 全文 |
