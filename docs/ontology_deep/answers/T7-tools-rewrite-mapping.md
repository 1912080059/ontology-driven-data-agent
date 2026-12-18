# T7 答案：ontology 工具全 TS 重写映射表（状态：ACCEPTED，2026-08-17）

> 由调研子代理产出，主对话裁决通过。证据均基于旧项目源码实读。

## 映射表

### 1. 查询sql语句接口.py — execute-sql
- **功能**：接收任意 SQL 字符串，直连 MySQL 执行并返回行集。
- **入口**：`POST /execute-sql`（`run_sql`），核心函数 `execute_sql(sql)`。
- **入参**：`{sql: string}`。**出参**：成功 `{success: true, sql, count, data}`；失败 `{success: false, sql, error}`（异常吞掉，HTTP 恒 200）。
- **读写**：名义读，**实际无任何 SELECT-only 校验**——传 UPDATE/DELETE 也会执行。门控必须按"可写"处理，或重写时加 SELECT-only 门卫（可复用 执行action.py 里 `validate_precondition_sql` 的正则思路）。
- **依赖**：MySQL（本体 30 张业务表）；`db_config.get_db_config()`；每请求新建 pymysql 连接。
- **TS 要点与风险**：mysql2 `pool.query()`；风险① SELECT-only 校验是旧代码固有缺陷，重写必须补；② Python `datetime/Decimal` 序列化差异，mysql2 建议 `dateStrings: true`。

### 2. 根据对象类查询行动类接口.py — queryAction
- **功能**：按实体中文名列表（+可选 action_type）查本体 `action_types`；手写 action 优先，未覆盖的 (对象,动作) 按对象 `write_capability` 声明合成 `__auto__` 候选。
- **入口**：`POST /queryAction`。**入参**：`{entities: List[str], action_type?: str}`（modify 归一化为 update）。**出参**：`{message, data: List[ActionTypeOut]}`；合成候选 `action_id="__auto__"`，参数由 `_synth_auto_parameters` 从 `data_properties`+`updatable_fields` 推导。
- **读写**：读。**依赖**：仅本体 JSON，**每次请求 `load_data()` 重读文件**——为了看见 registerAction 新写入的 action。
- **TS 要点与风险**：迁到 `ctx.ontology` 后不能简单缓存单例，必须提供"注册后失效/重载"语义；`__auto__` 合成逻辑与 执行action.py 的 `get_write_capability` 重复实现了一遍，TS 里应收敛到 ctx.ontology 单份。

### 3. 生成sql.py — generate-sql
- **功能**：按 `valid_paths[0]` 的 nodes+edge_dirs **确定性**拼 JOIN 链（LLM 不参与 JOIN 结构），加 WHERE/聚合/分组，产出一条 MySQL SELECT。
- **入口**：`POST /generate-sql`。**入参**：`{valid_paths, where: [{key:"实体.字段", operator, value}], output, request_type?, group_by=[], aggregations=[{func∈count/sum/avg/max/min, field, alias?}]}`。**出参**：`{code: 200, sql}` 或 `{code: 500, error}`。
- **读写**：纯计算（模块 import 时一次性 `load_ontology` 构建 `name2table/name2id/rel_map`）。**依赖**：本体 JSON；不碰 MySQL。
- **TS 要点与风险**：① `rel_map` 以 `(源ID,目标ID)` 元组为 key，TS 用 `` Map<`${id1}→${id2}`> `` 复合键；② 别名机制 `t0..tn` + 同名实体"企业1/企业2"序号消歧（`alias_of` 正则 `^(.+?)(\d+)$`）必须原样保留，与语义检索角色物化配套；③ 聚合时非聚合 output 自动并入 group_by（ONLY_FULL_GROUP_BY 兼容）；④ `_fmt_scalar` 是字符串拼 SQL 非参数化——短期保留，长期改 `{sql, params}`；⑤ 模块级缓存 → ctx.ontology 化后要接失效通知。

### 4. 语义检索链路接口.py — semantic-retrieval
- **功能**：正反双向关系图 BFS，求覆盖全部输入实体的最短路径；含两条业务补丁（防角色塌缩 + 客户角色物化）。
- **入口**：`POST /semantic-retrieval`，核心 `semantic_retrieval(ontology_json, concepts, max_hops=8)`。
- **入参**：`{entities: List[str]}`。**出参**：`{code, msg, data: {valid_paths: [{nodes, edges, edge_dirs, hops, path}], total_found, input_concepts, note}}`；仅输入实体节点带完整 properties。
- **读写**：读。**依赖**：仅本体 JSON。
- **TS 要点与风险**：① BFS visited 键是 `(节点id, frozenset(已覆盖目标集))`，TS 需 set 序列化为排序字符串做 Map key；② 两条补丁**硬编码中文关系名**（"属于企业客户"/"企业法人代表关系"/"企业经营产品关系"、实体"企业"/"销售订单"），换本体即失效——**不可漏迁**（repo memory 记录过塌缩 bug，这是修复产物）；③ `node_path.count(node_path[-1]) > 1` 重复类型剪枝同为修复一部分。

