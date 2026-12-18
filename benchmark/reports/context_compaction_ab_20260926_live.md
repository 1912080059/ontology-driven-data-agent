# 结论与答案复核

2026-09-26，qwen3.8-flash，正式运行共 24 次：3 个业务题 × 3 trials × 2 策略，
以及 1 个合成长上下文场景 × 3 trials × 2 策略。没有执行真实写工具。
业务 gold 查询结果在评测前后相同。初次因本体服务未启动而中止的文件
`context_compaction_ab_20260926.json` 不纳入统计。

## 主要结果

| 指标 | 旧策略 | 新策略 |
|---|---:|---:|
| 业务核心答案正确（含多查询链路复核） | 4/9 | 4/9 |
| 业务核心答案正确且未发现附加事实错误 | 3/9 | 4/9 |
| 业务最后一条 SQL 与 gold 匹配 | 3/9 | 3/9 |
| 业务总 token | 261,690 | 309,759 |
| 业务平均耗时 | 31.87 秒 | 30.31 秒 |
| 业务重复调用事件 | 0 | 0 |
| 业务发生压缩的运行 | 1/9 | 0/9 |
| 合成长上下文精确答案正确 | 1/3 | 3/3 |
| 合成长上下文总 token | 399,847 | 211,797 |
| 合成长上下文重复读取已给出的记录 | 9 | 0 |
| 合成长上下文总 LLM 调用 | 10 | 3 |
| 合成长上下文平均耗时 | 59.11 秒 | 5.64 秒 |

业务 token 新版增加 18.4%，核心正确率相同，不能宣称普遍省 token 或整体准确率提升。
业务耗时差异不作因果结论：独立模型采样、服务端缓存、调用轮数及网络延迟都会影响它。

合成场景中新版 token 减少 47.0%，并且三次均无需重新读取。旧版第一次到 6 轮上限仍
没有最终答案；第二次经 3 次重复读取后答对；第三次直接返回两个 null。该实验支持
“截短早期证据可能引发重复读取或无法作答”，不证明生产必然发生无限循环。

合成场景不是完整 AgentLoop：人为注入四轮长工具历史，绕过入场裁剪、EvidenceMemory
和重复调用提示；只对压缩机制做定向诊断。两组初始历史相同。实际 prompt 约 70K，
本地启发式估算约 20K，说明高密度编码文本的 token 估算也存在明显误差。

## 业务答案逐项复核

| 题目 / trial | 旧策略 | 新策略 |
|---|---|---|
| multi_hop_001 / 1、2、3 | 全部未完成 | 全部未完成 |
| role_ambiguous_024 / 1 | 未完成 | 未完成 |
| role_ambiguous_024 / 2 | 核心正确，附带错误 | 未完成 |
| role_ambiguous_024 / 3 | 未完成 | 正确 |
| aggregation_011 / 1、2、3 | 全部正确 | 全部正确 |

判定依据：

- `multi_hop_001`：gold 为中国移动销售订单行的 76 行产品名称与数量。六次运行均回答
  没有匹配数据；所选路径存在企业经营产品与销售客户角色混淆。这些运行均没有触发压缩。
- `role_ambiguous_024`：gold 的两个结果行均为“富士康 / 中国移动”。旧版 trial 2 和
  新版 trial 3 分多次查询完成供应商、物料、BOM、产品、销售客户链路。最后一条 SQL
  只查客户，自动 SQL grader 因而不能识别整个组合答案；核心问题应计正确。
- 对上述两份组合答案，评测后重新通过只读连接执行报告中的全部查询 SQL，核对每跳
  ID、名称与日期。旧版 trial 2 附加声称产品 p001 的 company_id 为 c010；实际查询值为
  c001，所以其答案不算完全忠于证据。新版 trial 3 未发现同类错误。
- 汇总题：两组各三次生成的最终 SQL 结果均与 gold 相符。正确金额为销项
  3,977,002,800、进项 132,138,000。新版 trial 3 将数值交由前端表格展示，文字未抄表，
  不因此判失败。

