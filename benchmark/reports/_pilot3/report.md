# NL2SQL 评测报告

## 运行上下文

| 项 | 值 |
| --- | --- |
| 运行时间 | 2026-09-07T16:41:04 |
| 用例集 | `D:\本体Agent\bentiagent\benchmark\cases.jsonl`（30 条） |
| 数据指纹 | `3d1339d22a7b528f` |
| 指纹一致 | 是 |
| 模型 | `deepseek-v4-flash-0731`（provider=openai_compatible） |
| 温度 / max_tokens | 0.0 / 2048 |
| 链路 | system、naive_llm、no_heuristics |
| 端到端口径 | composed |

> **样本不足：以下档位未达目标条数，其指标不得用于结论性对比。**
> - `simple`：6/40
> - `multi_hop`：6/35
> - `role_ambiguous`：6/35
> - `aggregation`：6/25
> - `reject`：6/15

## 分层 × 分档指标

### 链路 `system`

| 档位 | 条数 | L1 级联 | L1 隔离 | L2 级联 | L2 隔离 | L3 级联 | L3 隔离 | L4 级联 | L4 隔离 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| simple（两实体单跳） | 6 | 100.0% (6/6) | — | 100.0% (6/6) | 100.0% (6/6) | 100.0% (6/6) | 83.3% (5/6) | 100.0% (6/6) | — |
| multi_hop（三实体以上） | 6 | 66.7% (4/6) | — | 100.0% (6/6) | 100.0% (6/6) | 50.0% (3/6) | 50.0% (3/6) | 50.0% (3/6) | — |
| role_ambiguous（角色歧义） | 6 | 50.0% (3/6) | — | 83.3% (5/6) | 100.0% (6/6) | 0.0% (0/6) | 50.0% (3/6) | 0.0% (0/6) | — |
| aggregation（聚合） | 6 | 100.0% (6/6) | — | 100.0% (6/6) | 100.0% (6/6) | 50.0% (3/6) | 66.7% (4/6) | 50.0% (3/6) | — |
| reject（应拒答） | 6 | — | — | — | — | — | — | 83.3% (5/6) | — |
| **全集** | 30 | 79.2% (19/24) | — | 95.8% (23/24) | 100.0% (24/24) | 50.0% (12/24) | 62.5% (15/24) | 56.7% (17/30) | — |

诊断指标：

- L1 平均集合 F1：92.0%
- L2 非空路径率：95.8%
- L2 角色正确率（诊断）：70.8%
- reject 档拒答正确率：83.3%
- 非 reject 档误拒率：16.7%

### 链路 `naive_llm`

| 档位 | 条数 | L1 级联 | L1 隔离 | L2 级联 | L2 隔离 | L3 级联 | L3 隔离 | L4 级联 | L4 隔离 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| simple（两实体单跳） | 6 | — | — | — | — | — | — | 83.3% (5/6) | — |
| multi_hop（三实体以上） | 6 | — | — | — | — | — | — | 66.7% (4/6) | — |
| role_ambiguous（角色歧义） | 6 | — | — | — | — | — | — | 83.3% (5/6) | — |
| aggregation（聚合） | 6 | — | — | — | — | — | — | 66.7% (4/6) | — |
| reject（应拒答） | 6 | — | — | — | — | — | — | 83.3% (5/6) | — |
| **全集** | 30 | — | — | — | — | — | — | 76.7% (23/30) | — |

诊断指标：

- L1 平均集合 F1：—
- L2 非空路径率：—
- L2 角色正确率（诊断）：—
- reject 档拒答正确率：83.3%
- 非 reject 档误拒率：0.0%

### 链路 `no_heuristics`

| 档位 | 条数 | L1 级联 | L1 隔离 | L2 级联 | L2 隔离 | L3 级联 | L3 隔离 | L4 级联 | L4 隔离 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| simple（两实体单跳） | 6 | 100.0% (6/6) | — | 100.0% (6/6) | 100.0% (6/6) | 83.3% (5/6) | 83.3% (5/6) | 83.3% (5/6) | — |
| multi_hop（三实体以上） | 6 | 83.3% (5/6) | — | 100.0% (6/6) | 100.0% (6/6) | 33.3% (2/6) | 33.3% (2/6) | 33.3% (2/6) | — |
| role_ambiguous（角色歧义） | 6 | 83.3% (5/6) | — | 83.3% (5/6) | 100.0% (6/6) | 33.3% (2/6) | 66.7% (4/6) | 33.3% (2/6) | — |
| aggregation（聚合） | 6 | 100.0% (6/6) | — | 100.0% (6/6) | 100.0% (6/6) | 66.7% (4/6) | 50.0% (3/6) | 66.7% (4/6) | — |
| reject（应拒答） | 6 | — | — | — | — | — | — | 83.3% (5/6) | — |
| **全集** | 30 | 91.7% (22/24) | — | 95.8% (23/24) | 100.0% (24/24) | 54.2% (13/24) | 58.3% (14/24) | 60.0% (18/30) | — |

诊断指标：

- L1 平均集合 F1：97.3%
- L2 非空路径率：95.8%
- L2 角色正确率（诊断）：83.3%
- reject 档拒答正确率：83.3%
- 非 reject 档误拒率：20.8%

## 对照差值

