# T10 答案：Ontology_deep 仓库脚手架与 dsh 版本策略（状态：ANSWERED，2026-08-17）

> 调研子代理产出，待主对话裁决。dsh 根：`C:\Users\f50012361\deepseek-harness-master\deepseek-harness-master\`

## Q1 依赖形态裁定：**npm 依赖 @deepseek-ai/*（pin 精确版本），不用 submodule；pnpm patch 仅留作紧急逃生舱**

### 事实：dsh 全家族已发布到 npm registry，但 dist-tag 状态有坑

- 仓库内包一律 `"publishConfig": { "access": "public" }`，非 private：`packages\guard\repeat-tool-reminder\package.json` L4-7（version `0.1.0-rc.5`）、`packages\llm\llm\package.json` L4-7（同）。根 `package.json` L3-5：`"version": "0.1.0-rc.5", "private": true`（只有根不发布）。
- `npm view` 实测（2026-08-17，全部成功，无 404）：

| 包 | latest | 备注 |
|---|---|---|
| `@deepseek-ai/cordis` | 4.0.1 | 框架本体，独立版本线 |
| `@deepseek-ai/schemastery` | 3.18.1 | 同上 |
| `@deepseek-ai/dsh`（CLI，`apps\cli\package.json`，bin=`dsh`） | 0.1.0-rc.6 | latest=next=rc.6，标签健康 |
| `@deepseek-ai/dsh-agent` / `dsh-agent-loop` / `dsh-app-boot` | 0.1.0-rc.6 | 健康 |
| `@deepseek-ai/dsh-llm` / `dsh-tools` / `dsh-session` / `dsh-user-approval` / `dsh-agent-loop-testkit` / `dsh-llm-replay` | **0.0.1-rc.1** | **latest 标签过期**；`npm view @deepseek-ai/dsh-llm dist-tags` → `{ latest: "0.0.1-rc.1", next: "0.1.0-rc.6" }`，versions 列表实含 0.1.0-rc.6 |

**推论**：npm 安装可行，但**绝不能裸 `npm i @deepseek-ai/dsh-llm`（会拿到 0.0.1-rc.1 化石版）**，必须全家族统一 pin `0.1.0-rc.6`（即 `next` tag 所指），否则 peer 范围互相打架。

### 为什么不用 git submodule

- dsh 构建链极重：Host/Client 双 face 聚合（`tsconfig.host.json`/`tsconfig.client.json`），`tsc -b` → `tsdown --env.DSH_BUILD_FACE host` → Typert 反射生成 → client 再来一遍（`docs\development.md` "TypeScript project layout" 节 + 根 `package.json` L22-25 build:lib 脚本）；外加 lefthook 钩子、翻译配对 merge driver、几十个 verify-* 门禁。submodule 意味着把这整套 CI 负担搬进自己仓库。
- `pnpm-workspace.yaml` L1-20 显示 workspace 含 vendor/native/examples/website 等目录，engines 锁 `node ^22.19.0 || >=24`（根 package.json L8-10）——嵌入成本远高于收益。

### pnpm patch 的定位

仅当上游 bug 阻塞且等不到下个 rc 时 `pnpm patch @deepseek-ai/dsh-xxx` 热修，patch 文件进版本库并开 issue 跟踪上游；**不作为常态形态**。另注意：npm 发布物 `files` 只含 `lib/*`（repeat-tool-reminder package.json L29-33），**不含 src**——本地 dsh checkout 要作为只读源码参考保留，供 debug 与调研。

## Q2 仓库布局终稿

```
Ontology_deep/
├─ package.json               # private 根；packageManager pnpm@11.x；engines node ^22.19||>=24（对齐 dsh）
├─ pnpm-workspace.yaml        # packages: ['compat', 'plugins/*']；overrides 强制 @deepseek-ai/* 家族同版
├─ tsconfig.base.json         # 抄 dsh 思路：共享 compilerOptions + paths 指向各包 src
├─ tsconfig.json              # 聚合 references（单 Host face 即可，暂不做 client 聚合，等 T9）
├─ tsdown.config.ts           # 一份统管：workspace: ['compat','plugins/*']
├─ vitest.config.ts           # testIncludes = ['plugins/*/tests/**/*.spec.ts', 'compat/tests/**']
├─ cordis.yml                 # 【开发态组合】官方插件(npm 裸名) + 自研插件(相对路径 './plugins/x/src/index.ts' 源码模式)
├─ profiles/
│  └─ ontology/               # 【生产态】T3 已确认机制：package.json（dependencies 列自研包 + dsh.profile.bundles 列 bundle 层序）
│     └─ cordis.patch.yml     #   insert 自研插件行 / 按 id 覆盖官方插件 config（patch 整体替换 config，不深合并）
├─ compat/                    # @ontology/dsh-compat 适配层（见 Q3），独立 workspace 包
├─ plugins/                   # 自研插件，每包遵守 T3 包结构不变量（package.json/tsconfig/src/tests/README）
│  ├─ semantic-cache/         # llm/stream 短路（T1）
│  ├─ plan-shortcircuit/      # llm/stream 短路 + yield tool-call 变体（T1）
│  ├─ ontology-guard/         # tools/pre-execute → ctx.approval ask（T2/T5）
│  ├─ budget-policy/          # T6
│  ├─ experience/             # T8
│  ├─ ctx-ontology/           # 公共底座服务（T7）
│  └─ ontology-tools/         # 8 个 TS 工具注册（T7）
├─ ontology/                  # 本体 JSON 资产（SupplyChain.json 等），ctx-ontology 从此加载
├─ web/                       # 占位，形态等 T9 裁决（若结论是"纯插件注入节点"，则并入 plugins/client-* 并加 tsconfig.client 面）
└─ offline/README.md          # 指向旧仓库 finetune/ 的说明，不迁入运行时
```

对草案的修订点：
1. **新增 `compat/`**（Q3）与 **`profiles/ontology/`**——后者是 T3 确认的生产 out-of-tree 挂载正道（`$DSH_HOME/profiles/<name>/` 或 `dsh --profile` 指到本目录），根 `cordis.yml` 只服务本地开发（相对路径相对 cordis.yml 解析，app-boot README 明文）。
2. **plugins/ 平铺一层**即可，不必抄 dsh 的 `packages/<group>/<pkg>` 两层（那是 42 包大仓的分组需要；tsdown `workspace` glob 改一层照样工作）。
3. **web/ 暂缓建骨架**，仅留占位目录+README；若 T9 选 client 插件路线，需要引入 `tsconfig.base.client.json` 双 face——到时再加，不预建。
4. `ontology/` 与 `plugins/` 分离：JSON 是数据资产不是代码，路径经 ctx-ontology 的 config 注入（cordis.yml `config` 支持 `!!js` 表达式取 env）。

## Q3 compat 适配层设计

**目标**：developer preview 下 dsh 破坏性变更的爆炸半径压缩到一个包。

- 建 `compat/`（包名 `@ontology/dsh-compat`），**唯一**允许直接 `import '@deepseek-ai/*'` 的自研包；它 re-export 我们全部接触面：
  - 类型/值：`Context`、`Service`、schemastery `z`、`StreamChunk`、`GenerateOptions`、`PreStepDecision`、`PreToolDecision`、`ToolDefinition`、approval 相关类型；
  - 薄工具函数：`makeSyntheticStream()`（封装 T1 的 block-start→block-end→usage→finish chunk 序列）、`askApproval()`（封装 pre-execute 返回 `{kind:'ask'}` 形态）、`defineOntologyTool()`（包 `ctx.tools.register`）；
  - 事件名字符串常量（`EV_LLM_STREAM = 'llm/stream'` 等），避免魔法串散落。
- 其余插件包 package.json 只声明 `@ontology/dsh-compat`（workspace:）+ `@deepseek-ai/cordis`（peer，declaration merging 需要）；配 oxlint/eslint `no-restricted-imports` 禁止 plugins/ 直 import `@deepseek-ai/dsh-*`。
- **不可收窄的例外（如实承认）**：① `declare module '@deepseek-ai/cordis'` 的 Context/Events 声明合并必须指向真实模块 id，compat 代理不了；② 跨包事件声明的 `import type {} from '@deepseek-ai/dsh-llm'` 副作用导入——集中写在 compat 的 `index.ts` 顶部统一 re-trigger，插件侧 `import type {} from '@ontology/dsh-compat'` 即可。
- compat 自带**金丝雀测试**：`tests/surface.spec.ts` 用 testkit 起最小 loop，断言 chunk 序列 shape、`llm/stream`/`tools/pre-execute` 签名可编译、approval 三态存在。dsh 升级后先跑它——签名漂移在 compat 一处爆，而不是七个插件各爆一次。

## Q4 pnpm workspace + tsdown 最小构建配置

**抄哪份最省事**：根 `tsdown.config.ts`（全文仅 30 行）+ `repeat-tool-reminder` 的 package.json/tsconfig（T3 已定为模板）+ `docs\cookbook\adding-a-package.md` §1 的 tsconfig 模板。**不要抄**的部分：Typert 插件（typertPlugin，反射生成是 dsh 内部需求）、双 face DSH_BUILD_FACE 分支、`tsc -b` 先行 emit 再 tsdown 消费 lib/types 的两段式。

最小配置要点：
```ts
// tsdown.config.ts —— 单遍出 js+dts，无需 dsh 的 tsc-first 两段式
export default defineConfig({
  workspace: ['compat', 'plugins/*'],   // dsh 原文：workspace: ['vendor/*','packages/*/*','apps/cli']（tsdown.config.ts L20）
  entry: ['src/index.ts'],
  format: ['esm'], platform: 'node', target: 'es2024', fixedExtension: false,  // 照抄 L23-26
  dts: true,        // dsh 设 false（L27，dts 由 tsc 出）；我们无 Typert，直接 tsdown 出 dts
  clean: false,
})
```
- 每包 package.json 沿 T3 不变量（`type:module`、`main lib/index.js`、`exports["."]` + `"./src/*"` 源码直读、cordis 进 peer+dev、schemastery 进 dependencies）；但 `private: true` 即可——我们不发 npm，cookbook 的 files/publint 约束整段可免。
- **开发态零构建**：cordis.yml 挂 `./plugins/x/src/index.ts` 走源码模式（`"./src/*"` export + tsx），tsdown 只服务生产 profile 安装形态。
- 测试：vitest + `@deepseek-ai/dsh-agent-loop-testkit`（`mountAgentLoopTestDependencies` + MockAdapter，T3 已验，全程无网络）。
- 根脚本仅需：`build`(tsdown)、`test`(vitest run)、`typecheck`(tsc -b)。dsh 的 constraints/hygiene/几十个 verify-* 门禁全部不搬。

## Q5 锁版本与升级节奏（developer preview 前提）

1. **全家族精确 pin**：所有 `@deepseek-ai/dsh-*` 与 `@deepseek-ai/dsh` CLI 统一 `"0.1.0-rc.6"`（对齐 `next` dist-tag），`@deepseek-ai/cordis` pin `4.0.1`、`@deepseek-ai/schemastery` pin `3.18.1`。**禁用 `^`/`~`**，并在根 pnpm-workspace.yaml 加 `overrides: { '@deepseek-ai/dsh-*': '0.1.0-rc.6' }` 防传递依赖漂移。
2. **永远无视 `latest` tag**（实测半数包 latest 停在 0.0.1-rc.1 化石版）；安装/升级只看 `next` 或显式版本号。
3. **升级节奏**：按 rc 跳（rc.6→rc.7…），每次升级 = 全家族原子 bump（禁止混 rc）→ 跑 compat 金丝雀 → 跑全插件测试 → 读 dsh 变更说明。preview 期建议**滞后一个 rc**（等下个 rc 出了再升上一个），除非急需的修复/特性落在最新 rc。
4. lockfile（pnpm-lock.yaml）必须提交；renovate/dependabot 对 `@deepseek-ai/*` 关闭自动升级。
5. 本地 dsh checkout 固定到与 pin 版本对应的 tag/commit，作为只读源码参考（npm 包不发 src）。

## 证据索引

| 结论 | 出处 |
|---|---|
| 包均发布、publishConfig public、版本 0.1.0-rc.5 | `packages\guard\repeat-tool-reminder\package.json` L1-7、`packages\llm\llm\package.json` L1-7 |
| 根 private，仅根不发布 | 根 `package.json` L3-5 |
| npm 实测版本与 dist-tags（latest 化石 / next=rc.6） | `npm view` 输出（本文件 Q1 表格，2026-08-17 实测） |
| CLI 包名 `@deepseek-ai/dsh`、bin=dsh | `apps\cli\package.json` L1-16 |
| dsh 构建链两段式/双 face/Typert（不抄的理由） | `docs\development.md` "TypeScript project layout" 节、根 package.json L22-25 |
| workspace glob 与 tsdown 参数 | `tsdown.config.ts` L18-29、`pnpm-workspace.yaml` L1-20 |
| engines node ^22.19、pnpm@11.7.0 | 根 `package.json` L7-10 |
| 包结构不变量、tsconfig 模板、`private: true` 措辞 | `docs\cookbook\adding-a-package.md` §1 |
| profile + cordis.patch.yml 生产挂载、相对路径解析、源码模式 | answers/T3（已 ACCEPTED）|
| overrides 用法先例 | `pnpm-workspace.yaml` L27-29（cosmokit/schemastery link 覆盖） |

**开放问题**：① rc 之间 dsh 是否保证 session log 格式兼容未见文档承诺，升级前需抽验旧 session 可重放；② `web/` 最终形态等 T9；③ npm 包无 src，`"./src/*"` export 在 npm 安装形态下不可用——生产 profile 必须走 lib 产物，dev 源码模式仅限本仓库内相对路径挂载。
