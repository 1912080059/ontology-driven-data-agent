# NL2SQL outcome 评测报告

## 运行上下文

| 项 | 值 |
| --- | --- |
| 评测赛道 | `nl2sql_outcome`：NL2SQL outcome track（composed 分层串联） |
| 运行时间 | 2026-09-21T01:25:09 |
| 用例集 | `D:\FUProjects\秋招\9999\benchmark\cases.jsonl`（150 条） |
| 数据指纹 | `3d1339d22a7b528f` |
| 指纹一致 | 是 |
| 模型 | `qwen3.8-flash`（provider=openai） |
| 温度 / max_tokens | 0.0 / 2048 |
| 链路 | system、naive_llm、no_heuristics |
| 端到端口径 | composed |
| 独立 trial 次数 | 1（单次运行，只作功能烟测或配对消融） |

> **赛道边界**：本报告只承载 NL2SQL outcome，不评价 Agent 的轨迹合规性；Agent behavior 结论见 benchmark/reports 下独立的 behavior 报告。

## 分层 × 分档指标

### 链路 `system`

| 档位 | 条数 | L1 级联 | L1 隔离 | L2 级联 | L2 隔离 | L3 级联 | L3 隔离 | L4 级联 | L4 隔离 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| simple（两实体单跳） | 40 | 100.0% (40/40) | — | 100.0% (40/40) | 100.0% (40/40) | 87.5% (35/40) | 87.5% (35/40) | 87.5% (35/40) | — |
| multi_hop（三实体以上） | 35 | 91.4% (32/35) | — | 100.0% (35/35) | 100.0% (35/35) | 37.1% (13/35) | 34.3% (12/35) | 37.1% (13/35) | — |
| role_ambiguous（角色歧义） | 35 | 74.3% (26/35) | — | 100.0% (35/35) | 100.0% (35/35) | 11.4% (4/35) | 14.3% (5/35) | 11.4% (4/35) | — |
| aggregation（聚合） | 25 | 88.0% (22/25) | — | 100.0% (25/25) | 100.0% (25/25) | 60.0% (15/25) | 76.0% (19/25) | 60.0% (15/25) | — |
| reject（应拒答） | 15 | — | — | — | — | — | — | 86.7% (13/15) | — |
| **全集** | 150 | 88.9% (120/135) | — | 100.0% (135/135) | 100.0% (135/135) | 49.6% (67/135) | 52.6% (71/135) | 53.3% (80/150) | — |

诊断指标：

- L1 平均集合 F1：97.4%
- L2 非空路径率：100.0%
- L2 角色正确率（诊断）：73.3%
- reject 档拒答正确率：86.7%
- 非 reject 档误拒率：4.4%

### 链路 `naive_llm`

| 档位 | 条数 | L1 级联 | L1 隔离 | L2 级联 | L2 隔离 | L3 级联 | L3 隔离 | L4 级联 | L4 隔离 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| simple（两实体单跳） | 40 | — | — | — | — | — | — | 77.5% (31/40) | — |
| multi_hop（三实体以上） | 35 | — | — | — | — | — | — | 51.4% (18/35) | — |
| role_ambiguous（角色歧义） | 35 | — | — | — | — | — | — | 42.9% (15/35) | — |
| aggregation（聚合） | 25 | — | — | — | — | — | — | 56.0% (14/25) | — |
| reject（应拒答） | 15 | — | — | — | — | — | — | 93.3% (14/15) | — |
| **全集** | 150 | — | — | — | — | — | — | 61.3% (92/150) | — |

诊断指标：

- L1 平均集合 F1：—
- L2 非空路径率：—
- L2 角色正确率（诊断）：—
- reject 档拒答正确率：93.3%
- 非 reject 档误拒率：0.7%

### 链路 `no_heuristics`

