# NL2SQL outcome 评测报告

## 运行上下文

| 项 | 值 |
| --- | --- |
| 评测赛道 | `nl2sql_outcome`：NL2SQL outcome track（composed 分层串联） |
| 运行时间 | 2026-12-18T19:39:26 |
| 用例集 | `D:\FUProjects\秋招\9999\benchmark\cases.jsonl`（150 条） |
| 数据指纹 | `3d1339d22a7b528f` |
| 指纹一致 | 是 |
| 模型 | `qwen3.8-flash`（provider=openai） |
| 温度 / max_tokens | 0.0 / 2048 |
| 链路 | system |
| 端到端口径 | composed |
| 独立 trial 次数 | 1（单次运行，只作功能烟测或配对消融） |

> **赛道边界**：本报告只承载 NL2SQL outcome，不评价 Agent 的轨迹合规性；Agent behavior 结论见 benchmark/reports 下独立的 behavior 报告。

## 分层 × 分档指标

### 链路 `system`

| 档位 | 条数 | L1 级联 | L1 隔离 | L2 级联 | L2 隔离 | L3 级联 | L3 隔离 | L4 级联 | L4 隔离 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| simple（两实体单跳） | 40 | 97.5% (39/40) | — | 100.0% (40/40) | 100.0% (40/40) | 95.0% (38/40) | 97.5% (39/40) | 95.0% (38/40) | — |
| multi_hop（三实体以上） | 35 | 91.4% (32/35) | — | 100.0% (35/35) | 100.0% (35/35) | 65.7% (23/35) | 68.6% (24/35) | 65.7% (23/35) | — |
| role_ambiguous（角色歧义） | 35 | 82.9% (29/35) | — | 97.1% (34/35) | 97.1% (34/35) | 57.1% (20/35) | 57.1% (20/35) | 57.1% (20/35) | — |
| aggregation（聚合） | 25 | 100.0% (25/25) | — | 100.0% (25/25) | 100.0% (25/25) | 92.0% (23/25) | 92.0% (23/25) | 92.0% (23/25) | — |
| reject（应拒答） | 15 | — | — | — | — | — | — | 93.3% (14/15) | — |
| **全集** | 150 | 92.6% (125/135) | — | 99.3% (134/135) | 99.3% (134/135) | 77.0% (104/135) | 78.5% (106/135) | 78.7% (118/150) | — |

诊断指标：

- L1 平均集合 F1：98.6%
- L2 非空路径率：99.3%
- L2 角色正确率（诊断）：88.9%
- reject 档拒答正确率：93.3%
- 非 reject 档误拒率：4.4%

## 按数据集生命周期集合分组

capability / regression / production_challenge 必须分开看：用一个总平均数会把 regression 集合的回退平均掉。

### 链路 `system`

| 集合 | 条数 | L1 级联 | L2 级联 | L3 级联 | L4 级联 | L4 隔离 | reject 拒答率 | 非 reject 误拒率 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| capability（能力集） | 150 | 92.6% (125/135) | 99.3% (134/135) | 77.0% (104/135) | 78.7% (118/150) | — | 93.3% | 4.4% |

> 本链路无样本的集合：regression（回归集）、production_challenge（线上回流集）。缺失集合是「未覆盖」，不是「0 通过率」，不得据此判定回归门禁通过。

## 对照差值

| 对比 | 左 | 右 | 差值 |
| --- | --- | --- | --- |
| 本体增量价值（role_ambiguous 档） | `system` 57.1% | `naive_llm` — | — |
| 本体增量价值（全集） | `system` 78.7% | `naive_llm` — | — |
| 硬编码启发式贡献（role_ambiguous 档） | `system` 57.1% | `no_heuristics` — | — |
| 硬编码启发式贡献（全集） | `system` 78.7% | `no_heuristics` — | — |

## 成本与效率

| 链路 | 平均轮次 | 有效 token/query | 原始 token/query | P95 延迟(ms) |
| --- | --- | --- | --- | --- |
| `system` | 2.85 | 4991.6 | 7050.8 | 48316 |

## badcase 归因

### 链路 `system`（失败 32 条）

| 错误类型 | 数量 | 占比 |
| --- | --- | --- |
| JOIN 方向错 | 8 | 25.0% |
| 其他 | 8 | 25.0% |
| 误拒 | 6 | 18.8% |
| 实体漏抽 | 4 | 12.5% |
| 角色串位 | 3 | 9.4% |
| 实体错抽 | 1 | 3.1% |
| 聚合错 | 1 | 3.1% |
| 幻觉未拒答 | 1 | 3.1% |

失败用例明细：

| 用例 | 档位 | 最早出错层 | 错误类型 | 判定原因 |
| --- | --- | --- | --- | --- |
| `simple_002` | simple | L1 | 实体漏抽 | row_count_mismatch |
| `simple_012` | simple | L3 | 误拒 | false_refusal |
| `multi_hop_005` | multi_hop | L1 | 实体漏抽 | column_count_mismatch |
| `multi_hop_014` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_015` | multi_hop | L3 | 其他 | cell_mismatch |
| `multi_hop_018` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_019` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_022` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_026` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_029` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_030` | multi_hop | L3 | JOIN 方向错 | row_count_mismatch |
| `multi_hop_031` | multi_hop | L3 | 其他 | cell_mismatch |
| `multi_hop_033` | multi_hop | L3 | 其他 | column_count_mismatch |
| `multi_hop_035` | multi_hop | L3 | 其他 | cell_mismatch |
| `role_ambiguous_005` | role_ambiguous | L3 | 其他 | column_count_mismatch |
| `role_ambiguous_006` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_010` | role_ambiguous | L3 | 其他 | column_count_mismatch |
| `role_ambiguous_017` | role_ambiguous | L3 | JOIN 方向错 | row_count_mismatch |
| `role_ambiguous_018` | role_ambiguous | L2 | 误拒 | false_refusal |
| `role_ambiguous_019` | role_ambiguous | L3 | JOIN 方向错 | row_count_mismatch |
| `role_ambiguous_024` | role_ambiguous | L1 | 实体漏抽 | row_count_mismatch |
| `role_ambiguous_025` | role_ambiguous | L1 | 实体错抽 | row_count_mismatch |
| `role_ambiguous_028` | role_ambiguous | L1 | 实体漏抽 | row_count_mismatch |
| `role_ambiguous_029` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_031` | role_ambiguous | L1 | 误拒 | false_refusal |
| `role_ambiguous_032` | role_ambiguous | L3 | 误拒 | false_refusal |
| `role_ambiguous_033` | role_ambiguous | L3 | 角色串位 | column_count_mismatch |
| `role_ambiguous_034` | role_ambiguous | L3 | 角色串位 | row_count_mismatch |
| `role_ambiguous_035` | role_ambiguous | L3 | 角色串位 | cell_mismatch |
| `aggregation_001` | aggregation | L3 | 聚合错 | row_count_mismatch |
| `aggregation_021` | aggregation | L3 | JOIN 方向错 | row_count_mismatch |
| `reject_002` | reject | L4 | 幻觉未拒答 | answered_unanswerable |

## 局限

- 数据为脚本灌注的演示数据，规模小、分布人造，只支撑功能正确性的**纵向**对比，不得外推为绝对水平。
- gold SQL 为单人标注，靠「执行结果锚定」对冲偏置，未做标注一致性测量。
- 各档目标条数：{'simple': 40, 'multi_hop': 35, 'role_ambiguous': 35, 'aggregation': 25, 'reject': 15}；未达标档位已在上文标注「样本不足」。

