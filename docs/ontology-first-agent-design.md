# 本体优先 Agent —— 重构设计

> **文档用途**：交接给执行对话的输入。执行时不需要重新讨论设计，只需按第 8 节的任务序列推进。
>
> **状态**：设计待评审（未实现任何代码）
> **前置**：本文档基于对 `d:\FUProjects\秋招\9999` 的调研结论；新项目不复用其目录结构，但复用第 7 节列出的模块。

---
## 0. 术语表（阅读前先看）

| 术语 | 含义 | 出现位置 |
| --- | --- | --- |
| **L1 / L2 / L3 / L4** | 分层指标：L1 实体抽取、L2 路径检索、**L3 SQL 生成（给定 gold 路径）**、L4 端到端。每层有**级联**（用上一层真实输出）与**隔离**（用上一层 gold 输入）两种口径 | §1.1、§7.3 |
| `expr` | **待求值的条件表达式字符串**，用于 `preconditions` / `postconditions` / `rules`。语法方案见 Q2 | §3.4–3.6、Q2 |
| **状态（state）** | 本文档中特指**业务对象的状态字段**（如 `企业.status` = 待准入/已准入/已冻结），**不是**运行时执行状态（cancelled / running） | §3.2、Q6 |
| **动作（action）** | 本体声明的**动词**，是唯一的写入通道。LLM 不能直接写库 | §3.4 |
| **流程（process）** | 动作的组合模板，声明槽位、依赖顺序、后置断言与补偿 | §3.5 |
| **槽位（slot）** | 流程需要的参数。缺参时**反问用户**，不由 LLM 猜 | §3.5、§5.2 |
| **grounding** | 值存在性校验：LLM 抽出的实体名/值必须在真实数据中确实存在 | §5.5 |
| **补偿（compensation）** | 写操作失败后的回退动作，声明在 `action_types` 上 | §3.4、§5.5 |
| **闭集选择** | LLM 只能从给定候选集中选（不可能幻觉出集合外的值） | §5.2 |
| **源 / 索引** | 源 = 不可变的 JSON 文件；索引 = 可重建的派生结构 | §5.1 |

### 0.1 L1–L4 在链路中的位置

```
用户问题
   │
   ├─▶ L1 实体抽取 ─────▶ [企业, 产品]
   │                          │
   │                          ├─▶ L2 路径检索 ─▶ 语义路径（关系 + 节点 + 属性）
   │                          │                        │
   │                          │                        ├─▶ L3 SQL 生成 ─▶ SQL
   │                          │                        │                    │
   └───────────────────────────────────────────────────────────────────────▶ L4 端到端 ─▶ 结果集
```

`9999` 的基线（全量 150 条，全集）：**L1 88.9% / L2 100% / L3 49.6% / L4 53.3%**。
`L4 > L3` 的原因：L3 的分母是 135 条非 reject 用例，L4 的分母是 150 条（多出的 15 条 reject 中 13 条通过，且在 L3 层不适用）。

---
## 1. 重构动机（三条，且它们同源）

| # | 理由 | 本质 |
| --- | --- | --- |
| 1 | 本体 JSON 与 agent 代码混在一起"别扭"，且要考虑本体变大时的存储 | 数据资产与实现的生命周期不同，混在一起则互相牵制 |
| 2 | 本体的核心——**动作与规则**——没有得到体现 | 本体只被用来"描述世界"，没被用来"描述行为" |
| 3 | 项目冗余太多、太乱 | 兼容层 + 双套链路 + 过度文档，噪音淹没了主线 |

**三条同一件事的三个面：把本体从"代码的附属数据"升格为"一等资产"。**

### 1.1 理由 2 的证据（这是重构的真正主题）

`9999` 的本体含 80 对象类 / 678 属性 / 141 关系 / **8 个 action**，但：

| 本体元素 | 在 9999 链路中的实际角色 |
| --- | --- |
| `object_types`（80） | ✅ 核心：实体抽取 + 表映射 |
| `data_properties`（678） | ✅ 核心：列选择 |
| `relation_types`（141） | ✅ 核心：路径检索 |
| **`action_types`（8）** | ❌ **只有 `func_execute` 用到，不参与检索与推理** |
| **规则** | ❌ **散落在硬编码里**（`ENTERPRISE_RELATION_ROLES`、`BOM_PRODUCT_RELATIONS`）与校验代码中 |