| 档位 | 条数 | L1 级联 | L1 隔离 | L2 级联 | L2 隔离 | L3 级联 | L3 隔离 | L4 级联 | L4 隔离 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| simple（两实体单跳） | 40 | 100.0% (40/40) | — | 100.0% (40/40) | 100.0% (40/40) | 90.0% (36/40) | 90.0% (36/40) | 90.0% (36/40) | — |
| multi_hop（三实体以上） | 35 | 82.9% (29/35) | — | 100.0% (35/35) | 100.0% (35/35) | 31.4% (11/35) | 28.6% (10/35) | 31.4% (11/35) | — |
| role_ambiguous（角色歧义） | 35 | 74.3% (26/35) | — | 97.1% (34/35) | 100.0% (35/35) | 8.6% (3/35) | 8.6% (3/35) | 8.6% (3/35) | — |
| aggregation（聚合） | 25 | 96.0% (24/25) | — | 96.0% (24/25) | 100.0% (25/25) | 76.0% (19/25) | 80.0% (20/25) | 76.0% (19/25) | — |
| reject（应拒答） | 15 | — | — | — | — | — | — | 93.3% (14/15) | — |
| **全集** | 150 | 88.1% (119/135) | — | 98.5% (133/135) | 100.0% (135/135) | 51.1% (69/135) | 51.1% (69/135) | 55.3% (83/150) | — |

诊断指标：

- L1 平均集合 F1：97.4%
- L2 非空路径率：98.5%
- L2 角色正确率（诊断）：73.3%
- reject 档拒答正确率：93.3%
- 非 reject 档误拒率：10.4%

## 按数据集生命周期集合分组

capability / regression / production_challenge 必须分开看：用一个总平均数会把 regression 集合的回退平均掉。

### 链路 `system`

| 集合 | 条数 | L1 级联 | L2 级联 | L3 级联 | L4 级联 | L4 隔离 | reject 拒答率 | 非 reject 误拒率 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| capability（能力集） | 150 | 88.9% (120/135) | 100.0% (135/135) | 49.6% (67/135) | 53.3% (80/150) | — | 86.7% | 4.4% |

> 本链路无样本的集合：regression（回归集）、production_challenge（线上回流集）。缺失集合是「未覆盖」，不是「0 通过率」，不得据此判定回归门禁通过。

### 链路 `naive_llm`

| 集合 | 条数 | L1 级联 | L2 级联 | L3 级联 | L4 级联 | L4 隔离 | reject 拒答率 | 非 reject 误拒率 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| capability（能力集） | 150 | — | — | — | 61.3% (92/150) | — | 93.3% | 0.7% |

> 本链路无样本的集合：regression（回归集）、production_challenge（线上回流集）。缺失集合是「未覆盖」，不是「0 通过率」，不得据此判定回归门禁通过。

### 链路 `no_heuristics`

| 集合 | 条数 | L1 级联 | L2 级联 | L3 级联 | L4 级联 | L4 隔离 | reject 拒答率 | 非 reject 误拒率 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| capability（能力集） | 150 | 88.1% (119/135) | 98.5% (133/135) | 51.1% (69/135) | 55.3% (83/150) | — | 93.3% | 10.4% |

> 本链路无样本的集合：regression（回归集）、production_challenge（线上回流集）。缺失集合是「未覆盖」，不是「0 通过率」，不得据此判定回归门禁通过。

## 对照差值

| 对比 | 左 | 右 | 差值 |
| --- | --- | --- | --- |
| 本体增量价值（role_ambiguous 档） | `system` 11.4% | `naive_llm` 42.9% | -31.4% |
| 本体增量价值（全集） | `system` 53.3% | `naive_llm` 61.3% | -8.0% |
| 硬编码启发式贡献（role_ambiguous 档） | `system` 11.4% | `no_heuristics` 8.6% | +2.9% |
| 硬编码启发式贡献（全集） | `system` 53.3% | `no_heuristics` 55.3% | -2.0% |

## 成本与效率

| 链路 | 平均轮次 | 有效 token/query | 原始 token/query | P95 延迟(ms) |
| --- | --- | --- | --- | --- |
| `system` | 2.79 | 4022.6 | 6068.6 | 155755 |
| `naive_llm` | 0.99 | 1679.6 | 13337.5 | 50216 |
| `no_heuristics` | 2.71 | 3722.8 | 5810.0 | 245822 |

## badcase 归因

### 链路 `system`（失败 70 条）

| 错误类型 | 数量 | 占比 |
| --- | --- | --- |
| 其他 | 21 | 30.0% |
| 角色串位 | 17 | 24.3% |
| 实体漏抽 | 11 | 15.7% |
| JOIN 方向错 | 7 | 10.0% |
| 误拒 | 6 | 8.6% |
| 实体错抽 | 3 | 4.3% |
| 聚合错 | 3 | 4.3% |
| 幻觉未拒答 | 2 | 2.9% |

失败用例明细：

