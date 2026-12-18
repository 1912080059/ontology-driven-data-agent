# 基线报告：NL2SQL outcome（2026-09-21）

> **这份报告是 `materialize-entity-roles` 与 `declare-derived-relations` 的回归比对对象。**
> 两个变更完成后必须与本文**逐档**对比，确认全档位不下降才允许归档；
> 若某档下降，先定位是哪条路径没被新结构覆盖，补结构定义，而不是恢复硬编码补丁。

## 元信息

| 项 | 值 |
| --- | --- |
| 生成时间 | 2026-09-21T01:25:09 |
| 赛道 | `nl2sql_outcome`（composed 分层串联） |
| 用例集 | `benchmark/cases.jsonl`，150 条：simple 40 / multi_hop 35 / role_ambiguous 35 / aggregation 25 / reject 15 |
| 数据集集合 | 全部落在 `capability`；`regression` 与 `production_challenge` 为空集 |
| 数据指纹 | `3d1339d22a7b528f`（与 `benchmark/data_fingerprint.json` 一致，`指纹一致：是`） |
| 模型 | `qwen3.8-flash`，温度 0，`max_tokens` 2048 |
| trial | **1 次**。本报告只作功能烟测与配对消融，**不提供任何稳定性结论** |
| LLM 调用异常 | system 2/150、naive_llm 2/150、no_heuristics 9/150，均低于 `--max-llm-error-rate` 阈值，未被判定无效 |

产物：`metrics.json` / `predictions.jsonl` / `report.md`（本目录）。原始进度日志见 `../baseline_nl2sql.log`。

## 复现命令

```powershell
python scripts/seed_yuyi_db.py --database yuyi_baseline --legacy-baseline  # 首次创建独立历史基线库
$env:ONTOLOGY_DB_NAME = 'yuyi_baseline'
python -m benchmark.fingerprint --check           # 必须输出「指纹一致：3d1339d22a7b528f」
python -m benchmark.build_gold                    # 仅当 cases.jsonl 改过时才需要
python -u -m benchmark.run_eval --pipeline system naive_llm no_heuristics `
  | Tee-Object -FilePath benchmark/reports/baseline_nl2sql.log