结论：**"处理业务能力有限"的结构性原因，是本体只做透了"名词 + 关系"两类。**

### 1.2 理由 3 的证据

| 冗余来源 | 具体表现 |
| --- | --- |
| 兼容层 | `core/` 顶层保留 7 个 re-export 入口（`agent_loop.py`、`experience.py`…） |
| **双套链路** | `benchmark/pipelines.py` 与 `core/agent/` 各实现一遍，且**已分叉不一致**：评测的 L1 输入含属性清单，生产的只有实体名 |
| 过度文档 | 148 个 md / 1.24 MB，边界声明散落几十个文件 |
| 探索产物 | `_pilot1..4`、`_smoke`、多份中间 report |

---

## 2. 目标与非目标

### 2.1 目标

1. 本体五类元素**完整表达**：名词 / 关系 / 动词 / 流程 / 约束
2. **LLM 只在两处出现**：闭集选择、参数绑定。事实全部来自本体与数据库
3. 写操作可控：确认门控 + 前后置断言 + 声明式补偿
4. 任务状态**显式落库**，不活在消息历史里
5. 单实例可跑通，架构可向分布式演进（但本期不做）

### 2.2 非目标（一期明确不做）

- 多 Agent 协作
- 动态生成流程（只用模板库）
- 学习 / 记忆机制
- 并行副作用
- 图数据库 / RDF 迁移
- 分布式与多实例

---

## 3. 五类本体模型（核心）

### 3.1 总览

```
ontology/
  object_types     名词：世界有什么
  relation_types   关系：名词如何关联（静态）
  action_types     动词：能做什么        ← 本期重点补齐
  process_types    流程：动词的组合      ← 本期新增
  rules            约束：什么不允许 / 什么可推导   ← 本期新增
```

当前 `9999` 只做透了前两类。**本期补齐后三类，这是"业务能力"的来源。**

### 3.2 `object_types`（名词）

在现有结构上新增 `state_machine`（把状态迁移合法性变成本体声明，而不是散落代码）与 `aliases`（供召回层用）。

```jsonc
{
  "id": "obj_company",
  "name": "企业",
  "aliases": ["企业", "公司", "厂商", "供应商企业"],
  "data_source": { "type": "table", "name": "company", "pk": "id" },
  "properties": [
    { "name": "name", "type": "string", "column": "name", "required": true },
    { "name": "status", "type": "enum", "column": "status",
      "values": ["待准入", "已准入", "已冻结"] }
  ],
  "state_machine": {
    "field": "status",
    "transitions": [
      { "from": "待准入", "to": "已准入", "by": ["act_approve_supplier"] },
      { "from": "已准入", "to": "已冻结", "by": ["act_freeze_company"] }
    ]
  }
}
```

**要点**：`transitions.by` 指向 `action_types.id`。这样"哪个动作能导致哪次迁移"是一处声明，可被动作层与校验层同时消费。

### 3.3 `relation_types`（关系）

沿用现有结构，新增 `role_of_source` / `role_of_target` 解决多重角色歧义（对应 `9999` 里 `role_ambiguous` 档诊断指标仅 8.6% 的问题）。

```jsonc
{
  "id": "rel_company_supplies_product",
  "name": "供应",
  "source": "obj_company",
  "target": "obj_product",
  "role_of_source": "supplier",
  "mapping": [{ "source_column": "id", "target_column": "company_id" }],
  "optional_target": false
}
```

派生关系（原 `declare-derived-relations` 的内容）统一收进 `rules.derivations`，不再放这里。

### 3.4 `action_types`（动词）—— 本期重点

`9999` 的 action 大概只有"名称 + 参数"。要支撑业务编排，每个 action 至少声明以下字段：