| 用例 | 档位 | 最早出错层 | 错误类型 | 判定原因 |
| --- | --- | --- | --- | --- |
| `simple_012` | simple | L3 | 其他 | column_count_mismatch |
| `simple_023` | simple | L3 | JOIN 方向错 | row_count_mismatch |
| `simple_027` | simple | L3 | JOIN 方向错 | row_count_mismatch |
| `simple_033` | simple | L3 | 其他 | column_count_mismatch |
| `simple_039` | simple | L3 | 其他 | column_count_mismatch |
| `multi_hop_001` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_002` | multi_hop | L3 | 误拒 | false_refusal |
| `multi_hop_003` | multi_hop | L3 | 聚合错 | column_count_mismatch |
| `multi_hop_005` | multi_hop | L1 | 实体漏抽 | cell_mismatch |
| `multi_hop_008` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_010` | multi_hop | L1 | 实体漏抽 | column_count_mismatch |
| `multi_hop_012` | multi_hop | L3 | 聚合错 | column_count_mismatch |
| `multi_hop_015` | multi_hop | L3 | 其他 | cell_mismatch |
| `multi_hop_016` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_017` | multi_hop | L3 | 聚合错 | column_count_mismatch |
| `multi_hop_018` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_019` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_020` | multi_hop | L1 | 实体错抽 | cell_mismatch |
| `multi_hop_024` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_026` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_028` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_029` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_030` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_031` | multi_hop | L3 | 其他 | cell_mismatch |
| `multi_hop_032` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_033` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_035` | multi_hop | L3 | 其他 | cell_mismatch |
| `role_ambiguous_001` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_002` | role_ambiguous | L1 | 实体漏抽 | row_count_mismatch |
| `role_ambiguous_003` | role_ambiguous | L3 | JOIN 方向错 | row_count_mismatch |
| `role_ambiguous_006` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_007` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_008` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_009` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_010` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_011` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_012` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_013` | role_ambiguous | L1 | 实体漏抽 | column_count_mismatch |
| `role_ambiguous_014` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_015` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_017` | role_ambiguous | L3 | 角色串位 | row_count_mismatch |
| `role_ambiguous_018` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_019` | role_ambiguous | L3 | 角色串位 | row_count_mismatch |
| `role_ambiguous_021` | role_ambiguous | L1 | 实体漏抽 | row_count_mismatch |
| `role_ambiguous_022` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_023` | role_ambiguous | L1 | 实体漏抽 | row_count_mismatch |
| `role_ambiguous_024` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_025` | role_ambiguous | L1 | 误拒 | false_refusal |
| `role_ambiguous_026` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_027` | role_ambiguous | L1 | 实体漏抽 | cell_mismatch |
| `role_ambiguous_028` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_029` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_030` | role_ambiguous | L1 | 实体漏抽 | cell_mismatch |
| `role_ambiguous_031` | role_ambiguous | L1 | 实体错抽 | cell_mismatch |
| `role_ambiguous_032` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_033` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_034` | role_ambiguous | L3 | 角色串位 | row_count_mismatch |
| `role_ambiguous_035` | role_ambiguous | L1 | 实体漏抽 | cell_mismatch |
| `aggregation_002` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_007` | aggregation | L1 | 实体漏抽 | cell_mismatch |
| `aggregation_012` | aggregation | L1 | 实体错抽 | column_count_mismatch |
| `aggregation_016` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_017` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_019` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_020` | aggregation | L1 | 实体漏抽 | cell_mismatch |
| `aggregation_021` | aggregation | L3 | JOIN 方向错 | row_count_mismatch |
| `aggregation_022` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_023` | aggregation | L3 | 其他 | column_count_mismatch |
| `reject_002` | reject | L4 | 幻觉未拒答 | answered_unanswerable |
| `reject_014` | reject | L4 | 幻觉未拒答 | answered_unanswerable |

### 链路 `naive_llm`（失败 58 条）

| 错误类型 | 数量 | 占比 |
| --- | --- | --- |
| 其他 | 46 | 79.3% |
| JOIN 方向错 | 8 | 13.8% |
| 聚合错 | 2 | 3.5% |
| 幻觉未拒答 | 1 | 1.7% |
| 误拒 | 1 | 1.7% |

失败用例明细：

| 用例 | 档位 | 最早出错层 | 错误类型 | 判定原因 |
| --- | --- | --- | --- | --- |
| `simple_002` | simple | L4 | 其他 | column_count_mismatch |
| `simple_016` | simple | L4 | 其他 | cell_mismatch |
| `simple_021` | simple | L4 | 其他 | column_count_mismatch |
| `simple_025` | simple | L4 | 其他 | cell_mismatch |
| `simple_026` | simple | L4 | 其他 | cell_mismatch |
| `simple_028` | simple | L4 | 其他 | cell_mismatch |
| `simple_031` | simple | L4 | 其他 | cell_mismatch |
| `simple_039` | simple | L4 | 其他 | cell_mismatch |
| `simple_040` | simple | L4 | 其他 | cell_mismatch |
| `multi_hop_005` | multi_hop | L4 | 其他 | cell_mismatch |
| `multi_hop_007` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_008` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_010` | multi_hop | L4 | 其他 | cell_mismatch |
| `multi_hop_013` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_014` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_015` | multi_hop | L4 | 其他 | cell_mismatch |
| `multi_hop_016` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_018` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_019` | multi_hop | L4 | 其他 | cell_mismatch |
| `multi_hop_020` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_022` | multi_hop | L4 | 聚合错 | cell_mismatch |
| `multi_hop_024` | multi_hop | L4 | 其他 | cell_mismatch |
| `multi_hop_026` | multi_hop | L4 | 其他 | execution_error: OperationalError: (1054, "Unknown column 'work_order_id' in 'field list'") |
| `multi_hop_029` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_030` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_033` | multi_hop | L4 | 其他 | column_count_mismatch |
| `role_ambiguous_001` | role_ambiguous | L4 | JOIN 方向错 | row_count_mismatch |
| `role_ambiguous_005` | role_ambiguous | L4 | 其他 | cell_mismatch |
| `role_ambiguous_007` | role_ambiguous | L4 | 聚合错 | row_count_mismatch |
| `role_ambiguous_008` | role_ambiguous | L4 | JOIN 方向错 | row_count_mismatch |
| `role_ambiguous_010` | role_ambiguous | L4 | 其他 | column_count_mismatch |
| `role_ambiguous_011` | role_ambiguous | L4 | 其他 | empty_sql |
| `role_ambiguous_015` | role_ambiguous | L4 | 其他 | column_count_mismatch |
| `role_ambiguous_017` | role_ambiguous | L4 | JOIN 方向错 | row_count_mismatch |
| `role_ambiguous_021` | role_ambiguous | L4 | 误拒 | false_refusal |
| `role_ambiguous_022` | role_ambiguous | L4 | JOIN 方向错 | row_count_mismatch |
| `role_ambiguous_023` | role_ambiguous | L4 | 其他 | empty_sql |
| `role_ambiguous_024` | role_ambiguous | L4 | JOIN 方向错 | row_count_mismatch |
| `role_ambiguous_028` | role_ambiguous | L4 | 其他 | cell_mismatch |
| `role_ambiguous_029` | role_ambiguous | L4 | 其他 | column_count_mismatch |
| `role_ambiguous_030` | role_ambiguous | L4 | 其他 | cell_mismatch |
| `role_ambiguous_031` | role_ambiguous | L4 | 其他 | cell_mismatch |
| `role_ambiguous_032` | role_ambiguous | L4 | 其他 | column_count_mismatch |
| `role_ambiguous_033` | role_ambiguous | L4 | 其他 | column_count_mismatch |
| `role_ambiguous_034` | role_ambiguous | L4 | 其他 | cell_mismatch |
| `role_ambiguous_035` | role_ambiguous | L4 | 其他 | cell_mismatch |
| `aggregation_002` | aggregation | L4 | 其他 | cell_mismatch |
| `aggregation_006` | aggregation | L4 | 其他 | cell_mismatch |
| `aggregation_007` | aggregation | L4 | 其他 | cell_mismatch |
| `aggregation_012` | aggregation | L4 | JOIN 方向错 | row_count_mismatch |
| `aggregation_014` | aggregation | L4 | 其他 | cell_mismatch |
| `aggregation_016` | aggregation | L4 | 其他 | cell_mismatch |
| `aggregation_017` | aggregation | L4 | 其他 | cell_mismatch |
| `aggregation_019` | aggregation | L4 | 其他 | cell_mismatch |
| `aggregation_020` | aggregation | L4 | 其他 | cell_mismatch |
| `aggregation_021` | aggregation | L4 | JOIN 方向错 | row_count_mismatch |
| `aggregation_023` | aggregation | L4 | JOIN 方向错 | row_count_mismatch |
| `reject_002` | reject | L4 | 幻觉未拒答 | answered_unanswerable |

