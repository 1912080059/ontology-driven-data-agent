---
name: ontology-read-query
status: verified
intents: [read]
triggers: [查询, 统计, 列出]
tools: [semantic_retrieval, query_data]
runtime: 一次检索覆盖全部实体；取得 path_id 后直接取数；结果足够时不得重复检索。
evidence_ids: []
case_ids: [TC009, TC010]
---

# 本体只读查询

## Steps

1. 使用 `semantic_retrieval` 一次覆盖问题中的全部实体。
2. 将返回的 `path_id` 传给 `query_data`，一次调用完成编译与执行。

## Failure Recovery

路径或字段不足时才补充检索；不得凭记忆手写合法路径。

## Verification

运行关联的只读回归用例，确认工具序列和回答事实均通过。