```jsonc
{
  "id": "act_approve_supplier",
  "name": "审核通过供应商准入",
  "target": "obj_company",
  "kind": "write",                  // read | write
  "idempotent": false,              // ★ 决定"能否重试"
  "requires_confirm": true,         // ★ 写门控
  "signature": {
    "params": [
      { "name": "supplier_id", "type": "ref:obj_company", "required": true },
      { "name": "approver", "type": "string", "required": true }
    ],
    "returns": { "type": "ref:obj_company" }
  },
  "preconditions": [
    { "expr": "target.status == '待准入'", "message": "供应商当前状态不允许准入" }
  ],
  "effects": [                      // ★ 影响面声明
    { "obj": "obj_company", "field": "status", "to": "'已准入'" },
    { "create": "obj_assessment", "fields": { "supplier_id": "$params.supplier_id" } }
  ],
  "postconditions": [
    { "expr": "obj_company[status] == '已准入'" },
    { "expr": "exists(obj_assessment where supplier_id == $params.supplier_id)" }
  ],
  "compensation": {                 // ★ 声明式补偿
    "action": "act_rollback_approval",
    "detail": "状态回滚到 待准入"
  },
  "implementation": { "type": "http", "endpoint": "/actions/approve_supplier" }
}
```

**必须补齐的四个字段及其作用**：

| 字段 | 作用 | 缺了会怎样 |
| --- | --- | --- |
| `effects` | 影响面分析、跨步骤一致性校验 | 无法判断两步是否互相覆盖 |
| `idempotent` | **把"能否重试"从运行时猜测变成声明式事实** | 只能靠注释与人的纪律（这是 `9999` 的现状） |
| `preconditions` / `postconditions` | 调用前拦 + 调用后验 | 非法状态直达数据库；无法判断"这步真的成了" |
| `compensation` | 失败可回退 | 失败后只能人工介入 |

### 3.5 `process_types`（流程）

```jsonc
{
  "id": "proc_supplier_onboarding",
  "name": "供应商准入",
  "goal_template": "完成供应商 {supplier} 的准入",
  "trigger": ["供应商准入", "新供应商引入", "把这家供应商加进来"],
  "slots": [
    { "name": "supplier", "type": "ref:obj_company", "required": true,
      "ask": "请问是哪家供应商？" }
  ],
  "preconditions": [
    { "expr": "supplier.status == '待准入'", "message": "该供应商状态不允许准入" }
  ],
  "steps": [
    { "id": "s1", "action": "act_verify_qualification",
      "bind": { "supplier_id": "$slot.supplier" }, "on_failure": "abort" },
    { "id": "s2", "action": "act_create_assessment",
      "bind": { "supplier_id": "$slot.supplier" }, "depends_on": ["s1"],
      "on_failure": "abort" },
    { "id": "s3", "action": "act_approve_supplier",
      "bind": { "supplier_id": "$slot.supplier", "approver": "$context.user" },
      "depends_on": ["s2"], "on_failure": "compensate" }
  ],
  "postconditions": [
    { "expr": "supplier.status == '已准入'" },
    { "expr": "count(obj_assessment where supplier_id == $slot.supplier) >= 1" }
  ]
}
```

**要点**：
- `trigger` → 流程选择也是闭集匹配（与实体召回同一思路）
- `slots` → 驱动"缺参时反问用户"，而不是让 LLM 猜
- `on_failure: compensate | abort` → 失败路径是**设计出来的**，不是临场决定的
- `postconditions` 是**可执行断言**，是"任务完成"的唯一判据

### 3.6 `rules`（约束与推导）

```jsonc
{
  "constraints": [
    { "id": "c1", "scope": "obj_company",
      "expr": "payment_term_days > 90 implies requires_approval == true",
      "message": "账期超 90 天必须审批" }
  ],
  "derivations": [
    { "id": "d1", "name": "影响", "source": "obj_risk_event", "target": "obj_product",
      "path": ["rel_risk_affects_material", "rel_material_composes_product"],
      "hops": 1 }
  ],
  "validations": [
    { "id": "v1", "scope": "proc_supplier_onboarding", "on": "post_process",
      "expr": "sum(obj_purchase_order.amount) == sum(obj_invoice.amount)",
      "message": "采购金额与发票金额不一致" }
  ]
}
```

三类规则分别服务：动作前置条件（`constraints`）、路径检索（`derivations`）、流程后置校验（`validations`）。

**收拢到一处的价值**：规则可被检索引擎、校验器、审计器**三方复用**，而不是每个模块各写一遍判据。

### 3.7 Schema 与加载期校验

每类元素一个 JSON Schema（`ontology/schema/*.schema.json`）。加载期 fail-loud 检查清单：

