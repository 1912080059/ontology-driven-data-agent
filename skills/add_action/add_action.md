# 技能名称：add_action

## 技能描述
注册新的业务动作规则。当需要为某个实体新增增删改操作，或 query_action 返回空时需要先注册时调用。

注册成功后，后续 `query_action` 可以查询到该 action，`func_execute` 可按返回的 `action_id` 执行。

## 接口地址
POST /registerAction（基地址由 `BACKEND_BASE_URL` 配置）

## 入参格式

```json
{
  "name": "新增产业信息",
  "action_type": "add",
  "object_type_id": "d7as8cns4dvhfhl3jf10",
  "parameters": [
    { "name": "name", "type": "string", "required": true },
    { "name": "industry_code", "type": "string", "required": true }
  ]
}
```

## 入参字段说明

| 字段 | 类型 | 必填 | 说明 |
|------|------|:----:|------|
| `name` | string | ✅ | action 名称 |
| `action_type` | string | ✅ | add / update / delete |
| `object_type_id` | string | ✅ | 目标对象类型 ID（从 list_entities 获取） |
| `parameters` | array | ❌ | 参数定义，不传则自动从对象属性推导 |
| `submissionCriteria` | object | ❌ | 校验规则，不传则自动生成 |

## 出参格式
```json
{
  "success": true,
  "action_id": "a1b2c3d4e5f6g7h8i9j0",
  "action_name": "新增产业信息",
  "message": "已注册 action",
  "auto_generated_fields": ["rules", "submissionCriteria"]
}
```

## 注意事项
- `object_type_id` 必须先通过 list_entities 确认存在
- `parameters[].name` 必须与目标对象的 data_properties 中的字段名一致
- 注册成功后，下一次 query_action 即可查到新 action
- 不传 parameters 时后端会自动推导全部字段，传了则只包含指定字段
