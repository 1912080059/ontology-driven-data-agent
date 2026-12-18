# T4 证据预核验（机器生成，2026-08-17 18:41）

来源：`answers/T4-semantic-cache-design.md`

引用共 30 条，问题 0 条。全部通过存在性+行号范围检查。

> 注意：本脚本只验证文件存在与行号在范围内，并给出行内容快照；
> **行内容是否支撑论断，仍需主对话人工判断。**

- ✔ [dsh] `packages\llm\llm\src\types.ts`
  L349: sessionId?: Branded<'SessionId'>
- ✔ [dsh] `packages\core\tools\src\index.ts`
  L325: readonly agent?: Agent
  L361: readonly agent?: Agent
- ✔ [dsh] `packages\core\agent\src\runtime-types.ts`
  L66: readonly id: SessionId
  L67: /** The provider route and model this agent's requests use. */
  L68: readonly options: AgentOptions
- ✔ [old] `core/storage/cache.py`
  L73: def from_config(cls, config: dict[str, Any] | None) -> "SemanticCache":
- ✔ [old] `core/agent/cache.py`
  L63: return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:16]
  L64: 
  L65: def _semantic_cache_match(self, session_id: str, question: str, embedding: list[float] | None) -> dict | None:
- ✔ [dsh] `packages\core\session\src\index.ts`
  L1081: fork(source: SessionForkSource, boundary?: number, childSessionId?: SessionId): Session {
- ✔ [dsh] `packages\storage\storage\README.md` 存在（无行号引用）
- ✔ [dsh] `packages\storage\storage\src\backend.ts`
  L30: export interface KvFacet {
  L31: /**
  L32: * Open one unit, creating it when the medium holds no trace of it yet
- ✔ [dsh] `packages\storage\storage-domain\README.md` 存在（无行号引用）
- ✔ [old] `core/storage/cache.py`
  L73: def from_config(cls, config: dict[str, Any] | None) -> "SemanticCache":
  L74: cfg = config or {}
- ✔ [old] `config/llm.yaml` 存在（无行号引用）
- ✔ [old] `core/storage/cache.py`
  L9: # ── 操作意图分类（补丁 A）───────────────────────────────────────────
  L10: # embedding 相似度无法区分操作意图（"查询/删除"替换后相似度仍达 0.99），
  L11: # 因此在相似度命中后叠加正交的意图一致性校验。
- ✔ [old] `core/storage/cache.py`
  L13: WRITE_VERBS: tuple[str, ...] = (
  L14: # 宽匹配单字动词：覆盖 删除/删掉/删了、修改/改成/改一下 等口语化变体
  L15: "删", "改",
- ✔ [old] `core/agent/cache.py`
  L88: self.semantic_cache.set(
  L89: session_id=session_id,
  L90: question=question,
  L128: data = cls._get_obj_value(response, "data", [])
- ✔ [dsh] `packages\core\tools\src\index.ts` 存在（无行号引用）
- ✔ [old] `core/agent/cache.py`
  L107: embedding_cfg = {
  L108: **self._runtime_cfg,
  L109: "provider": self._semantic_cfg.get("embedding_provider", self._runtime_cfg.get("provider", "openai")),
- ✔ [old] `core/agent/cache.py`
  L25: def _check_recent_answer(self, question: str) -> str | None:
  L26: """
  L27: 在最近消息中查找相同问题的文本答案。
- ✔ [old] `core/agent/cache.py`
  L136: return [float(value) for value in embedding]
  L137: except (TypeError, ValueError):
  L138: return None
- ✔ [old] `core/agent/cache.py`
  L78: session_id: str,
  L79: question: str,
  L80: answer: str,
- ✔ [old] `core/agent/cache.py`
  L18: # 上下文缓存：检查最近多少条消息内的历史答案
- ✔ [dsh] `packages\llm\llm\src\types.ts`
  L320: export interface GenerateOptions {
  L321: /** Registered provider route selecting the adapter instance. */
  L322: provider: string
  L349: sessionId?: Branded<'SessionId'>
  L355: purpose?: 'compaction' | 'session-title'
- ✔ [dsh] `packages\core\tools\src\index.ts`
  L152: 'tools/pre-execute'(this: Scoped<ToolRuntime>, exec: ToolExecution, next: () => Promise<PreToolDecision>): Promise<PreToolDecision>
  L175: 'tools/post-execute'(this: Scoped<ToolRuntime>, exec: ToolExecution, result: Readonly<ToolExecutionResult>, next: () => Promise<PostToolDecision>): Promise<Post
- ✔ [dsh] `packages\core\tools\src\index.ts`
  L197: 'tools/result'(this: Scoped<ToolRuntime>, exec: Readonly<ToolExecution>, result: Readonly<ToolExecutionResult>): undefined
- ✔ [dsh] `packages\core\tools\src\index.ts`
  L325: readonly agent?: Agent
  L361: readonly agent?: Agent
  L556: export interface ToolExecutionSuccess {
  L557: readonly isError: false
  L558: /** Execution-local canonical value; deliberately omitted from durable events. */
- ✔ [dsh] `packages\storage\storage\README.md`
  L30: 
  L31: - **`kv` is the only data shape** — backends currently have one facet to implement.
  L32: - **Forms resolve lazily** — reading `ctx.storage.domain` before the domain plugin mounts throws `form-not-mounted`; assemblies order plugins accordingly (misco
- ✔ [old] `core/storage/cache.py`
  L13: WRITE_VERBS: tuple[str, ...] = (
  L14: # 宽匹配单字动词：覆盖 删除/删掉/删了、修改/改成/改一下 等口语化变体
  L15: "删", "改",
- ✔ [old] `core/storage/cache.py`
  L95: ) -> dict[str, Any] | None:
  L96: if not self.enabled:
  L97: return None
- ✔ [old] `core/storage/cache.py`
  L147: intent = classify_intent(question)
  L148: # ── 写路径隔离（补丁 B 纵深防御）：WRITE 意图的问答对不进缓存 ──
  L149: if intent == INTENT_WRITE:
- ✔ [old] `core/agent/cache.py`
  L88: self.semantic_cache.set(
  L89: session_id=session_id,
  L90: question=question,
- ✔ [old] `core/storage/cache.py`
  L171: 
  L172: def stats(self) -> dict[str, Any]:
  L173: with self._lock:
