# 技能名称：execute_sql 执行sql查询

## 技能描述
将推理引擎生成的 sql 语句提交图数据库执行，最终返回业务查询结果，完成整条查询链路闭环。

## 接口地址
POST /execute-sql（基地址由 `BACKEND_BASE_URL` 配置）

## 入参格式
```json
{"sql": "完整sql查询语句"}
```

## 出参格式
```json
{
  "code": 0,
  "message": "success",
  "data": [
    {"order_id": "ORD_001", "pay_amount": 299.0},
    {"order_id": "ORD_002", "pay_amount": 158.5}
  ]
}
```

## LLM 调用格式
当需要执行 sql 查询时，LLM 输出以下 JSON：
```json
{
  "skill": "execute_sql",
  "params": {
    "sql": "MATCH (u:用户)-[:下单]->(o:订单) WHERE u.user_id == '1002' RETURN o.order_id, o.pay_amount"
  }
}
```

## 调用示例
**场景**：执行查询用户 1002 订单金额的 sql

**LLM 输出**：
```json
{
  "skill": "execute_sql",
  "params": {
    "sql": "MATCH (u:用户)-[:下单]->(o:订单) WHERE u.user_id == '1002' RETURN o.order_id, o.pay_amount"
  }
}
```

**执行结果**：
```json
{
  "code": 0,
  "message": "success",
  "data": [
    {"order_id": "ORD_001", "pay_amount": 299.0}
  ]
}
```

## 注意事项
- `sql` 必须来自 generate_sql 技能的返回结果，不可自行编造
- execute_sql 是整个 Agent 工作流的最后一个技能调用
- 执行完毕后，Agent 根据返回数据生成自然语言最终答案
- 接口超时设置 15 秒