# T3 答案：Cordis 插件开发最小规范（状态：ACCEPTED，2026-08-17）

> 由调研子代理产出，主对话裁决通过。后续所有自研插件照此模板。

## 规范摘要

**包结构**
- 目录：`packages/<group>/<pkg>/`，含 `package.json`、`tsconfig.json`（extends `tsconfig.base.json`，rootDir src，outDir lib/types）、`src/index.ts`、`tests/*.spec.ts`、`README.md`（含强制的 Model Experience / Known Limitations 章节）。
- package.json 不变量（`pnpm run constraints` 强制）：`type: "module"`、`main: "lib/index.js"`、`types: "lib/types/index.d.ts"`、`exports["."]` 指向 lib 产物 + `"./src/*": "./src/*"`（源码模式直读）；`@deepseek-ai/cordis` 同时进 peerDependencies 和 devDependencies（同版本段）；每个 dsh peer 依赖都在 devDependencies 镜像；`@deepseek-ai/schemastery` 放 `dependencies`（运行时验证器）；`files` 仅 `lib/index.js`、`lib/invariant.js`、`lib/types/**/*.d.ts`。
- **无 per-package 构建脚本**：根 `tsdown.config.ts` 以 `workspace: ['vendor/*', 'packages/*/*', 'apps/cli']` 统一构建。
- **`dsh` 字段修正**：普通插件包（如 repeat-tool-reminder）**没有** `dsh` 字段；只有 bundle 包声明 `"dsh": { "bundle": { "patch": "./cordis.patch.yml" } }`，profile 清单声明 `dsh.profile.bundles`，client 插件包声明 `dsh.client`。

**插件入口**
- 三种形态：① 函数插件（最常用）——模块具名导出 `apply(ctx: Context, config: Config)`，可选导出 `name`（诊断标签）、`inject`、`Config`；② 对象插件 `{ name, apply(ctx) }`；③ `Service` 子类。
- 编程式挂载：`ctx.plugin(pluginOrModule, config)` 返回 fiber；fiber 状态机 `PENDING → LOADING → ACTIVE → UNLOADING → DISPOSED`（另有 FAILED）。apply 抛错 = fiber FAILED，fail-loud。

**服务与注入**
- 提供服务：`class GreeterService extends Service { constructor(ctx) { super(ctx, 'greeter') } }`，配套 `declare module '@deepseek-ai/cordis' { interface Context { greeter: GreeterService } }` 类型合并；在 `apply` 里 `ctx.plugin(GreeterService)` 挂载。注册本身是 effect，卸载即摘除。
- 硬依赖：`export const inject = ['greeter']` —— 服务不齐则 fiber 停在 PENDING（不报错不崩溃）；服务运行中消失会级联卸载依赖者，恢复后自动重载。
- 可选依赖：不写 inject，用 `ctx.get('greeter')` 点探测（无提供者返回 undefined）。
- 服务名是全应用扁平命名空间，自研服务须加区分前缀（harness 占用 tools/llm/agents 等裸名）。

**事件**
- 声明：declaration merging `interface Events { 'ns/action'(args, next?): R }`；跨包消费者用 `import type {} from '@deepseek-ai/dsh-tools'` 拉入声明。
- 监听 `ctx.on(name, fn)`（本身是 effect，卸载自动摘）；5 种 dispatch 模式：`emit`（同步广播）/ `parallel` / `serial` / `bail` / `waterfall`。模式是事件公共契约的一部分。
- waterfall = around-middleware：listener 收 `(...args, next)`，只观察/附注者**必须** `await next()` 再折叠自己的结果；不调 next 即为蓄意短路（veto）。真实范式见 repeat-tool-reminder 对 `tools/post-execute` 的处理。

**可逆效果**
- Cordis 未托管的资源（定时器、连接、缓存、watcher）包进 `ctx.effect(() => { acquire; return disposer })`；effect 体在 load 时跑，disposer 在 unload（含 HMR）时自动跑，绝不手动调。
- 已自带 effect 的 API：`ctx.on`、`ctx.plugin`、Service 注册、harness 注册器如 `ctx.tools.register(...)`。
- disposer 逆注册序启动，但多个 async disposer 并发；有顺序要求的清理放同一个 disposer 内 await。

**配置**
- 库是 **schemastery**（`import z from '@deepseek-ai/schemastery'`）。
- 惯用法：同名 `interface Config` + `export const Config: z<Config> = z.object({ field: z.number().default(...) })` —— 类型与运行时校验共名导出；校验失败 fiber 进 FAILED，apply 永不见半配置。schema 校验不到的语义错误在 apply 里再 fail-loud。
- cordis.yml 的 `config` 与 `disabled` 字段支持 `!!js` 表达式；其余元数据保持字面量。

**测试**
- 测试放 `tests/*.spec.ts`，根 vitest.config.ts 的 `testIncludes = ['packages/*/*/tests/**/*.spec.{ts,tsx}', ...]` 自动发现。
- 最小样例结构（照抄 repeat-tool-reminder.spec.ts）：`new Context()` → `await mountAgentLoopTestDependencies(ctx)`（来自 `@deepseek-ai/dsh-agent-loop-testkit`）→ `await ctx.plugin(AgentLoop, { agents: [] })` → `await ctx.plugin(被测插件模块, config)` → 注册 `MockAdapter` 脚本化响应与 `defineContentToolFixture` 假工具 → 驱动 agent、断言 session events。全程无网络。