### 5. 执行action.py — executeAction / undoAction
- **功能**：按 action_id 加载本体 action 定义（或 `__auto__` 自动推导），事务内 precondition→submissionCriteria 校验→执行 rules（createObject/modifyObject/deleteObject/invokeFunction），带写能力门卫、行数上限、undo 快照。
- **入口**：`POST /executeAction`、`POST /undoAction/{log_id}`。
- **入参**：`{action_id, FuncParams, precondition?: {sql: SELECT-only, expect: "empty"|"non_empty"}, request_id?}`；`__auto__` 模式另含 `__object_type_id__`/`__action_type__`。
- **出参**：`{success, action_id, ..., undo_log_ids?, updatable_fields?}`；error_code 枚举：`invalid_precondition`/`precondition_failed`/`too_many_rows`/`write_capability_denied`（软失败 200）。
- **读写**：**写**（INSERT/UPDATE/DELETE + 自动建表 `action_undo_log`）。**依赖**：MySQL 30 张表 + `action_undo_log` + 本体 JSON。
- **关键机制**：`get_conn()` 每请求新建连接 `autocommit=False`，precondition/criteria/快照/写/undo log **全程同一连接同一事务**；`MAX_WRITE_ROWS=1000`；`contextvars` 传 request_id；undoAction 用 `SELECT ... FOR UPDATE` 防重复回滚；`$var`/`$now`/`$uuid` 变量解析。
- **TS 要点与风险**：① 最大单体（约 1200 行），必须 `pool.getConnection()`+`beginTransaction()` 且校验/快照/写同一连接，**不能用 pool.query**；② mysql2 默认 autocommit=true 与 pymysql 相反，事务必须显式 begin；③ contextvars → 显式传参或 AsyncLocalStorage；④ JS 无 Decimal，注意 mysql2 `decimalNumbers`；⑤ undo 快照 JSON 序列化 Date/Buffer 需自定义 replacer；⑥ **写能力门卫（`get_write_capability`：缺省全拒绝）是安全核心，必须先于 rules 原样迁移**。

### 6. 注册action.py — registerAction / objectTypes
- **功能**：动态注册 add/update/delete action 到本体 JSON 文件（自动推导 parameters/submissionCriteria/rules）；另提供对象类型清单。
- **入口**：`POST /registerAction`、`GET /objectTypes`。
- **入参**：`{name, action_type: add|update|delete, object_type_id, parameters?, submissionCriteria?}`。**出参**：`{success, action_id(uuid4去横杠前20位), action_name, message, auto_generated_fields}`。
- **读写**：**写本体 JSON 文件**（`_save_ontology`：tmp 文件+`os.replace` 原子替换），不碰 MySQL。
- **TS 要点与风险**：① 唯一写本体的入口 → `ctx.ontology` 必须提供写 API + 写后失效广播；② `_build_default_rules`/`_build_default_criteria` 与 执行action.py 的 `_build_auto_rules`/`_build_auto_criteria` 近亲重复，TS 合并为一份；③ 保留 tmp+rename 原子性。

### 7. fault_injection.py — 故障注入
- **功能**：按 URL 路径注入 5xx 或延迟，实验设施。规则 `"5xx"` 或 `"timeout[:秒]"`；env `FAULT_INJECT`。
- **TS 要点**：HTTP 中间件形态在"工具进程内化"后**失去挂载点**。dsh 对应物是 `tools/execute` around-dispatch 包装器（adding-a-tool.md 明说其用途是 deadline/retry/metrics 类包装）。建议不迁或最后用 wrapper 重做。

### 8. db_config.py — 连接管理 → mysql2 迁移
- **现状**：从 env/.env 读 `ONTOLOGY_DB_*` 配置；**无连接池**——每请求 `pymysql.connect` 新建用完即关。
- **mysql2 要点**：① `mysql.createPool({..., charset:'utf8mb4', dateStrings:true})` 一次创建；② 读路径 `pool.query()`；写路径必须 `pool.getConnection()`→`beginTransaction`→…→`release`；③ `%s` 占位 → `?`；④ mysql2 默认对象行 = DictCursor 等价；⑤ `ensure_undo_table` 改启动时迁移建表；⑥ 事务必须显式 begin（autocommit 默认相反）。

## 技能层分析

**调用关系**：技能层是后端 HTTP 接口的**薄客户端包装**。`skills/registry.py` 维护 `SKILL_REGISTRY = {技能名: {tool_def, run}}`，`run` 委托各 `skills/*/xxx.py` 的 `Skill.run()`，后者 `requests.post` 打到 ontology_backend。Agent 消费 registry 的 tool_def。

