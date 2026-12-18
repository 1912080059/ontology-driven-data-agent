# 调研答案索引（历史档案）

> **统一历史阅读提示**：本目录 T1–T10 是 2026-08-17 的 dsh 调研观点和迁移设计，不是当前实现说明。原文的版本、路径、行号、建议及 `ANSWERED` / `ACCEPTED` 状态保留；不能把「可复用」「需自建」或裁决通过理解为本工作区已实现。当前对照入口统一见 [../README.md](../README.md)。

| 话题 | 原始答案 |
| --- | --- |
| T1 缓存短路挂点与合成流 | [T1-llm-stream-shortcircuit.md](T1-llm-stream-shortcircuit.md) |
| T2 人在环确认通路 | [T2-approval-pathways.md](T2-approval-pathways.md) |
| T3 Cordis 插件规范 | [T3-plugin-authoring-guide.md](T3-plugin-authoring-guide.md) |
| T4 语义缓存设计 | [T4-semantic-cache-design.md](T4-semantic-cache-design.md) |
| T5 本体门控与审计设计 | [T5-ontology-guard-design.md](T5-ontology-guard-design.md) |
| T6 预算差距分析 | [T6-budget-gap-analysis.md](T6-budget-gap-analysis.md) |
| T7 工具 TS 重写映射 | [T7-tools-rewrite-mapping.md](T7-tools-rewrite-mapping.md) |
| T8 经验与学习技能映射 | [T8-experience-learning.md](T8-experience-learning.md) |
| T9 前端扩展设计 | [T9-frontend-extension.md](T9-frontend-extension.md) |
| T10 脚手架与版本策略 | [T10-repo-scaffold.md](T10-repo-scaffold.md) |

## 如何交叉阅读

- 先读对应答案，再看 [../verification/README.md](../verification/README.md) 中的引用预核验，最后回到 [../DISCUSSION.md](../DISCUSSION.md) §5 的当时裁决及连锁修正。
- 答案可能保留裁决前建议或旧状态；例如自定义 session event 的早期建议需结合 T5 及后续裁决理解。不重写这些差异，也不把任一历史段落当作当前 dsh API 保证。
- dsh 和旧副本的源码路径属于各自的历史仓库；原行号不是当前 bentiagent 的源码定位。版本标签、外部源码和论断未在本次档案整理中重新核验。
- T8 有答案与讨论中的裁决记录，但本目录相邻的核验目录未见 T8 独立报告；不推定报告曾生成或已经通过。