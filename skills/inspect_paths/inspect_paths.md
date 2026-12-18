# inspect_paths — 按需展开路径明细（系统工具）

## 作用

根据 `path_id` 从 Agent 服务端句柄缓存中取回 `semantic_retrieval` 的**完整**路径数据
（含每个属性的 comment/type 全量明细）。执行发生在 AgentLoop 内部，不发 HTTP 请求。

## 何时使用

- 检索结果的摘要视图不足以确定字段（例如需要看完整的属性注释/类型）时。
- **不要**在生成 SQL 前例行调用本工具确认——直接把 `path_id` 传给 `generate_sql` 即可。

## 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `path_id` | string | 是 | `semantic_retrieval` 返回的路径句柄，如 `P1` |
| `node` | string | 否 | 节点（实体）名称；传入时只返回该节点的完整属性明细 |

## 返回

- 不带 `node`：`{"path_id": "...", "valid_paths": [...完整路径...]}`
- 带 `node`：`{"path_id": "...", "node": "...", "nodes": [...匹配节点（含完整 properties）...]}`

## 失败

- `path_id` 不存在或已过期（TTL 见 `handle_passing.ttl_seconds`）→ `HANDLE_MISS`，
  请重新调用 `semantic_retrieval` 获取新的 `path_id`。
- `node` 在路径中不存在 → 错误提示，请核对节点名称。