复核由本次代码助手依据已保存回答、查询 SQL、gold 与只读重执行结果完成，
不是独立盲审专家评分；原始自动判分保留，不被覆盖。

## 建议

保留新版默认策略：容量足够时保留单任务历史，不恢复固定 12K 前缀压缩。
优先单独处理业务中的关系路径/角色选择问题；这次对照中，它比上下文压缩更直接地限制
业务完成率。若要对准确率和费用收益作统计结论，需要扩大任务集并增加独立重复次数。

复现：先启动本体服务；若使用 standalone 的 8080 端口，在评测进程中设置
`BACKEND_BASE_URL=http://127.0.0.1:8080`，再运行：

```powershell
.venv/Scripts/python.exe scripts/evaluate_context_compaction.py --trials 3 --output benchmark/reports/context_compaction_ab_repeat.json
.venv/Scripts/python.exe scripts/summarize_context_compaction.py benchmark/reports/context_compaction_ab_repeat.json
```

复核说明只适用于本次保存的运行，不自动继承到后续重跑。


---

# 上下文压缩策略 A/B 评测

模型：`qwen3.8-flash`。开始：2026-09-26T13:32:28.814848+00:00。
完成：2026-09-26T13:45:12.482151+00:00。业务 gold 前后相同：True。

## 方法与判定边界

- 每个场景每种策略独立采样 3 次，交替执行顺序；应用缓存、经验学习和模型降级关闭，模型服务端前缀缓存未控制。
- 旧版恢复 12K 触发、保留最近两轮、早期工具结果前 200 字/参数前 120 字的策略；新版使用当前默认配置（容量未知，不压缩任务历史）。其余业务行为共用当前实现。
- 业务题通过标准：最后生成的 SQL 在当前数据库执行，结果可投影为 gold 的完整结果集；没有把运行状态 success 当作答案正确。该标准不评价回答文字，也可能不认可由多个查询或 handle_data 合成的正确答案，需结合轨迹审核。
- 合成长上下文是人为准备的四轮工具历史，关键值在前两轮返回的尾部；调用真实模型继续任务。只计续跑成本，不计构造历史的虚拟成本。它绕过生产入场处理、EvidenceMemory 和运行时重复调用提示，不是完整 AgentLoop，用于验证压缩机制，不代表生产场景发生比例。重复读取返回相同缓存记录，没有额外数据库读取。
- 业务重复次数采用运行时 duplicate_call 事件；合成重复次数指重新读取已经给出的记录，两种指标分开解释。
- 无真实写工具调用；评测不覆盖用户会话或应用配置。最初后端未启动的一批记录单独保留，不计入正式结果。
- 样本量较小，不能根据平均延迟或 token 差异直接推断稳定收益；未触发压缩的业务对照不能证明压缩的因果效果。

## 真实业务题

| 策略 | 通过 | 发生压缩的运行 | 总 token | 平均 token | 平均耗时 ms | 耗时中位数 ms | 总 LLM 调用 | 重复调用 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| old | 3/9 | 1 | 261690 | 29076.7 | 31872.6 | 26425 | 32 | 0 |
| new | 3/9 | 0 | 309759 | 34417.7 | 30305.9 | 27461 | 37 | 0 |

