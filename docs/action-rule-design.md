# 规则与 Action 执行契约

## 职责

LLM 解释用户意图、选 Action、填参数并说明结果。工具确定性地校验和执行；模型的“已满足条件”不能代替后端规则。

| 层 | 定义 | 执行责任 |
|---|---|---|
| 提示规则 | 如何检索、何时结束、如何表达证据 | 指导 LLM，不作为数据库权限 |
| 参数契约 parameters | 字段类型、必填项 | 执行工具在访问数据库前校验 |
| 提交规则 submissionCriteria | 输入非空、比较、唯一性、关联存在性 | 后端执行；数据库约束兜底并发唯一性 |
| 本次前置条件 precondition | 用户要求的当前数据条件 | 同事务检查；不能用先查后写替代 |
| 执行动作 rules | 对目标对象创建、修改、删除 | 后端解释受支持动作，受写能力限制 |
| 对象写能力 write_capability | 允许新增/删除及可修改字段 | 后端最终门卫，注册 Action 不能扩大权限 |

## 本次已实现

- Action 发现接口返回参数、submissionCriteria 和精简 effects，模型可以知道前置要求与影响范围。
- 规则比较值 value 和关联目标 object_type_id 在注册时保留，拒绝未知规则属性/操作符。
- 注册时校验规则字段、参数引用、目标对象、重复参数和修改/删除定位参数；无效定义不写入本体。
- 显式 null 比较值保留；未填写 value 与 value=null 区分。
- 运行时补齐 int/integer/bigint、bool/boolean 校验，decimal 拒绝 NaN/Infinity/布尔值。
- 发现接口不再修改原始定义中的 condition 对象。

```json
{
  "logic": "AND",
  "conditions": [
    {"field": "status", "operator": "==", "value": "draft", "failureMessage": "只允许提交 draft 输入"}
  ]
}
```

这个例子只约束传入 status，不能证明数据库中的订单仍为 draft。数据库状态转换需要单独的事务前置条件和并发控制。

## 后续业务动作的建模建议（尚未实现）

业务动作如 submit_order、approve_order、release_work_order 应各自定义目标状态、允许源状态、必需角色、参数、影响范围和成功回执，不交给模型拼接通用 CRUD 来模拟。
用户身份与角色应来自认证上下文，不接受模型提供的 role 字段作为授权。

建议扩展版本化契约：action_id + version、enabled、参数 JSON Schema、数据库条件 DSL、effects、结果 Schema。执行请求携带 expected_version 防止发现后定义变化。
条件 DSL 由工具编译成参数化查询，逐步替换当前原始 SQL precondition；比较和状态转换在事务中使用行锁或条件更新，检查影响行数。
现有 request_id 是审计关联，并非已实现的幂等保证；幂等键需要持久化唯一约束及请求载荷指纹，不能把相同 request_id 当作可安全重试的证明。

多 Action 编排保留 LLM 决策，但每一步都受同一执行契约约束；跨事务失败需要显式补偿定义，不能声称任意动作可自动回滚。
注册 JSON 文件的跨进程并发写锁、版本发布和幂等执行留待独立实现，不在本次冒充已支持。

## 验证

新增测试使用内存本体与保存函数替身，覆盖定义往返、非法规则拒绝、空比较值、参数类型和发现结果；不会新增业务数据或真实 Action。