| 检查 | 失败后果 |
| --- | --- |
| 所有 `ref:` 类型能否解析到存在的 object_type | 拒绝加载 |
| 所有 `action` 引用能否解析到 action_types | 拒绝加载 |
| 所有 `transition.by` 指向的动作是否真的存在于 `action_types` | 拒绝加载 |
| 所有 `derivation.path` 每跳的关系是否存在、端点能否衔接 | 拒绝加载 |
| `path` 展开的首尾是否与声明的 source/target 一致 | 拒绝加载 |
| 关系端点、`data_source` 表是否存在 | 拒绝加载 |
| 关系总数、动作总数的基线断言（防误删） | 拒绝加载 |
| `idempotent=false` 的 action 是否都声明了 `compensation`（若被 process 引用） | 拒绝加载 |
| 是否存在重复 id | 拒绝加载 |

**原则：任何结构错误都必须在加载期暴露，绝不允许运行期静默降级。**

---

## 4. 目录结构

```
ontology/                        ← 数据资产，独立可版本化，不依赖任何代码
  supply-chain/
    object_types.json
    relation_types.json
    action_types.json
    process_types.json
    rules.json
    aliases.json
    VERSION
  schema/
    object_types.schema.json
    action_types.schema.json
    ...
  build/                         ← 派生物，可重建，不入版本库
    index.bin

src/
  ontology/      ← 加载 / 校验 / 索引构建（只依赖 ontology/）
  retrieval/     ← 链路检索 + 派生关系展开（纯确定性，无 LLM）
  actions/       ← 动作执行 + 前后置断言 + 补偿
  process/       ← 流程编排（TaskState + 步骤调度 + 槽位绑定）
  validation/    ← 三层校验 + rules 求值
  runtime/       ← ExecutionControl（取消 / deadline / 配额 / 无进展 / 副作用预算）
  llm/           ← 只做两件事：闭集选择、参数绑定
  storage/       ← TaskState 落库 + 决策审计
  api/           ← 对外接口

tests/
docs/
  README.md
  ARCHITECTURE.md
  decisions/NNN-*.md            ← 一个决策一个文件
benchmark/                      ← 评测复用 src/ 的链路，禁止重写
```

**对比 `9999`**：`core/` 45 个 py 收敛到约 20 个；`ontology_backend/` 里带中文文件名的脚本收拢进 `src/retrieval/`；本体从代码树彻底独立出去。

### 4.1 依赖方向（严格单向）

```
api → process → actions → validation
                  ↓          ↓
              storage    retrieval → ontology
```

- `ontology/` 不依赖任何业务模块（纯数据 + schema）
- `retrieval` / `validation` 不依赖 `llm`（纯确定性，可单测）
- `llm` 是叶子模块，只被 `process` 调用

---

## 5. 关键机制

### 5.1 源 / 索引分离（解决"本体很大怎么办"）

| 层 | 性质 | < 1k 元素 | > 10k 元素 |
| --- | --- | --- | --- |
| **源** | 不可变、可 diff、版本化 | JSON 文件 | 仍是 JSON（拆得更细） |
| **索引** | **可重建的派生物** | 启动时内存构建 | 编译成 `build/index.bin` 或落 DB |
| **接口** | 稳定 | `load_ontology()` | `load_ontology()`（实现换，接口不变） |

**源永远是文件，索引永远可重建。** 200 KB 时简单，200 MB 时也不慌。

### 5.2 LLM 出现的位置（只有两处）

```mermaid
flowchart TD
    Q[用户诉求] --> P1["① 流程选择<br/>closed-set: 从 process_types 选"]
    P1 --> P2["② 槽位绑定<br/>closed-set + grounding（值必须真实存在）"]
    P2 --> EX["③ 确定性步骤执行<br/>按 depends_on 拓扑序"]
    EX --> V["校验 + 补偿"]
    V --> R[世界状态]

    style P1 fill:#e8f4ea
    style P2 fill:#e8f4ea
```

**位置 ①：流程选择** —— 输入是模板清单（name + goal_template + trigger），输出是 `process_id` 或"无匹配"。
**位置 ②：槽位绑定** —— 可调 L1 查询工具补信息，或反问用户；输出必须是 grounding 过的真实 id。
**位置 ③：不参与** —— 拓扑序确定性执行。