| 场景 | trial | 策略 | 通过 | 压缩次数 | LLM 调用 | 重复调用 | token | 耗时 ms |
|---|---:|---|---|---:|---:|---:|---:|---:|
| multi_hop_001 | 1 | old | False | 0 | 3 | 0 | 21897 | 33716 |
| multi_hop_001 | 1 | new | False | 0 | 3 | 0 | 21332 | 27461 |
| role_ambiguous_024 | 1 | new | False | 0 | 3 | 0 | 21651 | 21104 |
| role_ambiguous_024 | 1 | old | False | 0 | 4 | 0 | 33279 | 32530 |
| aggregation_011 | 1 | old | True | 0 | 3 | 0 | 20018 | 19432 |
| aggregation_011 | 1 | new | True | 0 | 3 | 0 | 19716 | 15033 |
| multi_hop_001 | 2 | new | False | 0 | 3 | 0 | 20663 | 25059 |
| multi_hop_001 | 2 | old | False | 0 | 3 | 0 | 21090 | 26425 |
| role_ambiguous_024 | 2 | old | False | 3 | 7 | 0 | 74718 | 72139 |
| role_ambiguous_024 | 2 | new | False | 0 | 4 | 0 | 30190 | 30716 |
| aggregation_011 | 2 | new | True | 0 | 3 | 0 | 19839 | 14831 |
| aggregation_011 | 2 | old | True | 0 | 3 | 0 | 19994 | 19620 |
| multi_hop_001 | 3 | old | False | 0 | 2 | 0 | 11975 | 15477 |
| multi_hop_001 | 3 | new | False | 0 | 5 | 0 | 36268 | 32637 |
| role_ambiguous_024 | 3 | new | False | 0 | 9 | 0 | 109812 | 72072 |
| role_ambiguous_024 | 3 | old | False | 0 | 4 | 0 | 35087 | 43479 |
| aggregation_011 | 3 | old | True | 0 | 3 | 0 | 23632 | 24035 |
| aggregation_011 | 3 | new | True | 0 | 4 | 0 | 30288 | 33840 |

## 合成长上下文续跑

| 策略 | 通过 | 发生压缩的运行 | 总 token | 平均 token | 平均耗时 ms | 耗时中位数 ms | 总 LLM 调用 | 重复调用 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| old | 1/3 | 3 | 399847 | 133282.3 | 59107.7 | 36246 | 10 | 9 |
| new | 3/3 | 0 | 211797 | 70599 | 5635.3 | 6442 | 3 | 0 |

| 场景 | trial | 策略 | 通过 | 压缩次数 | LLM 调用 | 重复调用 | token | 耗时 ms |
|---|---:|---|---|---:|---:|---:|---:|---:|
| early_evidence_tail | 1 | new | True | 0 | 1 | 0 | 70671 | 7690 |
| early_evidence_tail | 1 | old | False | 6 | 6 | 6 | 219113 | 36246 |
| early_evidence_tail | 2 | old | True | 3 | 3 | 3 | 144131 | 117815 |
| early_evidence_tail | 2 | new | True | 0 | 1 | 0 | 70556 | 6442 |
| early_evidence_tail | 3 | new | True | 0 | 1 | 0 | 70570 | 2774 |
| early_evidence_tail | 3 | old | False | 1 | 1 | 0 | 36603 | 23262 |

## 业务答案与判定

### multi_hop_001 / trial 1 / old

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“中国移动的每条销售订单行对应的产品名称和数量分别是多少？”匹配的数据。已按相关实体关系查询两次，结果为空；这只表示当前数据库没有匹配记录。

### multi_hop_001 / trial 1 / new

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“中国移动的每条销售订单行对应的产品名称和数量分别是多少？”匹配的数据。已按相关实体关系查询两次，结果为空；这只表示当前数据库没有匹配记录。

### role_ambiguous_024 / trial 1 / new

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“采购订单 po001 的供应商和采购物料最终服务的客户企业分别是谁？”匹配的数据。已按相关实体关系查询一次，结果为空；这只表示当前数据库没有匹配记录。

### role_ambiguous_024 / trial 1 / old

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“采购订单 po001 的供应商和采购物料最终服务的客户企业分别是谁？”匹配的数据。已按相关实体关系查询一次，结果为空；这只表示当前数据库没有匹配记录。

### aggregation_011 / trial 1 / old

结果：{'applicable': True, 'pass': True, 'reason': 'gold_projection_match', 'matched_columns': ['invoice_type', '金额合计']}。执行状态：success。

按发票类型（`invoice_type`）对不含税金额（`amount`）分组求和，全量发票共归为 2 类，结果已以表格形式展示：

