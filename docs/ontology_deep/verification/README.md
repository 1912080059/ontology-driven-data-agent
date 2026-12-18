# 引用预核验索引（历史快照）

> **统一历史阅读提示**：本目录保存 2026-08-17 的机器预核验输出，不是应用测试报告，更不是当前完整门禁。脚本只检查当时文件存在性和行号范围，并摘录行内容；「0 条问题」不等于论断正确、设计已实施或现在仍有效。当前对照见 [../README.md](../README.md)。

| 话题 | 原始报告 |
| --- | --- |
| T1 | [T1-evidence-check.md](T1-evidence-check.md) |
| T2（保留原有 3 条问题） | [T2-evidence-check.md](T2-evidence-check.md) |
| T3 | [T3-evidence-check.md](T3-evidence-check.md) |
| T4 | [T4-evidence-check.md](T4-evidence-check.md) |
| T5 | [T5-evidence-check.md](T5-evidence-check.md) |
| T6 | [T6-evidence-check.md](T6-evidence-check.md) |
| T7 | [T7-evidence-check.md](T7-evidence-check.md) |
| T9 | [T9-evidence-check.md](T9-evidence-check.md) |
| T10 | [T10-evidence-check.md](T10-evidence-check.md) |

没有发现 T8 独立核验报告。其调研答案和当时人工裁决分别见 [T8 答案](../answers/T8-experience-learning.md) 与 [讨论记录](../DISCUSSION.md)，不可据此补造机器核验结果。

## 路径和证据边界

- 原报告的 `[dsh]` / `[old]` 指向当时的外部 dsh checkout / 旧项目副本，不是当前工作区根目录。摘录行号、文件存在性和人工裁决均未在本次重新执行验证。
- **T6 摘录中的相对链接是历史外部路径**：token-meter、compaction-basic、session-telemetry 等链接来自 dsh 的 capability-seams 原文，不能相对于本目录打开。摘录还存在截断内容；原文保留，不把断链伪装成当前源码链接，也不猜测或补全外部目标。
- T2 的越界行号警告、其他原始引用及数字全部保留。人工如何处理这些引用，应查 [../DISCUSSION.md](../DISCUSSION.md) 的裁决记录，不将预核验报告静默改成全绿。
- 原报告的「来源」路径以历史档案根为参照，阅读答案请使用 [../answers/README.md](../answers/README.md) 的有效索引。
- 历史应用测试 XML 属于另一层证据，见 [../../verification/README.md](../../verification/README.md)；引用检查、离线回归、行为评测和真实依赖路径验证不能互相代替。