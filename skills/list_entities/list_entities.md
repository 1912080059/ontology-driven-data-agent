# 技能名称：list_entities

## 技能描述
动态获取本体服务当前可用的实体类型列表，用于 Agent 构建系统提示词中的实体清单。

该工具是系统内部工具，默认不暴露给 LLM 直接调用。Agent 初始化时会优先调用实时接口，失败后降级读取本地 JSON。

## 接口地址
GET /objectTypes（基地址由 `BACKEND_BASE_URL` 配置）

可通过环境变量 `ONTOLOGY_OBJECT_TYPES_URL` 覆盖。

## 返回格式
兼容以下常见结构：

```json
{
  "data": [
    { "name": "企业" },
    { "name": "订单" }
  ]
}
```

```json
{
  "object_types": [
    { "name": "企业" }
  ]
}
```