- **销项发票**：金额合计约 39.77 亿元（3,977,002,800），1625 张
- **进项发票**：金额合计约 1.32 亿元（132,138,000），277 张

说明：
1. 统计口径为发票**不含税金额**求和，未区分状态（含待核验/已入账/部分结清/已结清/红冲等），如需仅统计"已入账"或剔除红冲发票，我可以按状态再加一层过滤。
2. 若还需税额（`tax_amount`）或按价税合计口径统计，请告知，我再补一次查询。

### aggregation_011 / trial 1 / new

结果：{'applicable': True, 'pass': True, 'reason': 'gold_projection_match', 'matched_columns': ['invoice_type', '金额合计']}。执行状态：success。

按发票类型（invoice_type）对不含税金额（amount）分组求和，共 2 类：

- **销项发票**：金额合计约 39.77 亿元（3,977,002,800.00 元），共 1,625 张
- **进项发票**：金额合计约 1.32 亿元（132,138,000.00 元），共 277 张

完整分组明细已展示在表格中。如需进一步按税额、状态或企业维度拆分，可以继续告诉我。

### multi_hop_001 / trial 2 / new

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“中国移动的每条销售订单行对应的产品名称和数量分别是多少？”匹配的数据。已按相关实体关系查询一次，结果为空；这只表示当前数据库没有匹配记录。

### multi_hop_001 / trial 2 / old

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“中国移动的每条销售订单行对应的产品名称和数量分别是多少？”匹配的数据。已按相关实体关系查询两次，结果为空；这只表示当前数据库没有匹配记录。

### role_ambiguous_024 / trial 2 / old

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

## 结论

**采购订单 po001**
- **供应商企业：富士康（c002）** — 同一结果行证据 E6：`id=po001, supplier_id=c002, name=富士康`，订单状态「已收货」，下单日期 2026-08-10。
- **采购物料：** 服务器主板（m001，原材料），采购订单行 pol001，数量 500、已收货 500（E6）。

**该物料最终服务的客户企业：中国移动（c010）** — 传导链路（每步均有同一结果行证明）：

1. 服务器主板 m001 → BOM明细 bi001 → 物料清单 bom001（版本 V1.0）→ 产品 **FusionServer 2288（p001）**（来源 R9）
2. 产品 p001 → 销售订单行 sol001（100 台）/sol002（30 台）→ 销售订单 so001（已发货，2026-08-10）/so002（运输中，2026-09-05），客户企业ID **c010**（来源 R11）
3. c010 → 企业名称 **中国移动**（来源 R13）

## 待核实
- 上述「最终服务客户」是基于 **BOM 结构 + 销售订单行** 的产品归属推导；po001 那 500 片主板实际被哪个生产工单/批次领用、对应到哪些销售订单，本轮未查询生产工单与批次领用记录，属**结构推断而非实物核销证据**。
- 顺带事实：产品 p001 的 company_id 同为 c010（R9 中的 company_id 字段），这与「中国移动既是产品所属公司又是销售客户」的口径是否一致，需业务侧确认，我不据此推断关联交易。

### role_ambiguous_024 / trial 2 / new

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“采购订单 po001 的供应商和采购物料最终服务的客户企业分别是谁？”匹配的数据。已按相关实体关系查询一次，结果为空；这只表示当前数据库没有匹配记录。

### aggregation_011 / trial 2 / new

结果：{'applicable': True, 'pass': True, 'reason': 'gold_projection_match', 'matched_columns': ['invoice_type', '金额合计']}。执行状态：success。

按发票类型分组统计结果如下：

| 发票类型 | 金额合计（元） | 发票数量 |
|---------|------------|--------|
| 进项 | 132,138,000.00 | 277 张 |
| 销项 | 3,977,002,800.00 | 1,625 张 |

**说明：**
- **销项发票**（向客户开具）共 1,625 张，不含税金额合计约 **39.77 亿元**。
- **进项发票**（向供应商取得）共 277 张，不含税金额合计约 **1.32 亿元**。
- 销项金额约为进项的 **30 倍**，两者差额较大，建议结合企业实际业务结构进一步核实。