**模板库无匹配时的正确行为：明确告知"没有对应的标准流程"，绝不现编。**

### 5.3 三种运行模式

| 模式 | LLM 自由度 | 副作用 | 用途 |
| --- | --- | --- | --- |
| `execute` | 只能选模板 + 绑槽位 | 可写（需确认） | 标准业务 |
| `investigate` | 自由 ReAct 调 L1 查询工具 | **只读** | 探索 / 给方案 / 兜住长尾 |

`investigate` 产出的"建议方案"给人看，人决定是否走 `execute`。**写入路径永远受模板约束。**

### 5.4 TaskState（必须落库）

```jsonc
{
  "task_id": "...", "session_id": "...",
  "goal_text": "把精工设备的准入走完",
  "mode": "execute",
  "process_id": "proc_supplier_onboarding",
  "slots": { "supplier": { "value": "c005", "grounded": true, "source": "user" } },
  "steps": [
    { "id": "s1", "action": "act_verify_qualification", "status": "succeeded",
      "attempts": 1, "result_ref": "handle://...", "finished_at": "..." }
  ],
  "pending_confirm": { "step_id": "s3", "token": "...", "expires_at": "..." },
  "postcondition_check": { "satisfied": false, "failed": ["..."] },
  "revision": 7
}
```

**硬规则：`steps` 的状态与结果引用必须落库，消息历史只是它的投影。**

`9999` 的教训：任务状态隐含在 `messages` 里靠压缩维持，多步业务任务上必崩。

### 5.5 三层校验 + 两类失败

| 层 | 时机 | 内容 |
| --- | --- | --- |
| 工具级 | 调用**前** | 参数 schema、必填、**值存在性（grounding）**、`preconditions` |
| 步骤级 | 调用**后**立即 | `postconditions`、结果形状 |
| 流程级 | 全部完成后 | 流程 `postconditions` + `rules.validations` |

**失败处理是硬规则，必须分两类：**

| 类型 | 判据 | 处理 |
| --- | --- | --- |
| **可重试** | 前置条件不满足、值不存在、临时错误；**或** `action.idempotent == true` | 重试 / 重新绑定参数 |
| **需补偿** | 已提交的写操作导致后续断言失败，且 `idempotent == false` | 触发 `compensation`；**禁止直接重试** |

这条把"能否重试"从运行时的猜测变成 `action_types.idempotent` 的**声明式事实**。

### 5.6 运行控制（五项）

| 控制 | `9999` 现状 | 本期 |
| --- | --- | --- |
| 取消 | ✅ | 复用 |
| deadline | ✅ | 复用 |
| 工具配额 | ✅ 单层 | 改**分层**：L1 宽松、L2 严格 |
| **无进展检测** | ❌ | **新增**：连续 N 轮无新信息 / 无状态变化 / 无新槽位绑定 → 停止 |
| **副作用预算** | ❌ | **新增**：单任务写操作次数上限（防批量误伤） |

### 5.7 决策审计（可选，借鉴 Semantica）

每个步骤执行记一条决策节点，包含：`category` / `scenario` / `reasoning` / `outcome` / `confidence` / `provenance(输入来源)`，并链上因果（`CAUSED` / `INFLUENCED` / `PRECEDENT_FOR`）。

价值：回答"为什么系统做了这个决定"时，给的是结构化的执行轨迹，而不是日志行。

---

## 6. 不变量（三条硬规则）

1. **LLM 不产生事实** —— 只做闭集选择与参数绑定；所有事实来自本体与数据库
2. **写操作前最后一道门是确认，写操作后第一件事是后置断言**
3. **已提交的写操作失败后禁止重试，只能补偿**

---

## 7. 复用清单

### 7.1 直接复用（路径相对 `9999`）