```

`-u` 不可省：不加时 Python 对管道做 8KB 块缓冲，进度与日志会长时间空白。

## 主结果（L4 端到端 Execution Accuracy）

| 链路 | simple | multi_hop | role_ambiguous | aggregation | reject | **全集** |
| --- | --- | --- | --- | --- | --- | --- |
| `system` | 87.5% | 37.1% | **11.4%** | 60.0% | 86.7% | 53.3%（80/150） |
| `naive_llm` | 77.5% | 51.4% | 42.9% | 56.0% | 93.3% | **61.3%**（92/150） |
| `no_heuristics` | 90.0% | 31.4% | 8.6% | 76.0% | 93.3% | 55.3%（83/150） |

分层（全集，级联口径）：

| 链路 | L1 实体 | L2 路径 | L3 SQL | L4 端到端 |
| --- | --- | --- | --- | --- |
| `system` | 88.9% | **100%** | **49.6%** | 53.3% |
| `no_heuristics` | 88.2% | 98.5% | 51.1% | 55.3% |

`role_ambiguous` 档分层（`system`）：L1 74.3%、L2 100%、L3 11.4%、L4 11.4%，
其中 **`L2_role_accuracy`（诊断）仅 8.6%**。

成本与效率（单 trial，仅第 1 次运行）：

| 链路 | 平均轮次 | 有效 token/query | 原始 token/query | P95 延迟 |
| --- | --- | --- | --- | --- |
| `system` | 2.79 | 4023 | 6069 | 155.8 s |
| `naive_llm` | 0.99 | 1680 | 13338 | 50.2 s |
| `no_heuristics` | 2.71 | 3723 | 5810 | 245.8 s |

## 归因

1. **瓶颈在 SQL 编译层，不在检索层。** `system` 的 L2 路径检索 100%、L1 实体 88.9%，
   但 L3（以 gold 路径为输入生成 SQL）只有 49.6%。即使给对路径，也有一半用例编译不出正确 SQL。
2. **角色多态没有建模。** `role_ambiguous` 档 L2 路径 100% 通过，但角色正确性诊断只有 8.6%：
   多重角色（同一企业的供应商/客户/承运商身份）被塌缩成同一个节点，gold SQL 里同一物理表的
   多次 JOIN 无法被表达。该档 35 条里 `role_confusion` 占 17 条。
3. **级联误差被放大。** `system` 是 3 次 LLM 调用串联（实体 → 检索 → payload 编译），
   而 `naive_llm` 只有 1 次。三次 90% 正确率的串联期望值已低于单次。
4. **`other` 归类占比偏高**（`system` 30%、`naive_llm` 79%），说明 `metrics.classify_error`
   的覆盖不足，badcase 归因表暂时只能作粗筛。
5. **失败构成显示「形状错」多于「值错」**（按 `compare.reason` 统计失败用例）：

   | 链路 | column_count_mismatch | cell_mismatch | row_count_mismatch | 拒答类 |
   | --- | ---: | ---: | ---: | ---: |
   | `system`（失败 70） | **32（46%）** | 17（24%） | 13（19%） | 8（11%） |
   | `naive_llm`（失败 58） | 17（29%） | **27（47%）** | 9（16%） | 5（9%） |

   `system` 有 64% 的失败是「列数或行数不符」，真正的值错误只占 24%；`naive_llm` 则相反。
   即本体链路的失败以**列选择**为主，指向 payload 阶段 `output` 列的选取与
   `generate_sql` 的映射，而不是检索或语义理解。

### 关于 `naive_llm` 基线的公平性披露

`naive_llm` 的上下文是**全部 80 张物理表的 `SHOW CREATE TABLE`**（`ontology_api.show_create_tables`），
不含对象类、关系、映射规则与角色；DDL 实测**无列 COMMENT、无 FOREIGN KEY**，列名为英文。
它**没有**锁定实体——恰恰相反，实体抽取与路径检索是 `system` 独有的缩小候选范围的手段。

也就是说 `naive_llm` 是在「没有本体语义」的条件下获胜的。但以下几点对它有利，引用时需一并说明：

1. 单次 LLM 调用（`system` 串联 3 次），无级联误差；
2. 提示词固定不变 → 前缀缓存几乎全命中，成本与延迟数字（有效 token 1680、P95 50.2s）
   属于缓存红利，**不代表模型更快或链路更优**；
3. 写 SQL 时它直接看到物理列名，而 `system` 的 payload 阶段只给
   `对象类.字段` 的抽象引用，还要处理同名对象类的尾部序号（`企业1`/`企业2`）消歧——
   **在「表达 SQL」这一环，`naive_llm` 的信息反而更直接**。

## 结论（含负结果）

- **本体链路在这套 150 题上没有得到预期的增益**：全集 53.3%，低于不注入任何本体信息的
  `naive_llm`（61.3%），差 −8.0 个百分点。
- 角色歧义档差距最大：`system` 11.4% vs `naive_llm` 42.9%，差 **−31.4 个百分点**。
- 硬编码启发式的贡献接近零甚至为负：`system` 与 `no_heuristics` 全集差 −2.0 个百分点
  （role_ambiguous 档 +2.9，但两者都远低于 `naive_llm`）。
- 本体的**检索能力本身是可靠的**（L2 100%），问题出在「检索结果 → SQL」的表达与编译环节，
  以及缺少角色多态建模。

因此：`materialize-entity-roles` 有明确的靶点（`role_confusion` 17 条 / `L2_role` 8.6%），
但**不要指望它单独把全集追平 `naive_llm`**，因为全集的主要缺口在 L3 的 SQL 编译，
而不是检索层。这一点必须在变更验收时分开陈述，不能合并成一句“本体提升了准确率”。

## 不可比边界

- **不得**与任何 `--l4 agent` 的 AgentLoop 结果混算或并列成同一张总分表（赛道不同，已由
  `report.validate_track()` 强制隔离）。
- **不得**与 `docs/` 中历史阶段的 30 题数字（18/30、23/30 等）相加或互相推导：用例集、模型与
  数据快照都不同。
- **不得**把本报告当作稳定性证据：只有 1 个 trial，温度 0 不等于确定性。
- 数据为脚本灌注的小规模演示数据，只支持**纵向**对比，不构成绝对水平，也不可与 Spider/BIRD 榜单比较。
