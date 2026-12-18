# 测试证据归档索引

> 整理日期：2026-09-09。下表 XML 是**各阶段的定向回归测试产物，不等于最新全量测试基线**。保留首测失败、独立缓存复测和修复后结果，不覆盖、不删除，也不因后续通过而把原始失败改成成功。本次只更新索引，不重跑或改写 XML。

## 最近专项产物

| 原始产物 | 2026-09-08 已执行范围与结果 | 阅读边界 |
|---|---|---|
| [scenario-hardening-20260908.xml](scenario-hardening-20260908.xml) | 确认恢复、持久化回执、工具契约、SQL 条件、计划缓存等定向集合：188 passed | 是 958 项全量 Python 的子集，不累加；依赖使用替身，不是真实 Redis/模型/DB E2E |
| [long-memory-20260908.xml](long-memory-20260908.xml) | 摘要、证据、答案缓存及长会话专项：338 passed | 属长会话阶段，当时全量 784；50 轮使用脚本模型，不是真实幻觉率实验 |

## 历史产物与来源

以下范围及数字沿用历史测试设计记录；本次只整理索引，没有重新运行或重新生成 XML。

| 原始产物 | 当时范围与结果 | 阅读边界 |
| --- | --- | --- |
| [2026-09-08-interview/python-focused.xml](2026-09-08-interview/python-focused.xml) | 六个 Python 模块：67 passed / 3 failed | 保留三个请求在业务断言前被 401 拦截的失败证据。 |
| [2026-09-08-interview/python-fresh-cache.xml](2026-09-08-interview/python-fresh-cache.xml) | 相同模块，独立字节码缓存：67 passed / 3 failed | 失败仍在；不把旧回溯路径当作失败已解决的依据。 |
| [2026-09-08-interview/python-fixed.xml](2026-09-08-interview/python-fixed.xml) | 夹具鉴权隔离修复并增加错误密钥负例：71 passed | 定向复测，不是全量 Python 测试；不是线上鉴权漏洞修复证据。 |
| [2026-09-08-interview/frontend.xml](2026-09-08-interview/frontend.xml) | 两个 Store/Hook 测试文件：11 passed | 离线前端测试，不是浏览器 E2E 或最新前端总数。 |

JUnit 保存测试名称、结果与失败详情，不包含完整代码和依赖快照；复现须匹配当时范围与环境。不同阶段不能仅按文件名、同一天的日期或 passed 数量拼成一份「全量报告」，测试耗时也不是生产延迟。

## 当前对照入口

- [../TEST_REPORT.md](../TEST_REPORT.md)：2026-09-08 最新完整门禁为 **958 Python / 119 frontend**；446/103、784/103 等更早阶段数量继续作为历史记录。这些结果不是将本目录 XML 数量相加得到的。
- [../运行控制与行为评测.md](../运行控制与行为评测.md)：真实 `AgentLoop` + 脚本 I/O 的 **12/12** 与准入诊断消融 **5/12**，证明有限场景中的执行控制行为，**不是 SQL 准确率**，也不是这些 XML 的场景总数。
- [../评测与证据.md](../评测与证据.md)：历史 `_pilot4` 的 **30 条 composed** 结果保持 `system` 60.0%、`naive_llm` 76.7%、`no_heuristics` 60.0%；不被工程门禁或行为分数覆盖。
- 测试报告中单次真实企业查询返回 **6 条、9.248 秒**，仅是该只读路径验证；不能外推为全量真实依赖 E2E、写入保证或性能基线。

若其他说明仍写「未跑全量」或较早的测试数，应按它所描述的阶段阅读，并对照测试报告最新章节，不反向重写原始证据。dsh 设计引用的存在性/行号核验属于另一个档案层，见 [../ontology_deep/verification/README.md](../ontology_deep/verification/README.md)。