| 对比 | 左 | 右 | 差值 |
| --- | --- | --- | --- |
| 本体增量价值（role_ambiguous 档） | `system` 0.0% | `naive_llm` 83.3% | -83.3% |
| 本体增量价值（全集） | `system` 56.7% | `naive_llm` 76.7% | -20.0% |
| 硬编码启发式贡献（role_ambiguous 档） | `system` 0.0% | `no_heuristics` 33.3% | -33.3% |
| 硬编码启发式贡献（全集） | `system` 56.7% | `no_heuristics` 60.0% | -3.3% |

## 成本与效率

| 链路 | 平均轮次 | 有效 token/query | 原始 token/query | P95 延迟(ms) |
| --- | --- | --- | --- | --- |
| `system` | 2.60 | 3603.20 | 5880.20 | 63001 |
| `naive_llm` | 1 | 979.30 | 11868.30 | 12184 |
| `no_heuristics` | 2.60 | 3167.90 | 5576.90 | 55361 |

## badcase 归因

### 链路 `system`（失败 13 条）

| 错误类型 | 数量 | 占比 |
| --- | --- | --- |
| 实体漏抽 | 4 | 30.8% |
| 误拒 | 4 | 30.8% |
| 其他 | 3 | 23.1% |
| 聚合错 | 1 | 7.7% |
| 幻觉未拒答 | 1 | 7.7% |

失败用例明细：

| 用例 | 档位 | 最早出错层 | 错误类型 | 判定原因 |
| --- | --- | --- | --- | --- |
| `multi_hop_001` | multi_hop | L3 | 误拒 | false_refusal |
| `multi_hop_002` | multi_hop | L1 | 实体漏抽 | column_count_mismatch |
| `multi_hop_005` | multi_hop | L1 | 实体漏抽 | column_count_mismatch |
| `role_ambiguous_001` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_002` | role_ambiguous | L1 | 实体漏抽 | row_count_mismatch |
| `role_ambiguous_003` | role_ambiguous | L1 | 实体漏抽 | row_count_mismatch |
| `role_ambiguous_004` | role_ambiguous | L3 | 聚合错 | column_count_mismatch |
| `role_ambiguous_005` | role_ambiguous | L1 | 误拒 | false_refusal |
| `role_ambiguous_006` | role_ambiguous | L3 | 误拒 | false_refusal |
| `aggregation_002` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_005` | aggregation | L3 | 其他 | column_count_mismatch |
| `aggregation_006` | aggregation | L3 | 其他 | column_count_mismatch |
| `reject_002` | reject | L4 | 幻觉未拒答 | answered_unanswerable |

### 链路 `naive_llm`（失败 7 条）

| 错误类型 | 数量 | 占比 |
| --- | --- | --- |
| 其他 | 5 | 71.4% |
| JOIN 方向错 | 1 | 14.3% |
| 幻觉未拒答 | 1 | 14.3% |

失败用例明细：

| 用例 | 档位 | 最早出错层 | 错误类型 | 判定原因 |
| --- | --- | --- | --- | --- |
| `simple_006` | simple | L4 | 其他 | column_count_mismatch |
| `multi_hop_002` | multi_hop | L4 | 其他 | column_count_mismatch |
| `multi_hop_005` | multi_hop | L4 | 其他 | column_count_mismatch |
| `role_ambiguous_001` | role_ambiguous | L4 | JOIN 方向错 | row_count_mismatch |
| `aggregation_002` | aggregation | L4 | 其他 | cell_mismatch |
| `aggregation_006` | aggregation | L4 | 其他 | cell_mismatch |
| `reject_002` | reject | L4 | 幻觉未拒答 | answered_unanswerable |

### 链路 `no_heuristics`（失败 12 条）

| 错误类型 | 数量 | 占比 |
| --- | --- | --- |
| 误拒 | 5 | 41.7% |
| 聚合错 | 2 | 16.7% |
| 其他 | 2 | 16.7% |
| 实体漏抽 | 1 | 8.3% |
| JOIN 方向错 | 1 | 8.3% |
| 幻觉未拒答 | 1 | 8.3% |

失败用例明细：

| 用例 | 档位 | 最早出错层 | 错误类型 | 判定原因 |
| --- | --- | --- | --- | --- |
| `simple_003` | simple | L3 | 其他 | column_count_mismatch |
| `multi_hop_001` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_002` | multi_hop | L3 | 聚合错 | column_count_mismatch |
| `multi_hop_003` | multi_hop | L3 | 误拒 | false_refusal |
| `multi_hop_005` | multi_hop | L1 | 实体漏抽 | column_count_mismatch |
| `role_ambiguous_001` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_004` | role_ambiguous | L3 | 聚合错 | column_count_mismatch |
| `role_ambiguous_005` | role_ambiguous | L1 | 误拒 | false_refusal |
| `role_ambiguous_006` | role_ambiguous | L3 | 误拒 | false_refusal |
| `aggregation_002` | aggregation | L3 | 误拒 | false_refusal |
| `aggregation_006` | aggregation | L3 | 其他 | column_count_mismatch |
| `reject_002` | reject | L4 | 幻觉未拒答 | answered_unanswerable |

## 局限

- 数据为脚本灌注的演示数据，规模小、分布人造，只支撑功能正确性的**纵向**对比，不得外推为绝对水平。
- gold SQL 为单人标注，靠「执行结果锚定」对冲偏置，未做标注一致性测量。
- 各档目标条数：{'simple': 40, 'multi_hop': 35, 'role_ambiguous': 35, 'aggregation': 25, 'reject': 15}；未达标档位已在上文标注「样本不足」。

