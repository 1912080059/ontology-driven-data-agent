---
name: entity-metadata-recovery
status: verified
intents: [read]
triggers: [实体, 对象类型, 有哪些表]
tools: [list_entities]
runtime: 元数据问题优先使用 list_entities；临时失败仅以相同参数重试一次，仍失败时如实返回错误。
evidence_ids: []
case_ids: []
---

# 实体元数据恢复

## Steps

1. 调用 `list_entities` 获取对象类型和属性。

## Failure Recovery

仅进行一次相同参数重试；持续失败时不编造实体或字段。

## Verification

验证成功结果直接回答元数据问题，失败结果保留工具错误信息。