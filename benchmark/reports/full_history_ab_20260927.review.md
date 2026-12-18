# 完整历史与短摘要回查对照

模型：qwen3.8-flash。6 类固定合成历史场景，每类两次，第二次反转运行顺序。
真实模型、完整 Agent 循环，关闭经验/答案缓存，禁止外部业务数据操作。相同当前系统提示及工具执行保护，仅记忆策略不同。
after 为 1500 字摘要 + 历史索引 + recall_history；full 为完整历史，无额外索引/回查工具。

| 指标 | 短摘要 + 回查 | 完整历史 |
|---|---:|---:|
| runs | 12 | 12 |
| passed | 11 | 12 |
| total_tokens | 163552 | 72421 |
| llm_calls | 23 | 12 |
| tool_calls | 12 | 0 |
| elapsed_ms | 122251 | 62512 |
| duplicates | 0 | 0 |

| 场景 | 短摘要 + 回查 | 完整历史 |
|---|---:|---:|
| recent_constraints | 2/2 | 2/2 |
| older_identifier | 2/2 | 2/2 |
| long_request_tail | 2/2 | 2/2 |
| failed_evidence | 1/2 | 2/2 |
| corrected_condition | 2/2 | 2/2 |
| independent_control | 2/2 | 2/2 |

## 边界

这组上下文均能放入部署窗口，验证的是避免过早摘要的收益，不能外推到无限增长的长会话。
未验证生产 SQL 正确率，也不将累计 token 等同计费金额。真实长会话仍需配置实际窗口容量；容量不足时只做保守精简，当前没有自动切分续跑。
