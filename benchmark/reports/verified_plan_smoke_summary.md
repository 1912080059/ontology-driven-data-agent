# 已验证计划快路径原型验证

2026-09-22，默认开关保持关闭。使用同一数据库、独立会话对 `simple_009` 做真实 Agent 对照：正常路径通过 gold，3 次 LLM、2 次工具、18,964 token、16,659 ms；从该次通过的 Agent SQL 重新执行并核对 gold 后建立精确计划，快路径同样通过 gold，0 次 LLM、1 次工具、0 token、143 ms。报告见 [原始 Agent 轨迹](experience_trace_seed_smoke.json)与[计划回放](verified_plan_from_trace_smoke_eval.json)。这是单题技术验证，不代表新问法的泛化收益。

另从 gold SQL 构建 17 道已知问题计划做安全回放：[结果](verified_plans_17_eval.json)中 16/17 命中，16 个命中均与 gold 一致、0 次 LLM、各 1 次只读工具；命中耗时中位数约 148 ms。`role_ambiguous_012` 含代词“它”，被独立问题安全门槛拦下并回退 Agent，未使用快路径。目录由 benchmark gold 构建，因此不能把这组结果称为自主学会了 16 类问题。
