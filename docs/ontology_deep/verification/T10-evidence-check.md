# T10 证据预核验（机器生成，2026-08-17 18:40）

来源：`answers/T10-repo-scaffold.md`

引用共 8 条，问题 0 条。全部通过存在性+行号范围检查。

> 注意：本脚本只验证文件存在与行号在范围内，并给出行内容快照；
> **行内容是否支撑论断，仍需主对话人工判断。**

- ✔ [dsh] `packages\guard\repeat-tool-reminder\package.json`
  L4: "version": "0.1.0-rc.5",
  L5: "publishConfig": {
  L6: "access": "public"
- ✔ [dsh] `packages\llm\llm\package.json`
  L4: "version": "0.1.0-rc.5",
  L5: "publishConfig": {
  L6: "access": "public"
  L3: "description": "Provider-neutral LLM service interface for the DeepSeek Harness",
  L4: "version": "0.1.0-rc.5",
  L5: "publishConfig": {
- ✔ [dsh] `apps\cli\package.json` 存在（无行号引用）
- ✔ [dsh] `docs\development.md`
  L22: ```
  L23: 
  L24: The install also configures worktree-local Lefthook hooks and the `dsh-translation-pairing` Git merge driver through `scripts/install-lefthook.mjs`. The [worktr
- ✔ [dsh] `docs\cookbook\adding-a-package.md` 存在（无行号引用）
- ✔ [dsh] `packages\guard\repeat-tool-reminder\package.json`
  L1: {
  L2: "name": "@deepseek-ai/dsh-repeat-tool-reminder",
  L3: "description": "Repeat-tool-call guard plugin: advisory reminders when an agent loops on identical tool calls",
- ✔ [dsh] `packages\llm\llm\package.json`
  L1: {
  L2: "name": "@deepseek-ai/dsh-llm",
  L3: "description": "Provider-neutral LLM service interface for the DeepSeek Harness",
- ✔ [dsh] `apps\cli\package.json`
  L1: {
  L2: "name": "@deepseek-ai/dsh",
  L3: "description": "dsh CLI: profile boot, plugin management, and the browser UI alias",