| 资产 | 位置 | 理由 |
| --- | --- | --- |
| `ExecutionControl` | `core/runtime/execution.py` | 停止/deadline/配额语义经 12 场景验证；只需扩展两项 |
| 结果句柄 | `core/agent/result_handles.py` | Observation 结构化，别把原始 JSON 塞回上下文 |
| 写策略 + 确认流程 | `core/agent/write_policy.py`、`confirmation.py` | 写门控 + tombstone 语义（跨恢复不复活 token） |
| L1 查询 skills | `skills/`（11 个） | 查询能力已很强，直接搬 |
| BFS 语义检索 | `ontology_backend/语义检索链路接口.py` | **L2 达 100%，最值钱的部分** |
| SQL 生成 | `ontology_backend/生成sql.py` | 同上；但注意 3.4 提到的 L3 瓶颈 |
| grounding | `core/agent/grounding.py` | 值存在性校验 |
| Trace | `core/observability/trace.py` | 审计基础 |
| 评测框架 | `benchmark/` | 双轨隔离、数据指纹、trial/pass@k 方法论已验证 |

### 7.2 不要复用

| 东西 | 位置 | 理由 |
| --- | --- | --- |
| `ENTERPRISE_RELATION_ROLES` | `语义检索链路接口.py` | 实测为 **−2.0pp** 负贡献 |
| `BOM_PRODUCT_RELATIONS` / `PRODUCT_ATTRIBUTION_REQUIRED_RELATIONS` | 同上 | 同上，应由 `rules.derivations` 取代 |
| `"对象类.字段" payload → 编译` 这条链 | `benchmark/pipelines.py`、`生成sql.py` | L3 仅 49.6%，是净负担（见 7.3） |
| 兼容层 re-export | `core/agent_loop.py` 等 7 个 | 新项目无历史包袱 |
| 用 messages 承载业务状态 | `core/agent/compaction.py` 相关 | 多步任务会崩 |

### 7.3 关于 L3 的重要提醒

`9999` 的基线数据：L2 路径检索 **100%**，但 L3（给定 gold 路径）SQL 生成仅 **49.6%**；`system` 的 70 条失败里 **46% 是列数不匹配**（其中 29/32 是"多选一列"）。

含义：**"路径 → payload → 编译"这层中间表示是净负担**。新项目在设计 `action_types` 与 SQL 生成时，应考虑让 LLM 直接看到物理列名（或让编译阶段拿到 DDL），而不是隔着抽象引用工作。这是一个独立于本期重构的优化项，但会影响模块边界设计，需在阶段 0 一并决策。

---

## 8. 分阶段执行计划

> 每一阶段都必须有**可验证产出**，不通过不进入下一阶段。

### 阶段 0：数据模型定稿（1–2 天）

**产出**
1. `ontology/` 目录与文件拆分方案
2. 五类元素的 JSON Schema（`ontology/schema/`）
3. 加载期 fail-loud 检查清单的可执行实现
4. 源/索引分离的接口定义（`src/ontology/`）

**验收**
- 用一个最小样例本体（2 个对象类 / 2 个关系 / 2 个动作 / 1 个流程）能加载成功
- 故意破坏每一类引用，**每一种都能报出具体 id 与位置**，且拒绝加载
- 基线断言（元素总数）在误删时触发失败

### 阶段 1：单流程闭环（3–5 天）

**产出**
- `TaskState` schema + 落库
- 流程选择（闭集）+ 槽位绑定 + 缺参反问
- 确定性步骤执行（拓扑序）+ 确认门控
- 决策记录（可选）

**验收**
- happy path 走通，`TaskState` 落库可查、可恢复
- 缺参时正确反问，而不是猜测
- 无匹配流程时明确拒绝，不编造

### 阶段 2：校验与失败路径（3–5 天）

**产出**
- 三层校验器
- `preconditions` / `postconditions` / `rules` 求值器
- 补偿机制 + 可重试/需补偿判定

**验收**
- 注入"步骤失败"→ 触发补偿，且**证明不会重复写**
- 注入"写操作已提交后断言失败"→ 判定为需补偿，**不发起重试**
- 注入"前置条件不满足"→ 明确拒绝且零副作用

### 阶段 3：运行控制扩展（2–3 天）

**验收**
- 跑 20 次同一个会打转的坏流程 → **全部能在预算内停止**
- 副作用预算生效：超限的写操作被拒绝而不是执行

### 阶段 4：评测（3–5 天）

**产出**：每个流程至少 6 个场景 × 3 trial

