# 技能名称：func_execute

## 技能描述
执行业务动作：当需要新增、删除、修改数据时调用。
必须先调用 query_action 获取到对应的 action，然后根据其返回的 parameters 数组和用户输入构造 FuncParams。

## 接口地址
POST /executeAction（基地址由 `BACKEND_BASE_URL` 配置）

## 入参格式
```json
{
  "action_id": "d8akei7s4dvhfhl3jmr01",
  "FuncParams": {
    "name": "超聚变",
    "industry_id": "IND001",
    "legal_person_id": "PER001"
  }
}
```

## 入参字段说明
| 字段         | 类型   | 说明                                       |
|--------------|--------|--------------------------------------------|
| `action_id` | string | 来自 query_action 返回结果中的 action_id   |
| `FuncParams` | object | 业务函数的实际执行参数，**必须根据 query_action 返回的 parameters 数组构造** |

### FuncParams 构造规则（重要）
`FuncParams` **不是**直接从 query_action 返回中复制的字段，而是需要 LLM 根据以下信息构造：

1. **key 的来源**：query_action 返回结果中 `parameters` 数组每项的 `name` 字段
2. **value 的来源**：从用户输入中提取对应的值

#### 构造示例

**query_action 返回：**
```json
{
  "action_id": "d8akei7s4dvhfhl3jmr01",
  "name": "新增企业基本信息",
  "parameters": [
    {"name": "name", "type": "string", "required": true},
    {"name": "legal_person_id", "type": "string", "required": true},
    {"name": "industry_id", "type": "string", "required": true}
  ]
}
```

**用户说：** `新建企业aaa 法人PER001 行业IND001`

**则 LLM 应构造 FuncParams 为：**
```json
{
  "name": "aaa",
  "legal_person_id": "PER001",
  "industry_id": "IND001"
}
```

**最终调用 func_execute 的完整参数：**
```json
{
  "action_id": "d8akei7s4dvhfhl3jmr01",
  "FuncParams": {
    "name": "aaa",
    "legal_person_id": "PER001",
    "industry_id": "IND001"
  }
}
```

## 出参格式
接口返回结果（由业务接口决定）

## 调用时机
query_action 返回的某条规则满足以下条件时：
1. 规则的 action_type 与用户意图匹配（如用户要新增，则 action_type 为 "add"）
2. 该规则包含 action_id 字段

## 注意事项
- `action_id` 来自 query_action 返回结果，直接使用，不可自行编造
- `FuncParams` 必须根据 query_action 返回的 `parameters` 数组构造，key 为 `parameters[].name`，value 从用户输入提取
- `parameters` 中 `required: true` 的字段必须全部填写，不可遗漏
- 每个符合条件的规则调用一次，不要合并
- 接口超时设置 15 秒

## __auto__ 候选（由 query_action 合成返回）

当某对象类型没有手写完整 action，但其写能力声明允许该写操作时，query_action 会**直接返回** `action_id = "__auto__"` 的候选（含 `object_type_id`、`action_type`、`parameters`）。此时无需再调用 list_entities，也不要自行编造 `__auto__`。

选中此类候选执行时：
1. 按候选的 `parameters` 数组构造业务字段（key = `parameters[].name`，value 从用户输入提取）
2. **额外**在 FuncParams 中补充两个控制字段：
   - `__object_type_id__`: 取候选的 `object_type_id`（也可用 `__object_type_name__` 传中文名如 "企业"）
   - `__action_type__`: 取候选的 `action_type`（"add" / "update" / "delete"）

示例 - 新增：query_action(entities=["企业"], action_type="add") 返回 `__auto__` 候选（object_type_id=d7as8cns4dvhfhl3jf00）
→ func_execute(action_id="__auto__", FuncParams={"__object_type_id__":"d7as8cns4dvhfhl3jf00","__action_type__":"add","name":"aaa","legal_person_id":"PER001","industry_id":"IND001"})

示例 - 修改：query_action 返回 `__auto__` 候选（action_type=update），其 `parameters` 只含可更新字段 + id
→ func_execute(action_id="__auto__", FuncParams={"__object_type_id__":"d7as8cns4dvhfhl3jf00","__action_type__":"update","id":"abc123","name":"新名称"})

示例 - 删除：query_action 返回 `__auto__` 候选（action_type=delete）
→ func_execute(action_id="__auto__", FuncParams={"__object_type_id__":"d7as8cns4dvhfhl3jf00","__action_type__":"delete","id":"abc123"})

**注意**：
- 若写能力声明不允许该操作（add/delete 关闭、或无可更新字段），query_action 不会给出对应候选，也不要强行构造 `__auto__`。
- 若后端返回 `error_code=write_capability_denied`，说明命中门卫（如修改了非白名单字段），请依返回的 `updatable_fields` 纠正后重试。
- 如果用户缺少必填字段，先追问补充，不要编造参数值。

## precondition：条件写操作的原子校验

当写操作带有前提条件（如"如果没有未完成订单就删除 XX"）时，**不要**先用 execute_sql 查询再决定是否写（两步之间数据可能变化，非原子）。应在 func_execute 调用中直接附加 precondition 字段，后端会在写操作同一事务内校验：

```json
func_execute(action_id="__auto__", FuncParams={...}, precondition={"sql": "SELECT id FROM sales_order WHERE person_id='per001' AND status<>'已完成'", "expect": "empty"})
```

- precondition.sql 必须是单条 SELECT（禁止写关键字/分号）
- expect="empty" 表示查询结果为空才执行；expect="non_empty" 表示非空才执行
- 返回 error_code="precondition_failed" 表示条件不满足、写操作未执行，如实告知用户即可，不要重试
