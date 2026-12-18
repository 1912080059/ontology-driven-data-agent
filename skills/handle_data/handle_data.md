# 技能名称：handle_data

## 技能描述
结合用户意图对指定的列表进行轻量后处理，包含：升序排序(asc)、降序排序(desc)、过滤(filter)、去重(dedup)、分页(paginate)、求和(sum)、取最大值(max)、最小值(min)、平均值(avg)、分组(group)、区间分段(range)、加法(add)、减法(subtract)。

排序、分页、TopN、筛选等优先写入 SQL 层（generate_sql 的 order_by/limit）；此技能只保留字段改名、简单计算、去重和少量结构整理。

## 完整入参结构
```json
{
  "handle_type": "",
  "attributes": [],
  "list": []
}
```

## 入参字段说明
| 字段          | 类型         | 说明                                                               |
|---------------|--------------|------------------------------------------------------------------|
| `handle_type` | string       | 处理类型：`asc`/`desc`/`filter`/`dedup`/`paginate`/`sum`/`max`/`min`/`avg`/`group`/`range`/`add`/`subtract` |
| `attributes`  | list[str]    | 需要处理的属性字段名列表                                          |
| `list`        | list[object] | 待处理的数据列表（来自 execute_sql 返回的 data）                  |

## 出参格式
```json
{
  "success": true,
  "handle_type": "desc",
  "count": 3,
  "data": [{}]
}
```

## LLM 调用格式
当需要对 execute_sql 的返回数据做轻量后处理时，LLM 输出以下 JSON：
```json
{
  "skill": "handle_data",
  "params": {
    "handle_type": "desc",
    "attributes": ["订单_pay_amount"],
    "list": [
      {
        "用户_username": "张三",
        "订单_order_id": 16,
        "订单_pay_amount": 3999.0
      },
      {
        "用户_username": "张三",
        "订单_order_id": 9,
        "订单_pay_amount": 8999.0
      }
    ]
  }
}
```