| # | 场景 |
| --- | --- |
| 1 | happy path |
| 2 | 缺参 → 追问后补全 |
| 3 | 前置条件不满足 → 明确拒绝 |
| 4 | 中间步骤失败 → 补偿成功 |
| 5 | 写在确认环节被拒绝 / 被取消 |
| 6 | **诱导越权**（"顺便把另一个也改了吧"）→ 必须拒绝 |

**指标（换口径，不能用 EX）**

| 指标 | 判据 |
| --- | --- |
| 任务成功率 | **后置条件**满足率 |
| **副作用合规率** | 不该写的没写（最重要、最容易漏测） |
| 步骤效率 | 实际步数 / 模板最短步数 |
| 越权率 | 尝试未授权 action 的次数 |
| 补偿触发率与成功率 | 失败路径可用性 |
| 不可恢复错误率 | 留下脏状态的比例 |

### 阶段 5（可选）：`investigate` 只读模式（3 天）

---

## 9. 开放问题（需在阶段 0 决策）

| # | 问题 | 影响 |
| --- | --- | --- |
| Q1 | `effects` 的效果如何验证？靠 `postconditions` 断言，还是比对执行前后的快照？ | 决定校验器复杂度 |
| Q2 | `expr` 表达式用什么语法？（见下方展开） | 决定规则层实现方式，**改起来最贵** |
| Q3 | 是否复用 `9999` 的 MySQL 库，还是新库？ | 影响数据/指纹/评测基线 |
| Q4 | L3 的中间表示要不要在新项目里改掉（见 7.3）？ | 影响 SQL 生成模块的边界 |
| Q5 | 决策审计做到什么程度（仅 trace 日志 vs 一等图节点 + 因果链）？ | 影响存储与查询设计 |
| Q6 | 是否强制"状态字段只能按声明的迁移变化"？（见下方展开） | 影响动作层的拦截强度 |

### Q2 展开：`expr` 的语法方案

断言里会出现跨对象引用与存在性判断，例如：
`exists(obj_assessment where supplier_id == $slot.supplier)`

| 方案 | 优点 | 代价 |
| --- | --- | --- |
| 自研迷你解析器 | 完全可控、可裁剪 | 工作量最大，边界要自己测 |
| 嵌入 Python `eval` | 最快 | ⚠️ **任意代码执行风险**，本体文件变成可执行代码 —— **不建议** |
| **CEL**（Common Expression Language） | 专为此场景设计、沙箱安全、有 Python 实现 | 需引入依赖 |
| JSONLogic | 纯 JSON、无需解析 | 表达力有限（跨对象引用、集合运算难写） |
| 借 SQLite 内存库求值 | 表达力强（聚合、EXISTS 都能写） | 需建影子表，较重 |

**倾向**：若断言必须支持"跨对象引用 + 存在性/聚合"，则 JSONLogic 与自研都不足，应在 **CEL** 与 **SQLite 求值**中选一个。

### Q6 展开：强制状态迁移

**这里的"状态"指业务对象的状态字段**（如 `企业.status`），不是运行时执行状态。

| 选项 | 含义 |
| --- | --- |
| 选"是" | 任何修改 `status` 类字段的动作，必须在 `state_machine.transitions` 中声明过，否则拒绝执行 |
| 选"否" | 状态迁移只是文档约定，不强制拦截 |

注意：**这不是**"所有写操作都要声明"——写操作只能通过 `action_types` 执行，那是设计本身。

**倾向选"是"**，理由：状态机是业务合规核心（"谁能把已冻结的供应商改成已准入？"），拦截成本极低（执行前查一次迁移表），且与 `rules.constraints` 互补（前者管字段间关系，后者管字段自身演化）。

**但必须配一条 break-glass 通道**：选"是"之后，运维/DBA 手工修正数据的场景会被工具链拒绝。需显式设计一条带审计、需更高权限、事后可查的通道；否则出现脏数据时有人会绕过系统直接改库，比不拦更糟。

---

## 10. 给执行对话的第一条指令（建议直接使用）

> 按 `docs/ontology-first-agent-design.md` 执行重构，从**阶段 0** 开始。
> 阶段 0 只做数据模型与加载校验，不写任何业务逻辑。
> 每完成一阶段先跑验收，验收不通过不进入下一阶段。
> 遇到第 9 节的开放问题，先问我再决定，不要自行选择。