**各技能增值点（差异大）**：
- `SemanticRetrievalSkill.run`：纯透传，零增值。
- `GenerateSqlSkill.run`：增值最多——① `_extract_pushdown_options` 归一化 order_by/limit/page 多种别名；② `_apply_sql_pushdown` 在后端 SQL 尾部**字符串追加** ORDER BY/LIMIT（后端不支持）；③ `_normalize_where` 补缺省 operator；④ valid_paths 为空时抛"句柄失效"引导性错误。
- `FuncExecuteSkill.run`：错误软化——非 2xx 包成 `{success:false, http_status, error, response_body}` 让 LLM 自行调整。
- registry 附加：`inspect_paths` 是纯 Agent 侧工具（句柄缓存机制）；`get_skill_prompt` 按需注入纠错 .md。
- 两处 schema 漂移：generate_sql description 写"NebulaGraph SQL"（实际 MySQL）；where.operator enum 只有 `= > < like` 而后端支持 in/not in。

**去留判断：不需要，扁平化为 dsh 工具。** 依据 adding-a-tool.md：`defineTool` 的 `parameters` 即 tool_def、`execute` 即 run、`ctx.tools.register` 即 registry。增值逻辑去向：① pushdown/归一化 → 并进 TS 版 generate-sql 核心（消灭字符串追加 hack，ORDER BY/LIMIT 成一等参数）；② 错误软化 → 正合 dsh 约定"域内失败表达在 canonical value 里，throw 只留基础设施故障"；③ .md 纠错注入 → description + dsh 运行时参数校验承担；④ path_id 句柄 → semantic-retrieval 工具返回句柄、generate-sql 经共享服务展开。HTTP 一跳整体消失。读写门控：读=semantic-retrieval/generate-sql/queryAction/objectTypes/inspect_paths，写=executeAction/undoAction/registerAction，execute-sql 补 SELECT-only 后归读否则归写。

## 重写顺序

1. **db 连接池模块（mysql2）+ `ctx.ontology` 服务**（并行，无上游依赖）。ctx.ontology 一次性提供：JSON 加载、name↔id/表名/rel_map 索引、write_capability 读取、原子写+失效通知——5 个工具的公共底座。
2. **只读三件套**：execute-sql（+SELECT-only 门卫）、semantic-retrieval（含两条业务补丁）、queryAction+objectTypes。读链路端到端可验证。
3. **generate-sql**（依赖 ontology 索引），并入技能层 pushdown/normalize，补 in/not in。
4. **executeAction + undoAction**（最大工作量：db 事务+写能力门卫+undo log+precondition）。
5. **registerAction**（依赖 ctx.ontology 写 API；放最后才能验证"注册后立即可见"链路）。
6. **故障注入**（可选，`tools/execute` wrapper 重做）。

## 证据索引

旧项目（d:\本体Agent\bentiagent-副本\）：
- ontology_backend\查询sql语句接口.py：`execute_sql`、`run_sql`；全文 42 行无 SELECT-only 校验
- ontology_backend\根据对象类查询行动类接口.py：`query_by_object_type`、`load_data`（每请求重读）、`_normalize_action_type`、`_get_write_capability`、`_synth_auto_parameters`
- ontology_backend\生成sql.py：`gen_sql`、`load_ontology`（模块级缓存）、`alias_of`、`_fmt_scalar`/`_fmt_value`、`AGG_FUNCS`
- ontology_backend\语义检索链路接口.py：`api_semantic_retrieval`、`semantic_retrieval`（BFS visited 键 `(id, frozenset)`、重复类型剪枝、角色物化补丁硬编码）
- ontology_backend\执行action.py：`execute_action_api`、`undo_action_api`、`get_conn`（autocommit=False）、`validate_precondition_sql`、`MAX_WRITE_ROWS`、`_UNDO_TABLE_DDL`、`snapshot_rows_for_write`、`get_write_capability`、`execute_rules`、`invoke_function`、`resolve_value`
- ontology_backend\注册action.py：`register_action`、`list_object_types`、`_build_default_rules`、`_save_ontology`（tmp+os.replace）
- ontology_backend\fault_injection.py：`install_fault_injection`、`fault_middleware`、`_parse_env_rules`
- ontology_backend\db_config.py：`get_db_config`、`_load_root_env`（无池化）
- ontology_backend\SupplyChain（供应链）.json：30 object_types、36 relation_types、8 action_types（脚本实测计数）
- skills\registry.py：`SKILL_REGISTRY`、`_run_inspect_paths_stub`、`get_tools_list`、`get_skill_prompt`
- skills\generate_sql\generate_sql.py：`_extract_pushdown_options`、`_apply_sql_pushdown`、`_normalize_where`
- skills\semantic_retrieval\semantic_retrieval.py：纯透传
- skills\func_execute\func_execute.py：错误软化、透传 precondition/request_id
- config\backend_config.py：`get_backend_base_url`/`build_url`

dsh：docs\cookbook\adding-a-tool.md（`defineTool`/`ctx.tools.register`、schema 自动进 prompt、"throw=isError、域内失败进 canonical value"约定）
