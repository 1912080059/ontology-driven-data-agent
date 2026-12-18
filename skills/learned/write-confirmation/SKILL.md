---
name: write-confirmation
status: verified
intents: [write]
triggers: [新增, 删除, 修改, 更新]
tools: [query_action, func_execute]
runtime: 写操作先查询 action；高危操作必须等待确认门控，不得直接执行或绕过确认令牌。
evidence_ids: []
case_ids: []
---

# 写操作确认

## Steps

1. 使用 `query_action` 获取动作定义和参数。
2. 由确认门控决定是否允许 `func_execute`。

## Failure Recovery

缺少必填参数时请求或使用既有自动补全流程，不得伪造参数。

## Verification

验证未确认的高危操作不会产生写入副作用。