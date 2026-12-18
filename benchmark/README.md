# NL2SQL 评测基准

给本体驱动的 NL2SQL 链路（实体抽取 → 语义路径检索 → SQL 生成 → 执行）提供可复现的正确性护栏。

判定基准是 **gold SQL 在固定数据快照上的执行结果集**，不是 SQL 字符串，也不是系统自己产出的检索路径。

## 方法论来源与边界

本 benchmark 不自创一套孤立口径，而是组合采用公开评测中的成熟方法：

| 公开方案 | 采用内容 | 本项目不声称的内容 |
| --- | --- | --- |
| [Spider](https://yale-lily.github.io/spider) / Test Suite Accuracy | 不比较 SQL 字符串，强调可执行语义与未见结构上的泛化 | 当前只有自建供应链 schema，不能与 Spider 榜单直接比较，也不能证明跨域泛化 |
| [BIRD](https://bird-bench.github.io/) / LiveSQLBench | EX、数据库内容与业务知识、难度切片、效率指标、污染控制 | 当前数据量和 schema 复杂度远小于 BIRD，不使用其榜单数字包装本项目效果 |
| [Anthropic Agent Evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) | task/trial/grader/transcript/outcome 分离，能力集与回归集分离，pass@k/pass^k，多 grader 组合 | LLM judge 不替代可确定执行的数据库 outcome grader |
| [LangSmith Evaluation](https://docs.langchain.com/langsmith/evaluation-concepts) | offline/online 闭环、端到端与中间步骤评测、数据集版本化、人工校准 | 采用方法概念，不要求引入 LangSmith SaaS |
| [BFCL](https://gorilla.cs.berkeley.edu/blogs/8_berkeley_function_calling_leaderboard.html) | 工具相关性、参数和类型、可执行调用、多步分类、成本与延迟 | 工具集合和任务分布不同，不复用 BFCL 总分 |
| [τ-bench](https://arxiv.org/abs/2406.12045) | 多轮工具使用、策略遵循、环境最终状态与 pass^k 可靠性 | 当前尚无标准化用户模拟器，Agent behavior track 完成前不宣称 τ-bench 式能力 |

因此报告使用“**方法对齐**”，不用“**分数可比**”。公开 benchmark 负责提供实验范式，本地业务数据与 gold 负责定义真实成功条件。

## 两条评测赛道

### NL2SQL outcome track

使用 `system` / `naive_llm` / `no_heuristics` 三条 composed 链路，回答“生成结果是否正确”以及“本体和启发式是否有增量价值”。主指标是执行结果 EX，辅以误拒率、分档结果、token、轮次和延迟。这一轨对齐 Spider/BIRD 的 outcome 导向。

### Agent behavior track

只评完整 AgentLoop，回答“Agent 是否以合规、稳定的方式完成任务”。grader 分为：

- outcome：数据库最终状态或查询结果是否满足任务，而不是 Agent 是否声称成功
- transcript：工具是否相关、参数是否合法、是否越权、是否无效重试、是否超过轮次预算
- policy：写操作确认、SELECT-only、敏感信息与拒答边界是否满足

轨迹 grader 只检查必要约束，不固定唯一工具顺序。Agent 找到不同但合法的路径，不应被脆弱的轨迹精确匹配判错。AgentLoop 与 composed 结果必须分开报告。

两条赛道在**代码层**强制隔离，而不是只靠文档约定：

- `report.validate_track()` 校验「赛道 ↔ 端到端口径 ↔ 链路组合」是否自洽，不自洽时在发起任何真实调用前
  以退出码 2 失败，且不写任何报告文件（`--l4 agent` 只允许单条 `system` 链路）
- 报告顶层带机读赛道字段：NL2SQL 报告 `"track": "nl2sql_outcome"`，Agent behavior 报告 `"track": "agent_behavior"`
- Agent behavior 报告不输出 composed 的「对照差值」章节，避免把两条轨的数字排进同一张总分表

## 两种实验不能混淆

1. **Paired ablation**：同一次运行内对相同 LLM 请求回放首次响应，用于比较 `system` 与 `no_heuristics`，隔离启发式变量。
2. **Independent reliability**：每条链路至少独立运行 3 次，跨 trial 不回放，报告 pass@1、pass@3、pass^3 和 95% bootstrap 置信区间。

温度 0 不等于确定性。单次结果只能做功能烟测或配对消融，不能证明用户每次调用都稳定。

```powershell
# 独立采样 3 次：每个 trial 新建 LLM 客户端，跨 trial 不复用响应回放
python -m benchmark.run_eval --pipeline system naive_llm no_heuristics --trials 3
```

口径：

- 统计单元是**用例**：先按用例聚合 k 次结果，再对用例取平均，避免多次采样同一题刷高分母
- **pass@k**：某用例前 k 次中至少一次通过 → 记 1
- **pass^k**：某用例前 k 次**全部**通过 → 记 1，表达「次次都过」的稳定性
- 区间为题目维度的 bootstrap 百分位区间，重采样次数与随机种子固定（`benchmark/reliability.py`），报告可复现
- `k` 大于实际采样次数时自动降级为实际次数并在报告标注降级原因，不伪装成 k 次采样
- 主指标表（分层 × 分档）固定取**第 1 个 trial**，以便与历史单次报告逐档比对；该表不能用来断言调用稳定性

区间只反映「题目数有限」带来的抽样不确定性，不含模型版本变化、数据漂移或提示词改动等系统偏差。

## 数据集生命周期

- `capability`：包含当前失败和困难任务，允许低通过率，用于驱动能力提升
- `regression`：已稳定解决的 P0/P1 任务，目标接近 100%，用于发布门禁
- `production_challenge`：从脱敏线上 trace、用户差评、超时与异常工具调用回流，记录来源和首次发现版本

三类集合必须分别报告，不能用一个总平均数掩盖回归。

报告里有独立的「按数据集生命周期集合分组」一节，逐链路给出各集合的 L1–L4 与拒答口径。
**无样本的集合会被显式点名**：缺失是「未覆盖」，不是「0 通过率」，不得据此判定回归门禁通过。
当前 150 条用例全部落在 `capability`，`regression` 与 `production_challenge` 为空集——
回归集要等真实基线跑出来之后，再把稳定通过的用例「毕业」过去并标注 `set`。

## 目录

| 路径 | 说明 |
| --- | --- |
| `cases.jsonl` | 评测用例，每行一条 |
| `gold_results/` | 各用例的 gold 结果集快照，由 `build_gold.py` 生成 |
| `gold_results/_excluded.json` | 执行报错或返回空结果集而被剔除的用例 |
| `data_fingerprint.json` | 数据指纹（各表行数 + 列值校验和） |
| `reports/<timestamp>/` | 单次运行的 `metrics.json` / `predictions.jsonl` / `report.md` |

## 复现一次运行

前置：本地 MySQL 可用，项目根 `.env` 配好 `ONTOLOGY_DB_PASSWORD` 与 `LLM_API_KEY`。

```powershell
# 1. 在独立库复现 2026-09-21 历史基线（首次执行；已有表时会拒绝覆盖）
python scripts/seed_yuyi_db.py --database yuyi_baseline --legacy-baseline
$env:ONTOLOGY_DB_NAME = 'yuyi_baseline'

# 可选：扩展合成数据写入独立库，不参与 benchmark gold truth
python scripts/generate_supply_chain_data.py --database yuyi_synth

# 2. 校验数据指纹；漂移会导致报告标注"不可与历史报告横向对比"
python -m benchmark.fingerprint --check

# 3. 重新生成 gold 快照（改过 cases.jsonl 后必跑）
python -m benchmark.build_gold

# 4. 运行三条 composed 对照链路（不需要后端服务）
python -m benchmark.run_eval --pipeline system naive_llm no_heuristics

# 5. 基线报告：三条链路配对消融 + 3 次独立 trial（额外产出 pass@1/pass@3/pass^3 与区间，耗时与成本 ×3）
python -m benchmark.run_eval --pipeline system naive_llm no_heuristics --trials 3 --out benchmark/reports/baseline_nl2sql
```

`materialize-entity-roles` 与 `declare-derived-relations` 的前置门禁就是第 5 步产出的这份基线报告：
两处改造都要与它逐档对比，确认「全档位不下降」才允许归档。

### 已归档的基线（2026-09-21）

`reports/baseline_nl2sql/` 是首份全量基线：150 条 × 三条 composed 链路 × 1 trial，
模型 `qwen3.8-flash`，数据指纹 `3d1339d22a7b528f`。该目录的 `README.md` 记录元信息、复现命令、
主结果、归因与不可比边界。

**基线结论是负结果，引用时必须如实**：

| 链路 | role_ambiguous | 全集 |
| --- | --- | --- |
| `system` | 11.4% | 53.3% |
| `no_heuristics` | 8.6% | 55.3% |
| `naive_llm`（不注入本体） | **42.9%** | **61.3%** |

本体的检索层是可靠的（`system` 的 L2 路径 100%、L1 实体 88.9%），缺口在两处：
L3 SQL 编译只有 49.6%，以及角色多态没有建模（`role_ambiguous` 档 `L2_role_accuracy` 仅 8.6%，
35 条里 `role_confusion` 占 17 条）。因此不能把「补角色建模」说成「本体整体提升了准确率」——
全集的主要缺口在 SQL 编译环节，与角色建模是两件事。

失败构成进一步印证这一点：`system` 的 70 条失败中 **46% 是列数不匹配**（`naive_llm` 为 29%），
加上行数不符共 64% 属「结果形状」问题，真正的值错误只占 24% —— 失败集中在**列选择**，
而非检索或语义理解。

引用 `naive_llm` 数字时必须同时说明：它的上下文是全部 80 张物理表的 `SHOW CREATE TABLE`
（无注释、无外键），**没有**锁定实体；但它单次调用无级联误差、提示词固定享受前缀缓存红利、
且写 SQL 时直接看到物理列名。详见基线目录的 `README.md`。

常用参数：

- `--only <case_id> ...` 只跑指定用例
- `--kind role_ambiguous` 只跑指定档位
- `--limit 1` 每档最多跑 N 条（快速联调）
- `--l4 composed` 默认值；三条横向对照统一使用分层串联结果（不需要后端服务）
- `--l4 agent` 仅用于诊断真实 AgentLoop；需要后端服务，结果不可与 composed 指标横向比较。
  该口径下只允许单条 `system` 链路，混入其他链路会在开跑前被赛道校验拦下
- `--trials 3` 独立采样 3 次，额外输出 pass@1 / pass@3 / pass^3 与 bootstrap 区间（耗时与成本 ×N）
- `--reliability-k 3` 指定 pass@k / pass^k 的 k；`--bootstrap-resamples 2000` 指定重采样次数（种子固定）
- `--out <dir>` 指定报告目录

## 数据可复现性

灌数脚本的唯一不确定性来源是"当天日期"，已由 `scripts/seed_clock.py` 固定：

- `ONTOLOGY_SEED_DATE`：锚点日期，默认 `2026-09-01`；设为 `today` 回到跟随当天的旧行为（不可复现）
- `ONTOLOGY_SEED`：随机种子，默认 `20260901`

固定 benchmark 数据只保存在 `yuyi`。`generate_supply_chain_data.py` 默认将扩展合成数据写入
`yuyi_synth`，不得把该库用于 gold 快照或正式评测。gold SQL 保留 `id NOT LIKE 'syn\_%'`
作为防御性约束，避免误连到受污染的旧数据环境时静默改变答案。

## 用例格式

```json
{"id": "simple_001", "kind": "simple", "question": "…", "entities_gold": ["企业", "产品"],
 "sql_gold": "SELECT …", "note": "标注理由"}
```

- `kind` ∈ `simple` / `multi_hop` / `role_ambiguous` / `aggregation` / `reject`
- `id` 必须以 `<kind>_` 开头且全局唯一
- `reject` 档的 `entities_gold` 与 `sql_gold` 必须置空，`note` 说明本体为何无法覆盖
- 可选 `path_gold`（仅作 L2 诊断与 L3 隔离口径的输入，**不参与** L4 判定）、`role_pair`、`tags`

标注纪律（对冲"以实现为标准"的偏置）：

1. 先写 `sql_gold` 与 `note`，再补 `question` 与 `entities_gold`
2. 无法独立写出 gold SQL、只能复制系统当前输出的用例，**不收录**
3. gold SQL 返回空结果集的用例判为无效，由 `build_gold.py` 自动剔除

## 三条对照链路

| 链路 | 说明 |
| --- | --- |
| `system` | 默认启发式开启的实体抽取 → 路径检索 → SQL 编译 composed 链路 |
| `naive_llm` | 只给 `SHOW CREATE TABLE` + 问题，直接产出 SQL，不注入任何本体信息 |
| `no_heuristics` | 与 `system` 相同的 composed 编排，但关闭角色剪枝、必经关系约束、销售订单末跳补丁 |

三条链路共用同一模型、温度 0、同一 max_tokens。同一次运行内，完全相同的 LLM 请求回放首次响应，
避免 `system` 与 `no_heuristics` 的差值混入供应商端采样噪声。启发式开关随入参传递，只在评测进程内生效，
不修改本体文件与配置文件（见 `ontology_backend/heuristics.py`）。`--l4 agent` 保留用于诊断真实
AgentLoop 行为，但其工具编排和列选择不同，不参与三条链路的横向结论。

## 分层指标

| 层 | 含义 | 判据 |
| --- | --- | --- |
| L1 | 实体抽取 | 与 `entities_gold` 的 exact match 与集合 F1 |
| L2 | 路径检索 | 非空路径率、与 `path_gold` 一致性、角色正确性（**仅诊断**） |
| L3 | SQL 生成 | 以 gold 路径为输入生成的 SQL 的 Execution Accuracy |
| L4 | 端到端 | 完整链路结果集的 Execution Accuracy |

每层并列输出两种口径：**级联**（用上一层真实输出）与**隔离**（用上一层 gold）。两者差值即误差传播损失。

结果集比对：行序无关（gold SQL 含 `ORDER BY` 时行序敏感）、列序无关、列数必须一致、
浮点按 6 位精度、`NULL` 与空串区分。系统追加的 `__source_*_id` 溯源列在比对前统一剥离。

## 隔离与安全

- 生成的 SQL 执行前过 SELECT-only 校验，非查询语句直接判失败且不建立数据库连接
- 评测运行会关闭语义缓存、计划缓存与经验注入，会话 id 使用 `eval::` 命名空间
- 校验方式：`python scripts/verify_eval_isolation.py`

## 已知局限

- 数据为脚本灌注的演示数据，规模小、分布人造，只支撑功能正确性的**纵向**对比
- gold SQL 为单人标注，靠执行结果锚定对冲偏置，未做标注一致性（IAA）测量
- 当前 150 条均来自一个自建供应链 schema，尚未覆盖 Spider 式跨 schema 泛化
- 双轨已在报告层强制分离，但 Agent behavior 目前是**离线脚本模拟**的控制行为评测（12 场景），
  不覆盖真实 Redis/MCP/数据库、计划缓存命中路径、流式取消与线程竞态；它不是 NL2SQL 准确率
- `production_challenge` 为空集：线上回流与用户模拟器尚未建立，`source` / `first_seen_version`
  字段与校验已就位但无样本
- LLM 存在不确定性；同轮响应回放只用于配对消融，正式可靠性结论必须来自跨 trial 独立调用。
  区间宽度只反映题目数，不覆盖模型版本变化等系统偏差
- 已归档基线只有 1 个 trial，**不含** pass@k 与置信区间；可靠性基线（至少 3 trial）尚未跑
- `metrics.classify_error` 覆盖不足：基线里 `other` 占 `system` 失败的 30%、`naive_llm` 失败的 79%，
  badcase 归因表目前只能作粗筛，不能作为精细化结论
- 评测模型 `qwen3.8-flash` 未配置在 `config/llm.yaml` 的 `cost.models` 价表里，
  `logs/trace.jsonl` 的成本估算会静默为 0（不影响本 benchmark 的 effective_tokens 指标）