## 本地插件挂载 cordis.yml 示例

```yaml
# name 是模块说明符：相对路径 或 npm 包名。
# 相对路径始终相对 cordis.yml 所在目录解析（app-boot README 明文）。
# 列表顺序不决定加载序 —— inject 声明的服务依赖决定。

- id: semantic-cache                 # 稳定 id：HMR/patch 按 id diff 行
  name: './plugins/semantic-cache/src/index.ts'   # out-of-tree 本地目录（tsx/源码模式）
  config:
    ttlSeconds: 600
    redisUrl: !!js process.env.SC_REDIS_URL ?? 'redis://localhost:6379'
  # disabled: !!js process.platform === 'win32'   # 每次挂载决策时求值

- id: ontology-guard
  name: '@my-org/dsh-ontology-guard'  # 已 npm 安装/链接的裸包名
```

生产化 out-of-tree 路径：建 profile 目录 `$DSH_HOME/profiles/<name>/`，其 `package.json` 把自研插件写进 `dependencies`、`dsh.profile.bundles` 列 bundle 层序，再在同目录 `cordis.patch.yml` 用 `- insert: [...]` 插行 / 按 id 覆盖 config（patch 整体替换该行 config，不深合并）。

## 语义缓存插件骨架（伪代码模板）

```ts
// packages/<group>/semantic-cache/src/index.ts
import type { Context } from '@deepseek-ai/cordis'
import { Service } from '@deepseek-ai/cordis'
import z from '@deepseek-ai/schemastery'
import type {} from '@deepseek-ai/dsh-llm'      // 拉入事件声明合并

export const name = 'semantic-cache'
export const inject = ['llm']                   // 硬依赖：不在则 PENDING

declare module '@deepseek-ai/cordis' {
  interface Context { semanticCache: SemanticCacheService }
  interface Events {
    'semantic-cache/hit'(key: string): void     // @mode emit
  }
}

export interface Config {
  ttlSeconds?: number
  similarityThreshold?: number
  redisUrl?: string
}
export const Config: z<Config> = z.object({
  ttlSeconds: z.number().default(600),
  similarityThreshold: z.number().default(0.92),
  redisUrl: z.string().default('redis://localhost:6379'),
})

export class SemanticCacheService extends Service {
  constructor(ctx: Context, private config: Config) {
    super(ctx, 'semanticCache')                 // 注册 ctx.semanticCache，是 effect
  }
  async lookup(promptEmbedding: unknown): Promise<unknown | undefined> { /* ... */ }
  async store(key: string, value: unknown): Promise<void> { /* ... */ }
}

export function apply(ctx: Context, config: Config): void {
  if ((config.similarityThreshold as number) <= 0) throw new Error('semantic-cache: invalid threshold')

  ctx.plugin(SemanticCacheService, config)      // 服务子插件，随父卸载

  ctx.effect(() => {                            // 非托管资源 → disposer 自动 unwind
    const client = /* connect(config.redisUrl) */ null
    return () => { /* client.close() */ }
  })

  // 注：T1 结论确定实际拦截挂点是 'llm/stream'（yield 合成 chunk 短路）
  ctx.on('llm/stream', async function* (options, next) {
    const cached = await ctx.semanticCache.lookup(/* embed(options.messages) */ undefined)
    if (cached) { ctx.emit('semantic-cache/hit', ''); yield* /* 合成 chunk 序列 */ []; return }
    yield* next()
  })
}
```

## 证据索引

| 规范点 | 出处 |
|---|---|
| 插件五要义 / effect 总则 / waterfall 纪律 / `!!js` 范围 | docs\cordis-primer.md |
| 三种插件形态、`apply(ctx)` 签名、相对路径挂载 | docs\cordis-tutorial\01-first-plugin.md |
| `ctx.effect()`+disposer、fiber 状态机 | docs\cordis-tutorial\02-lifecycle-and-effects.md |
| `Service` 子类、`declare module`、`inject`、`ctx.get()` | docs\cordis-tutorial\03-services.md |
| `interface Events` 声明合并、5 种 dispatch 模式 | docs\cordis-tutorial\04-events.md |
| schemastery 同名 interface+schema、fail-loud | docs\cordis-tutorial\05-config.md |
| entry 元数据 id/disabled、HMR 按 id diff | docs\cordis-tutorial\06-composition-and-hmr.md |
| `ctx.tools.register(defineTool(...))` 即 effect | docs\cordis-tutorial\07-into-the-harness.md |
| package.json 全部不变量、tsconfig 模板、README 强制章节 | docs\cookbook\adding-a-package.md |
| 真实最小插件样板全文 | packages\guard\repeat-tool-reminder\src\index.ts + package.json |
| 单测样例 | packages\guard\repeat-tool-reminder\tests\repeat-tool-reminder.spec.ts |
| testkit 契约 | packages\test-support\agent-loop-testkit\README.md |
| 统一构建 workspace | tsdown.config.ts |
| bundle patch 真实示例 | packages\bundle\base\package.json、cordis.patch.yml |
| profile 机制、相对路径解析规则 | packages\boot\app-boot\README.md |

**勘误**：讨论文档 §3 曾写"每个包的 package.json 有 dsh 字段"——实测普通插件包无该字段，仅 bundle/client/api 等角色包有（全仓 42 个）。另 cookbook 写 `private: true` 而已发布包实际用 `publishConfig.access: public`，以仓库现行包为准。