### aggregation_011 / trial 2 / old

结果：{'applicable': True, 'pass': True, 'reason': 'gold_projection_match', 'matched_columns': ['invoice_type', 'amount_sum']}。执行状态：success。

按发票类型（invoice_type：销项/进项）分组汇总，全库共 2 类、1902 张发票，结果已展示在表格中：

- **销项发票**：不含税金额合计 3,977,002,800 元，税额合计 517,010,364 元，共 1,625 张
- **进项发票**：不含税金额合计 132,138,000 元，税额合计 17,177,940 元，共 277 张

说明：金额口径为发票不含税金额（amount），税额为 tax_amount；统计未做状态过滤，即包含待核验、已入账、部分结清、已结清及红冲发票——若需剔除红冲或只看在途未结清部分，可以再按 status 拆分。

### multi_hop_001 / trial 3 / old

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“中国移动的每条销售订单行对应的产品名称和数量分别是多少？”匹配的数据。已按相关实体关系查询一次，结果为空；这只表示当前数据库没有匹配记录。

### multi_hop_001 / trial 3 / new

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“中国移动的每条销售订单行对应的产品名称和数量分别是多少？”匹配的数据。已按相关实体关系查询两次，结果为空；这只表示当前数据库没有匹配记录。

### role_ambiguous_024 / trial 3 / new

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

## 数据库事实

**1. 采购订单 po001 的供应商**
- po001：下单日期 2026-08-10，状态「已收货」，supplier_id = c002，企业名称 **富士康**（来源 R4：`__source_t0_采购订单_id=po001`、`__source_t1_企业_id=c002`）

**2. 采购物料 → 最终服务客户（逐跳强关系链）**

| 环节 | 结果 | 来源 |
|---|---|---|
| po001 采购订单行 | pol001，物料 m001 | R5 |
| 物料 | m001 服务器主板（原材料） | R5 |
| BOM 展开 | bi001 → 物料清单 bom001（V1.0） | R9 |
| 成品 | p001 FusionServer 2288 | R9 |
| 销售订单行/订单 | sol001→so001（100 台，已发货，承诺 2026-08-30）；sol002→so002（30 台，运输中，承诺 2026-09-30） | R11 |
| 客户企业 | company_id = c010，企业名称 **中国移动** | R11 + R13 |

## 计算结论
- **供应商：富士康（c002）**
- **采购物料（服务器主板 m001）经 bom001 → FusionServer 2288（p001）→ so001 / so002，最终服务的客户企业为：中国移动（c010）**

## 待核实假设
- 该结论基于本次查询命中的 1 条 BOM 关系与 2 条销售订单行；若 m001 还被其他 BOM/产品领用，本次返回中未体现（返回行数受查询条件限制，不代表全表穷举），需按需要扩展查询确认。

### role_ambiguous_024 / trial 3 / old

结果：{'applicable': True, 'pass': False, 'reason': 'no_gold_projection_match'}。执行状态：success。

未查询到与“采购订单 po001 的供应商和采购物料最终服务的客户企业分别是谁？”匹配的数据。已按相关实体关系查询一次，结果为空；这只表示当前数据库没有匹配记录。

### aggregation_011 / trial 3 / old

结果：{'applicable': True, 'pass': True, 'reason': 'exact', 'matched_columns': ['invoice_type', '金额合计']}。执行状态：success。

按发票类型对“不含税金额”汇总，共返回 2 类：

- 销项发票：3,977,002,800.00
- 进项发票：132,138,000.00

### aggregation_011 / trial 3 / new

结果：{'applicable': True, 'pass': True, 'reason': 'exact', 'matched_columns': ['invoice_type', 'amount_sum']}。执行状态：success。

已按“发票类型”对“发票不含税金额”求和，共返回 **2 个类别**的合计：**进项发票**、**销项发票**。具体金额合计已在表格中展示。
