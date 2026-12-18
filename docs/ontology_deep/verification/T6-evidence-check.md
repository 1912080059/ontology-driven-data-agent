# T6 证据预核验（机器生成，2026-08-17 18:52）

> **历史阅读提示**：下方源码摘录内的相对链接属于外部 dsh 历史路径，在本仓库不可直接跳转；原摘录保留，核验边界与当前对照入口见 [README.md](README.md)。

来源：`answers/T6-budget-gap-analysis.md`

引用共 18 条，问题 0 条。全部通过存在性+行号范围检查。

> 注意：本脚本只验证文件存在与行号在范围内，并给出行内容快照；
> **行内容是否支撑论断，仍需主对话人工判断。**

- ✔ [dsh] `docs\capability-seams.md`
  ```text
  L416: | `ctx.tokenMeter` | `core` | [`token-meter`](../packages/llm/token-meter) | - | [`compaction-basic`](../packages/compaction/compaction-basic) | - | Owns isolat
  ```
- ✔ [dsh] `packages\llm\llm\src\types.ts`
  L130: * Counts are DISJOINT: `inputTokens` is uncached input only; cached input is
  L131: * reported separately as `cacheReadTokens`/`cacheWriteTokens` (billed input =
  L132: * sum of the three). Adapters whose providers fold cache hits into a total
- ✔ [dsh] `docs\subsystems\llm-streaming.md`
  L246: Per-call token accounting. Counts are **disjoint**: `inputTokens` is uncached input only; cached input is reported separately, and billed input is the sum of th
- ✔ [dsh] `packages\llm\llm\src\retry-policy.ts`
  L16: const DEFAULT_MAX_DELAY_MS = 10_000
  L17: const DEFAULT_JITTER_RATIO = 0.1
  L18: const DEFAULT_RETRYABLE_CODES = Object.freeze([
- ✔ [dsh] `packages\llm\llm-retry\README.md`
  L7: Each provider adapter owns an optional nested `retryPolicy`, captured when its route registers on `ctx.llm` and carried with each call that reaches that registr
- ✔ [dsh] `packages\core\agent\src\runtime-types.ts`
  L233: * Replace the frozen call configuration. `await next()` yields the config
  L234: * the machine would use (agent options on the first request, the logged
  L235: * header afterwards); return a replacement to switch. Model-visible
- ✔ [dsh] `packages\llm\llm\src\call-config.ts`
  L23: export interface LlmCallConfig {
  L24: provider: string
  L25: model: string
- ✔ [old] `core\runtime\model_fallback.py`
  L52: return False
  L53: if error.code in {"LLM_TIMEOUT", "LLM_RATE_LIMIT", "LLM_MODEL_UNAVAILABLE", "LLM_SERVER_ERROR", "LLM_ERROR"}:
  L54: return True
- ✔ [dsh] `docs\capability-seams.md`
  ```text
  L425: | `ctx.sessionTelemetry` | `seam` | [`session-telemetry`](../packages/session/session-telemetry) | [`session-telemetry-otel`](../packages/session/session-teleme
  ```
- ✔ [old] `config\llm.yaml`
  L18: cost_per_1k_prompt: 0.001
  L19: cost_per_1k_prompt_cache_hit: 0.00002
  L20: cost_per_1k_completion: 0.002
- ✔ [dsh] `packages\llm\token-meter\src\index.ts`
  L74: export class TokenMeter extends Service {
  L75: // Schemastery preserves untrusted loader keys on an empty object schema;
  L76: // the public type excludes settings while validateConfigKeys rejects them.
  L68: interface Context {
  L69: tokenMeter: TokenMeter
  L70: }
- ✔ [dsh] `packages\llm\llm-retry\README.md` 存在（无行号引用）
- ✔ [dsh] `packages\llm\llm\src\retry-policy.ts`
  L14: const DEFAULT_MAX_RETRIES = 2
  L15: const DEFAULT_INITIAL_DELAY_MS = 500
  L16: const DEFAULT_MAX_DELAY_MS = 10_000
- ✔ [dsh] `docs\subsystems\llm-streaming.md`
  L244: ## `TokenUsage`
  L245: 
  L246: Per-call token accounting. Counts are **disjoint**: `inputTokens` is uncached input only; cached input is reported separately, and billed input is the sum of th
- ✔ [dsh] `docs\subsystems\llm-streaming.md`
  L164: * assembled block. Adapters emit usage before the terminal finish and nothing
  L208: - **`usage` before `finish`, nothing after `finish`.** Defer both to the provider's end-of-stream marker so a trailing usage-only chunk can't violate the orderi
- ✔ [old] `core\runtime\budget.py`
  L19: self.enabled = bool(cfg.get("enabled", True))
  L20: self.soft_limit = int(cfg.get("soft_limit", 20_000) or 20_000)
  L21: self.hard_limit = int(cfg.get("hard_limit", 60_000) or 60_000)
  L44: return BudgetResult("ok", model)
  L45: if self.total_tokens >= self.max_limit:
  L46: return BudgetResult("blocked", model, "当前会话已达到 token 上限，请开启新会话")
  L63: usage 无缓存字段（网关不透传）时退化为按 total_tokens 全额计数。
  L64: """
  L65: total = int(usage.get("total_tokens", 0) or 0)
  L84: return 0
  L85: ascii_chars = sum(1 for char in normalized if ord(char) < 128)
  L86: non_ascii_chars = len(normalized) - ascii_chars
- ✔ [old] `core\runtime\model_fallback.py`
  L33: def build_model_chain(cfg: dict[str, Any]) -> list[dict[str, Any]]:
  L34: primary_keys = ("provider", "base_url", "api_key", "model", "timeout", "verify_ssl", "azure_endpoint", "azure_api_version")
  L35: primary = {key: cfg.get(key) for key in primary_keys if key in cfg}
  L52: return False
  L53: if error.code in {"LLM_TIMEOUT", "LLM_RATE_LIMIT", "LLM_MODEL_UNAVAILABLE", "LLM_SERVER_ERROR", "LLM_ERROR"}:
  L54: return True
- ✔ [old] `config\llm.yaml`
  L56: budget:
  L57: enabled: true
  L58: soft_limit: 100000    # dsv4 便宜，警告线放宽；单请求约 50~60k，soft 到达说明会话已跑过 2 次完整链路
  L17: # deepseek-v4-flash 官方标价（人民币/1k token）：输入未命中 ¥1/M、输入缓存命中 ¥0.02/M、输出 ¥2/M
  L18: cost_per_1k_prompt: 0.001
  L19: cost_per_1k_prompt_cache_hit: 0.00002
