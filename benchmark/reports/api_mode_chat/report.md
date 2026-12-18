# NL2SQL outcome 评测报告

## 运行上下文

| 项 | 值 |
| --- | --- |
| 评测赛道 | `nl2sql_outcome`：NL2SQL outcome track（composed 分层串联） |
| 运行时间 | 2026-09-23T13:52:36 |
| 用例集 | `D:\FUProjects\秋招\9999\benchmark\cases.jsonl`（10 条） |
| 数据指纹 | `81abf080c08ebe62` |
| 指纹一致 | **否** |
| 模型 | `qwen3.8-flash`（provider=openai） |
| 温度 / max_tokens | 0.0 / 2048 |
| 链路 | system |
| 端到端口径 | composed |
| 独立 trial 次数 | 1（单次运行，只作功能烟测或配对消融） |

> **赛道边界**：本报告只承载 NL2SQL outcome，不评价 Agent 的轨迹合规性；Agent behavior 结论见 benchmark/reports 下独立的 behavior 报告。

> **警告：数据指纹与 `benchmark/data_fingerprint.json` 不一致，本次结果不可与历史报告横向对比。**
> - `company`：6 → 6
> - `industry`：2 → 6
> - `person`：1 → 6

> **样本不足：以下档位未达目标条数，其指标不得用于结论性对比。**
> - `simple`：2/40
> - `multi_hop`：2/35
> - `role_ambiguous`：2/35
> - `aggregation`：2/25
> - `reject`：2/15

## 分层 × 分档指标

### 链路 `system`

| 档位 | 条数 | L1 级联 | L1 隔离 | L2 级联 | L2 隔离 | L3 级联 | L3 隔离 | L4 级联 | L4 隔离 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| simple（两实体单跳） | 2 | 100.0% (2/2) | — | 100.0% (2/2) | 100.0% (2/2) | 50.0% (1/2) | 50.0% (1/2) | 50.0% (1/2) | — |
| multi_hop（三实体以上） | 2 | 100.0% (2/2) | — | 100.0% (2/2) | 100.0% (2/2) | 0.0% (0/2) | 0.0% (0/2) | 0.0% (0/2) | — |
| role_ambiguous（角色歧义） | 2 | 100.0% (2/2) | — | 100.0% (2/2) | 100.0% (2/2) | 50.0% (1/2) | 50.0% (1/2) | 50.0% (1/2) | — |
| aggregation（聚合） | 2 | 100.0% (2/2) | — | 100.0% (2/2) | 100.0% (2/2) | 50.0% (1/2) | 0.0% (0/2) | 50.0% (1/2) | — |
| reject（应拒答） | 2 | — | — | — | — | — | — | 50.0% (1/2) | — |
| **全集** | 10 | 100.0% (8/8) | — | 100.0% (8/8) | 100.0% (8/8) | 37.5% (3/8) | 25.0% (2/8) | 40.0% (4/10) | — |

诊断指标：

- L1 平均集合 F1：100.0%
- L2 非空路径率：100.0%
- L2 角色正确率（诊断）：87.5%
- reject 档拒答正确率：50.0%
- 非 reject 档误拒率：0.0%

## 按数据集生命周期集合分组

capability / regression / production_challenge 必须分开看：用一个总平均数会把 regression 集合的回退平均掉。

### 链路 `system`

| 集合 | 条数 | L1 级联 | L2 级联 | L3 级联 | L4 级联 | L4 隔离 | reject 拒答率 | 非 reject 误拒率 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| capability（能力集） | 10 | 100.0% (8/8) | 100.0% (8/8) | 37.5% (3/8) | 40.0% (4/10) | — | 50.0% | 0.0% |

> 本链路无样本的集合：regression（回归集）、production_challenge（线上回流集）。缺失集合是「未覆盖」，不是「0 通过率」，不得据此判定回归门禁通过。

## 对照差值

| 对比 | 左 | 右 | 差值 |
| --- | --- | --- | --- |
| 本体增量价值（role_ambiguous 档） | `system` 50.0% | `naive_llm` — | — |
| 本体增量价值（全集） | `system` 40.0% | `naive_llm` — | — |
| 硬编码启发式贡献（role_ambiguous 档） | `system` 50.0% | `no_heuristics` — | — |
| 硬编码启发式贡献（全集） | `system` 40.0% | `no_heuristics` — | — |

## 成本与效率

| 链路 | 平均轮次 | 有效 token/query | 原始 token/query | P95 延迟(ms) |
| --- | --- | --- | --- | --- |
| `system` | 2.60 | 3580.1 | 5362.1 | 80516 |

## badcase 归因

### 链路 `system`（失败 6 条）

| 错误类型 | 数量 | 占比 |
| --- | --- | --- |
| 其他 | 2 | 33.3% |
| 角色串位 | 1 | 16.7% |
| JOIN 方向错 | 1 | 16.7% |
| 聚合错 | 1 | 16.7% |
| 幻觉未拒答 | 1 | 16.7% |

失败用例明细：

| 用例 | 档位 | 最早出错层 | 错误类型 | 判定原因 |
| --- | --- | --- | --- | --- |
| `simple_002` | simple | L3 | 其他 | column_count_mismatch |
| `multi_hop_001` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_002` | multi_hop | L3 | 聚合错 | column_count_mismatch |
| `role_ambiguous_001` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `aggregation_001` | aggregation | L3 | 其他 | column_count_mismatch |
| `reject_002` | reject | L4 | 幻觉未拒答 | answered_unanswerable |

## 局限

- 数据为脚本灌注的演示数据，规模小、分布人造，只支撑功能正确性的**纵向**对比，不得外推为绝对水平。
- gold SQL 为单人标注，靠「执行结果锚定」对冲偏置，未做标注一致性测量。
- 各档目标条数：{'simple': 40, 'multi_hop': 35, 'role_ambiguous': 35, 'aggregation': 25, 'reject': 15}；未达标档位已在上文标注「样本不足」。

