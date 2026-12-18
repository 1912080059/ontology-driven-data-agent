# 技能名称：query_action

## 技能描述
结合用户意图，查询出用户请求中所包含实体的动作与触发规则。

## action_type 取值规则（必须严格遵守）

`action_type` 只能使用后端约定的英文枚举值，**不要把中文意图直译成英文单词**。

| 用户意图/同义词 | 必须传入的 `action_type` | 禁止传入 |
| --------------- | ------------------------ | -------- |
| 新增、新建、创建、添加、录入、插入、建一个 | `add` | `create`、`insert`、`new` |
| 修改、更新、变更、编辑、调整 | `update` | `modify`、`edit` |
| 删除、移除、注销 | `delete` | `remove` |
| 查询、查看、检索、列表、搜索 | `read` | `query`、`select`、`search` |

特别注意：用户说“新建企业”“创建企业”“新增企业”时，`action_type` **必须是 `add`**。

正确示例：

```json
{
  "entities": ["企业"],
  "action_type": "add"
}
```

错误示例：

```json
{
  "entities": ["企业"],
  "action_type": "create"
}
```

如果用户没有明确动作类型：
- 查询/列出数据时使用 `read`
- 增删改意图不明确时，先根据中文动词判断，不要省略 `action_type`

## 接口地址
POST /queryAction（基地址由 `BACKEND_BASE_URL` 配置）

## 入参格式
```json
{
  "entities": ["实体名"],// entities是对象类属性，值是本体里对象
  "action_type":"add"
}
```

## 出参格式
```json
{
    "message": "查询成功",
    "data": [
        {
            "action_id": "",
            "name": "",
            "condition": {
                "entity":"",
                "field": "",
                "operation": "",
                "value": ,
            },
            "pythonFunc": "",
            "FuncParams":{
                }
        },
        {
            "action_id": "",
            "name": "",
            "condition": {
                "entity":"",
                "field": "",
                "operation": "",
                "value": ,
            },
            "pythonFunc": "",
            "FuncParams":{
                }   
        }
    ]
}
```
## 出参字段说明
| 字段         | 类型      | 说明                                  |
| ------------ | --------- | ------------------------------------- |
| `action_id`  | action_id | action的id                            |
| `name`       | string    | 排序类型，如 `desc asc`（过滤查询）、   |
| `entity`     | string    | 实体                                  |
| `name`       | list[str] | 规则名称                              |
| `operation`  | string    | 判断条件 如 like:模糊，==等于，>,<     |
| `value`      | string    | user_id=1                             |
| `pythonFunc` | string    | 符合condition时触发的函数             |
| `FuncParams` | string    | pythonFunc函数的入参                  |

拼装语句 (name.filed operation value?)  即判断(张三.user_id = 1?)


## LLM 调用格式
当需要查询实体动作规则时，LLM 输出以下 JSON：
```json
{
  "skill": "query_action",
  "params": {
    "entities": ["企业"],
    "action_type":"add"
  }
}
```
## 入参字段说明
| 字段         | 类型      | 说明                                  |
| ------------ | --------- | ------------------------------------- |
| `entities`    | list[string] | 实体名列表，必须使用本体中的实体名称，如 `企业` |
| `action_type`| string    | 只能是 `add`、`update`、`delete`、`read`。新增/新建/创建都必须传 `add` |

## 调用示例
**用户问题**：创建企业名为“超聚变”

**LLM 输出**：
```json
{
  "skill": "query_action",
  "params": {
    "entities": ["企业"],
    "action_type":"add"
  }
}
```

**用户问题**：新建企业 有求必应 法人 id PER001，行业 id IND001

**LLM 输出**：
```json
{
  "skill": "query_action",
  "params": {
    "entities": ["企业"],
    "action_type": "add"
  }
}
```

不要输出：
```json
{
  "skill": "query_action",
  "params": {
    "entities": ["企业"],
    "action_type": "create"
  }
}
```

## 注意事项
该技能是在用户输入请求时就使用的
- `entities` 为业务实体名称列表，不是实体实例值（如传"用户"，不传"张三"）
- 接口超时设置 15 秒
- 结果中的`field`、`operation`将作为任务任务执行完后的必要入参
- 
  
```json
{
    "message": "查询成功",
    "data": [
        {
            "id": "d7otshns4dvhfhl3jl2g",
            "name": "VIP客户",
            "condition": {
                "entities":"用户",
                "field": "user_id",
                "operation": "=",
                "value": 1,
            },
            "pythonFunc": "insertDataBase",
            "FuncParams":{
                }
        }
    ]
}
```
## 后续操作
llm判断是否符合condition内的条件。拼装语句 (name.filed operation value?)  即判断(张三.user_id = 1?)，如果条件符合，则调用func_excute skill执行动作，传参为
```json
{
  "name": "",
  "pythonFunc": "",
  "FuncParams":{
        }
}```
## 执行契约

返回的 `parameters` 是输入契约，`submissionCriteria` 是后端强制执行的提交校验，`effects` 描述将涉及的操作类型、对象与字段。
LLM 根据用户要求选择动作并填参，不自行裁定规则通过。未知参数或缺失必填值需修正/澄清。
参数条件只校验本次输入；“仅当数据库状态仍为待处理时修改”等要求必须交给执行工具在事务内核实，不能把参数 status=待处理 当成数据库现状证明。
