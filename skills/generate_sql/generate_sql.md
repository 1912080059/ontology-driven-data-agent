# 技能名称：generate_sql 推理生成sql

## 技能描述
结合用户查询意图、自主规划任务结构、实体链路信息，调用后端推理引擎，自动生成基于本体关系的 MySQL 查询语句。

## 接口地址
POST /generate-sql（基地址由 `BACKEND_BASE_URL` 配置）

## 完整入参结构
```json
{
  "request_type": "read",
  "valid_paths": [],
  "where": [],
  "output":[],
  "order_by": [{"field": "实体.属性", "direction": "desc"}],
  "limit": 10,
  "offset": 0,
  "page": 1,
  "page_size": 10,
  "group_by": ["实体.属性"],
  "aggregations": [{"func": "sum", "field": "实体.属性", "alias": "别名"}],
  "include_synthetic": false
}
```

## 入参字段说明
| 字段           | 类型       | 说明                                                                                  |
| -------------- | ---------- | ------------------------------------------------------------------------------------- |
| `request_type` | string     | 查询类型，如 `read`（过滤查询）只为查 |
| `valid_paths`  | list[list] | 来自语义检索结果的实体关联路径                                                        |
| `where`        | list[dict] | 过滤条件，格式：`[{"key": "实体.字段", "operator": "=", "value": "条件值"}]`，operator 可选值：`=`（等于）、`>`（大于）、`<`（小于）、`like`（模糊匹配） |
| `output`       | list[dict] | 返回属性                                                                              |
| `order_by`     | list[dict] | 排序字段，格式：`[{"field": "实体.属性", "direction": "desc"}]`                   |
| `limit`        | int        | 返回条数，优先于分页参数使用                                                          |
| `offset`       | int        | 偏移量                                                                                |
| `page`         | int        | 页码，和 `page_size` 一起使用时会自动换算为 `offset` + `limit`                         |
| `page_size`    | int        | 每页条数                                                                              |
| `group_by`     | list[str]  | 分组字段，格式：`["实体.属性"]`，与 `aggregations` 配合生成 GROUP BY                  |
| `aggregations` | list[dict] | 聚合计算，格式：`[{"func": "count/sum/avg/max/min", "field": "实体.属性", "alias": "别名"}]`；`count` 可省略 `field` 表示 COUNT(*) |
| `include_synthetic` | boolean | 是否包含 `syn_` 前缀的合成演示数据，默认 `false`；仅调试合成数据时开启 |
## 出参格式
```json
{
  "sql": "MATCH (u:用户)-[:下单]->(o:订单) WHERE u.user_id == '1002' RETURN o.order_id, o.pay_amount"
}
```

## LLM 调用格式
当需要生成 sql 时，LLM 输出以下 JSON（valid_paths 必须从 semantic_retrieval 结果原封不动复制）：
```json
{
  "skill": "generate_sql",
  "params": {
    "request_type": "read",
    "valid_paths": [
      {
        "nodes": [
          {"name": "企业", "properties": [{"field": "id", "comment": "", "type": "string"}, {"field": "name", "comment": "企业名称", "type": "string"}]},
          {"name": "产品", "properties": []},
          {"name": "收货单", "properties": [{"field": "id", "comment": "收货单号", "type": "string"}, {"field": "quantity", "comment": "收货数量", "type": "decimal"}]}
        ],
        "edges": ["企业经营产品关系", "采购物料"],
        "edge_dirs": ["forward", "backward"],
        "hops": 2,
        "path": "企业→企业经营产品关系→产品←采购物料←收货单"
      }
    ],
    "where": [{"key": "用户.user_id", "operator": "=", "value": 1002}],
    "output": ["企业.name", "收货单.id", "收货单.quantity"]
  }
}
```

## 调用示例
**场景**：查询用户 1002 的所有订单，获取订单金额

**LLM 输出**：
```json
{
  "skill": "generate_sql",
  "params": {
    "request_type": "read",
    "valid_paths": [],//直接用semantic_retrieval返回的valid_paths
    "where": [{"key": "用户.user_id", "operator":"=","value": 1002}],
    "output":["用户.user_id", "用户.pay_amount"],
  }
}
```

## 注意事项
- ⚠️ **`valid_paths` 必须原封不动地从 semantic_retrieval 的返回结果中复制，一个字段都不能少、不能改、不能简化**：包括每个节点的 `properties` 数组（即使为空也要写 `[]`）、`edges`、`edge_dirs`、`hops`、`path` 全部保留
- ⚠️ **`where` 字段必须始终存在**，没有过滤条件时写 `[]`，不可省略；每个条件必须包含 `operator` 字段，可选值：`=`（等于）、`>`（大于）、`<`（小于）、`like`（模糊匹配）
- 默认排除路径中所有实体表的 `syn_` 合成记录；除非用户明确要求查看演示数据，否则不要设置 `include_synthetic=true`
- SQL 会自动为路径中每个带 `id` 的节点附加 `__source_tN_实体_id` 证据列；最终答案应保留相关来源 ID，禁止跨结果行拼接未经同一路径证明的关系
- ⚠️ 节点只写 `{"name": "xxx"}` 而不带 `properties` 是**错误**的，接口会报 422
- `output` 里第一个属性必须是 `where` 所检索的属性，后续才是需要返回的
- 如果用户表达了"按…排序""前 N 条""最高/最低""分页"等意图，应写入 `order_by` / `limit` / `page` / `page_size`
- 如果用户表达了"按X统计Y""一共多少""总金额""平均"等统计意图，**必须**写入 `group_by` + `aggregations`，由 SQL 层完成聚合，不要拉全量数据交给 handle_data 内存计算
  - 示例："按企业统计销售订单总金额" → `"group_by": ["企业.name"], "aggregations": [{"func": "sum", "field": "销售订单.total_amount", "alias": "总金额"}], "output": []`
  - 示例："每个企业有多少订单" → `"group_by": ["企业.name"], "aggregations": [{"func": "count", "alias": "订单数"}], "output": []`
  - 使用聚合时，`output` 里的非聚合字段会自动并入 `group_by`（满足 MySQL ONLY_FULL_GROUP_BY）
- 排序、分页应尽量由 SQL 层完成，不要交给 handle_data 做内存处理
- 接口超时设置 15 秒，返回的 `sql` 字段值将直接传给 execute_sql 技能执行

正确格式：
{
  "valid_paths": [{"nodes": [...], "edges": [...], "hops": 1, "path": "..."}],
  "output": ["用户.username", "订单.pay_amount"]
}

错误格式（不要这样写）：
{
  "valid_paths": [["用户", "下单", "订单"]],
  "output": [{"key": "用户.username", "alias": "username"}]
}