### 链路 `no_heuristics`（失败 67 条）

| 错误类型 | 数量 | 占比 |
| --- | --- | --- |
| 其他 | 22 | 32.8% |
| 误拒 | 14 | 20.9% |
| 角色串位 | 13 | 19.4% |
| JOIN 方向错 | 7 | 10.4% |
| 实体漏抽 | 6 | 9.0% |
| 实体错抽 | 3 | 4.5% |
| 聚合错 | 1 | 1.5% |
| 幻觉未拒答 | 1 | 1.5% |

失败用例明细：

| 用例 | 档位 | 最早出错层 | 错误类型 | 判定原因 |
| --- | --- | --- | --- | --- |
| `simple_012` | simple | L3 | 其他 | column_count_mismatch |
| `simple_023` | simple | L3 | JOIN 方向错 | row_count_mismatch |
| `simple_027` | simple | L3 | JOIN 方向错 | row_count_mismatch |
| `simple_039` | simple | L3 | 其他 | column_count_mismatch |
| `multi_hop_001` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_003` | multi_hop | L3 | 聚合错 | column_count_mismatch |
| `multi_hop_004` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_005` | multi_hop | L1 | 实体漏抽 | column_count_mismatch |
| `multi_hop_007` | multi_hop | L1 | 实体漏抽 | cell_mismatch |
| `multi_hop_008` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_010` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_014` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_015` | multi_hop | L3 | 其他 | cell_mismatch |
| `multi_hop_016` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_017` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_018` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_019` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_020` | multi_hop | L1 | 实体错抽 | cell_mismatch |
| `multi_hop_021` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_024` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_026` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_028` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_029` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_030` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_031` | multi_hop | L1 | 实体漏抽 | column_count_mismatch |
| `multi_hop_032` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_033` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_035` | multi_hop | L3 | 其他 | cell_mismatch |
| `role_ambiguous_001` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_003` | role_ambiguous | L3 | JOIN 方向错 | row_count_mismatch |
| `role_ambiguous_006` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_007` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_008` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_009` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_010` | role_ambiguous | L1 | 实体错抽 | column_count_mismatch |
| `role_ambiguous_011` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_012` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_013` | role_ambiguous | L1 | 误拒 | false_refusal |
| `role_ambiguous_014` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `role_ambiguous_015` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_016` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_017` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_018` | role_ambiguous | L3 | 角色串位 | row_count_mismatch |
| `role_ambiguous_019` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_020` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_021` | role_ambiguous | L1 | 误拒 | false_refusal |
| `role_ambiguous_022` | role_ambiguous | L1 | 实体漏抽 | column_count_mismatch |
| `role_ambiguous_023` | role_ambiguous | L1 | 误拒 | false_refusal |
| `role_ambiguous_024` | role_ambiguous | L3 | 角色串位 | row_count_mismatch |
| `role_ambiguous_025` | role_ambiguous | L1 | 误拒 | false_refusal |
| `role_ambiguous_026` | role_ambiguous | L3 | 角色串位 | row_count_mismatch |
| `role_ambiguous_027` | role_ambiguous | L1 | 实体漏抽 | row_count_mismatch |
| `role_ambiguous_028` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_029` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_030` | role_ambiguous | L1 | 实体漏抽 | row_count_mismatch |
| `role_ambiguous_031` | role_ambiguous | L1 | 实体错抽 | row_count_mismatch |
| `role_ambiguous_032` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_033` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_034` | role_ambiguous | L3 | 角色串位 | row_count_mismatch |
| `role_ambiguous_035` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `aggregation_012` | aggregation | L1 | 误拒 | false_refusal |
| `aggregation_014` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_016` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_019` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_021` | aggregation | L3 | JOIN 方向错 | row_count_mismatch |
| `aggregation_025` | aggregation | L3 | 其他 | column_count_mismatch |
| `reject_002` | reject | L4 | 幻觉未拒答 | answered_unanswerable |

## 局限

- 数据为脚本灌注的演示数据，规模小、分布人造，只支撑功能正确性的**纵向**对比，不得外推为绝对水平。
- gold SQL 为单人标注，靠「执行结果锚定」对冲偏置，未做标注一致性测量。
- 各档目标条数：{'simple': 40, 'multi_hop': 35, 'role_ambiguous': 35, 'aggregation': 25, 'reject': 15}；未达标档位已在上文标注「样本不足」。

