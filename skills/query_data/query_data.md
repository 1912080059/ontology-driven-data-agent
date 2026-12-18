# 技能名称：query_data 取数（编译 SQL + 执行，一次调用）

## 技能描述
结合用户查询意图与 semantic_retrieval 返回的实体链路，调用后端推理引擎编译只读 MySQL 语句并**立即执行**，直接返回业务数据。
编译与执行合并为一次工具调用，无需再单独调用生成/执行两个工具。

## 接口地址
POST /generate-sql → POST /execute-sql（基地址由 `BACKEND_BASE_URL` 配置）

## 完整入参结构
```json
{
  "request_type": "read",
  "path_id": "P1",
  "valid_paths": [],
  "where": [],
  "output": [],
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
| `request_type` | string     | 查询类型，固定 `read` |
| `path_id`      | string     | semantic_retrieval 返回的路径句柄（如 `P1`）。**优先使用**：传它即可，服务端自动展开为完整 valid_paths，此时 `valid_paths` 传 `[]` |
| `valid_paths`  | list[dict] | 完整路径。仅在结果中没有 `path_id` 时才需原样复制，不可简化节点                          |
| `where`        | list[dict] | 过滤条件，格式：`[{"key": "实体.字段", "operator": "=", "value": "条件值"}]`，operator 可选：`=`、`>`、`<`、`like`。无条件时传 `[]` |
| `output`       | list[str]  | 需要返回的属性，格式 `实体.属性`                                                        |
| `order_by`     | list[dict] | 排序字段，格式：`[{"field": "实体.属性", "direction": "desc"}]`                        |
| `limit`        | int        | 返回条数，优先于分页参数                                                                |
| `offset`       | int        | 偏移量                                                                                 |
| `page`/`page_size` | int    | 分页，二者同时给出时自动换算为 `offset` + `limit`                                       |
| `group_by`     | list[str]  | 分组字段，与 `aggregations` 配合生成 GROUP BY                                            |
| `aggregations` | list[dict] | 聚合计算，格式：`[{"func": "count/sum/avg/max/min", "field": "实体.属性", "alias": "别名"}]`；`count` 可省略 `field` 表示 COUNT(*) |
| `include_synthetic` | boolean | 是否包含 `syn_` 前缀的合成演示数据，默认 `false` |

## 字段名规则（最常见错误）
`output` / `where.key` / `group_by` / `aggregations.field` 中的字段名**只能是本体属性名本身**，
即 semantic_retrieval 返回的 `field_index` 里的**键**，不能把中文注释拼进去。

- ✅ `"企业.name"`
- ❌ `"企业.name(企业名称)"`

路径中同名实体出现多次时用出现序号寻址：`企业1.name`（第 1 个）、`企业2.name`（第 2 个）。

## 出参格式
```json
{
  "code": 200,
  "data": [{"name": "超聚变", "order_id": "so101"}],
  "sql": "SELECT t0.name, t1.order_id FROM ..."
}
```
`sql` 字段为实际执行的语句，仅供追溯，无需再次提交执行。

## LLM 调用格式
```json
{
  "skill": "query_data",
  "params": {
    "request_type": "read",
    "path_id": "P1",
    "valid_paths": [],
    "where": [{"key": "法人.name", "operator": "=", "value": "张伟"}],
    "output": ["企业.name", "产品.name"]
  }
}
```

## 常见失败与修正
| 错误信息 | 原因 | 修正 |
| -------- | ---- | ---- |
| `字段 X.y 不存在` | 字段名带了中文注释或拼错 | 改用 `field_index` 中的键名 |
| `实体 X 不在查询路径中` | 实体不在该 path，或同名实体未加序号 | 按提示用 `企业1`/`企业2` 寻址，或换 path_id |
| `path_id=... 不存在或已过期` | 句柄超时或来自旧会话 | 重新调用 semantic_retrieval 取新 path_id |
| `valid_paths 为空` | 既没传 path_id 也没传 valid_paths | 补 path_id |
