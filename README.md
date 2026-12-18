<div align="center">

# 本体驱动数据智能体

**Ontology-Driven Data Agent** · 供应链自然语言查询 · 确定性 SQL 编译 · 受控业务写入

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Vite](https://img.shields.io/badge/Vite-6-646CFF?logo=vite&logoColor=white)](https://vite.dev/)
[![Vitest](https://img.shields.io/badge/Vitest-126%20passed-6E9F18?logo=vitest&logoColor=white)](#-测试与评测)
[![Pytest](https://img.shields.io/badge/Pytest-1119%20passed-0A9EDC?logo=pytest&logoColor=white)](#-测试与评测)
[![Frontend CI](https://github.com/1912080059/ontology-driven-data-agent/actions/workflows/frontend-ci.yml/badge.svg)](https://github.com/1912080059/ontology-driven-data-agent/actions/workflows/frontend-ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

<img src="docs/images/home.png" alt="本体驱动数据智能体工作台" width="100%" />

</div>

---

## 项目简介

**本体驱动数据智能体**是一个面向供应链数据的 Agent 应用：用户用自然语言提问，LLM 自主编排工具，系统在 **80 个对象类型、146 条关系**的供应链本体约束下检索关系路径、确定性地编译并执行 SQL，生成有依据的回答；同时支持带确认门控的业务写入、运行控制与全链路审计。

它不是把 `语义检索 → 生成 SQL → 执行` 写死的固定工作流——**LLM 根据问题和工具说明自主选择下一步**，代码层负责执行、安全、状态、成本与可观测性。

- 🧩 **本体约束查询**：图搜索求覆盖全部实体的最短关系路径，按字段映射编译 JOIN；模型不直接写 SQL，多表连接被约束在已建模关系内
- 🛡️ **受控写入**：写操作收敛到 Action 链路，高危写需二次确认，写结果未知时锁止后续写入
- 🖥️ **可视化工作台**：React 18 + TypeScript + Zustand；SSE 流式渲染、Cytoscape 知识图谱、执行审计面板
- 📊 **可复现评测**：150 条分档 NL2SQL 用例 + 12 个真实 AgentLoop 离线行为场景

---

## 界面预览

<table>
<tr>
<td width="50%"><img src="docs/images/home.png" alt="工作台首页" /><br/><sub><b>首页</b> · 本体工作区、示例问题与能力概览</sub></td>
<td width="50%"><img src="docs/images/conversation.png" alt="多跳查询与图谱" /><br/><sub><b>多跳查询</b> · 执行链路、查询结果表、图谱与 Trace 审计</sub></td>
</tr>
</table>

---

## 功能亮点

| 模块 | 做了什么 |
|------|----------|
| **本体驱动 NL2SQL** | 80 个对象类型、146 条关系建模成图；图搜索求覆盖全部实体的最短关系路径，按字段映射编译 JOIN。模型不写 SQL，多表连接被约束在已建模关系内 |
| **自研 Agent 运行时** | 纯 Tool-Calling 循环（无 LangChain）；`path_id` / `result_id` 句柄传递、Token 预算、语义缓存 + 计划缓存、主模型故障级联降级、经验反思 |
| **执行控制** | 请求级 lease + 会话双层锁（忙会话 409）；协作式取消、单调时钟 deadline、原子工具准入（停止检查、配额记账、在途登记同锁完成） |
| **受控写入** | 写操作收敛到 Action 链路并校验写能力白名单；高危写二次确认，确认态显式 `null` 防止旧元数据复活；写结果未知时锁止后续写入，取消不回滚已派发写 |
| **可视化工作台** | React 18 + TypeScript + Zustand 三栏 UI：20 种 SSE 事件流式渲染、请求所有权 + revision 防旧流覆盖、Cytoscape 知识图谱、执行审计面板、高危写确认卡片、查询结果分页与 CSV 导出 |
| **可观测与评测** | JSONL Trace + LLM 录制/回放；150 条分档 NL2SQL 用例按实体 / 路径 / SQL / 结果四层归因；12 个真实 AgentLoop 离线行为场景 |

---

## 系统架构

```mermaid
flowchart LR
    U[用户 / React Web] -->|POST /api/chat| API[FastAPI + SSE]
    API --> S[会话 lease + 初始化锁\n恢复 / 排队 / 运行锁]
    S --> A[AgentLoop]
    A --> P[确认恢复与请求准备\n经验 / 缓存 / 压缩]
    P --> L[LLM 多轮决策]
    L --> G[句柄校验 / 写确认 / 读防重]
    G -->|需要实际执行| C[ExecutionControl\n原子准入 / deadline / tool quota]
    G -->|缓存复用或校验失败| R
    C --> T[本地 registry 工具派发]
    T --> R[保留真实结果 / Trace\nObservation 回注后检查停止]
    R --> L
    T --> H[句柄缓存\npath_id / result_id]
    T --> Q[query_data\n内部生成 SQL + 执行 SQL]
    Q -->|HTTP| O[本体后端 /ontology]
    T -->|其他业务 HTTP 工具| O
    O --> DB[(MySQL yuyi)]
    API -->|取消接口 / 断连| C
    A --> E[有界 EventBuffer\n溢出 fail-closed 且无 done]
    E -->|SSE execution + revision| U
    E -->|协作停止| C
    G -->|高危写挂起且不计工具配额| F
    A --> F[worker 持运行锁保存会话\n最后释放锁与 lease]
    F --> SS[(Redis 可选)]
```

**一次请求的链路**：API 登记会话 lease → 同会话串行执行 → LLM 自主选择工具 → `ExecutionControl` 原子准入 → 工具结果以句柄回注 → 有界 SSE 推送事件 → 持锁保存会话 → 独立回执 `session_persistence`。

---

## 核心机制

### 1. 本体驱动的确定性 NL2SQL

- 本体包含 80 个对象类型、146 条关系（`ontology_backend/SupplyChain（供应链）.json`），同一"企业"可以扮演供应商、生产商、客户、承运商等角色
- `semantic_retrieval` 检索问题涉及的实体与关系路径，返回 `path_id` 句柄；`inspect_paths` 按需展开明细
- `query_data` 在本体路径上生成并执行 SQL（排序 / 分页 / 聚合下推），返回 `result_id` 句柄
- 大结果以句柄留在服务端，模型只看到摘要与预览，显著降低上下文 Token

### 2. 自研 Agent 运行时

- `core/agent/loop.py`：初始化、排队、原子准入、结果保留与持锁保存
- `core/runtime/budget.py`：Token 预算控制；`core/agent/compaction.py`：历史压缩与工具结果截断
- `core/storage/`：语义缓存（读写意图一致性校验）、计划缓存（命名槽位 + SQL 字面量边界，默认关闭）、Redis 会话存储
- `core/runtime/model_fallback.py`：主模型超时 / 限流时级联降级备用模型
- `core/learning/`：失败反思与学习型 Skill，人工审阅并关联测试通过后晋升为 verified

### 3. 执行控制与受控写入

| 机制 | 说明 |
|------|------|
| 会话生命周期 | 请求级 lease + 会话初始化 / 运行双层锁，同会话串行，忙删除返回 409 |
| 协作式停止 | 先 `POST /api/requests/{id}/cancel`（202 = 已受理）再中断客户端；仅在检查点停止，在途调用返回后才结束，**不回滚已派发写入** |
| deadline 与配额 | 默认 120 秒 / 24 次工具准入；单调时钟计时，停止检查与配额记账在同一把锁内完成 |
| 高危写确认 | `pending_action + confirm_token + TTL` 门控；确认态显式 `null` tombstone，防止旧元数据合并时"复活"旧 token |
| 写结果未知 | 锁止后续写入、禁止自动重试，直到人工核实 |
| 有界 SSE | 事件数 / 字节上限；溢出时 fail-closed 且不发送 `done` |

### 4. 可视化工作台

| 模块 | 说明 |
|------|------|
| 三栏布局 | 左侧本体工作区 + 会话列表，中间对话，右侧图谱与 Trace 审计；窄屏自动折叠 |
| SSE 流式协议 | `ReadableStream` + `TextDecoder` 增量解码，按 `\n\n` 分帧处理粘包；解析 thinking / skill_start / skill_end / query_result / execution_status / pending_confirmation / session_persistence / request_summary 等 20 种事件 |
| 请求所有权 | `ownsRequest()` + `navigationVersion` + `AbortController` + `revision`：旧请求的迟到事件不会覆盖新消息，会话切换的乱序响应直接丢弃 |
| 终态语义 | 只有显式 `done` 才算结束，EOF / HTTP 200 / `answer` 都不算；断流 fail-closed 标记「结果未知」并禁用重试，避免写操作被重复执行 |
| 执行审计面板 | 工具配额进度条、剩余时间 / 时限 / 排队耗时、在途调用（标明是否写操作）、停止原因、request_id |
| 知识图谱面板 | Cytoscape.js 力导向布局；点击节点高亮邻域、其余淡出；hover 显示属性卡片；可重置 / 适配视图 |
| 执行链路 | 每个工具 thinking → calling → done / error 状态机，可展开入参 / 出参 / 耗时 |
| 查询结果与 Trace | 结果表分页、来源字段开关、**导出 CSV**；总耗时 / LLM / 工具 / Token / 费用估算与事件时间线 |
| 会话管理 | 最近会话 + 全量抽屉（Esc 关闭）；持久化回执三态告警（saved / memory_only / unconfirmed），告警不重跑业务 |
| 前端测试 | Vitest + Testing Library 覆盖 Store、SSE hook、审计面板、CSV 导出；`role="status"` / `aria-meter` 无障碍 |

### 5. 可观测与评测

- **Trace**：`logs/trace.jsonl` 记录请求、工具、Token、错误；LLM 录制 / 回放可复现失败用例
- **NL2SQL benchmark**：150 条分档用例、135 条非拒答 Gold 快照，按实体识别 → 路径 → SQL → 结果四层定位最早错误层；2026-12-18 两轮优化后 `system` 单次全量复测端到端 **88.7%（133/150）**（L3 SQL 88.1%、L2 非空路径率 100%、L2 角色正确率 94.8%，对照 `naive_llm` 历史基线 61.3%）
- **Agent behavior**：12 个使用真实 `AgentLoop` + 脚本化模型 / 工具 I/O 的离线行为场景，独立 transcript grader 判分
- 详细口径见 [评测与证据](docs/评测与证据.md)

---

## 快速开始

### 环境要求

- Python 3.11+（开发环境为 3.12）
- Node.js 20+（开发环境为 22）
- MySQL 8（演示库 `yuyi`）、Redis（可选，未启用时退化为内存会话）
- 兼容 OpenAI 协议的 LLM 服务

### 1. 配置

```powershell
Copy-Item .env.example .env
# 编辑 .env，至少填写 LLM_API_KEY 与 ONTOLOGY_DB_PASSWORD
```

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `LLM_API_KEY` | LLM 服务 API Key | —（必填） |
| `LLM_BASE_URL` | LLM 服务地址（OpenAI 兼容） | `http://10.224.167.1:3008/v1` |
| `LLM_MODEL` | 模型名称 | `gpt-5.4-SwedenCentral` |
| `LLM_PROVIDER` | 协议类型（openai / anthropic / azure） | `openai` |
| `LLM_API_MODE` | OpenAI 接口模式（responses / chat） | `responses` |
| `TOOL_BACKEND` | 工具后端通道（mcp / http） | `mcp` |
| `AGENT_SERVICE_HOST` / `AGENT_SERVICE_PORT` | Agent API 监听地址 / 端口 | `0.0.0.0` / `8000` |
| `REDIS_ENABLED` | 是否启用 Redis 会话持久化 | `true` |
| `ONTOLOGY_DB_HOST` / `ONTOLOGY_DB_PORT` | MySQL 地址 / 端口 | `127.0.0.1` / `3306` |
| `ONTOLOGY_DB_USER` / `ONTOLOGY_DB_PASSWORD` | MySQL 账号 / 密码 | `root` / —（必填） |
| `ONTOLOGY_DB_NAME` | 本体业务数据库 | `yuyi` |
| `AGENT_API_KEY` / `VITE_AGENT_API_KEY` | 本地演示用 API Key（`X-API-Key` 请求头） | `demo-key` |

完整变量清单见 [.env.example](.env.example)。

### 2. 后端

```powershell
.venv\Scripts\Activate.ps1        # 或使用自己的虚拟环境
pip install -r requirements.txt
python api.py                     # 启动 API（含 /ontology 本体后端），默认 8000
```

### 3. 前端

```powershell
cd frontend
npm install
npm run dev                       # http://localhost:5173，/api 代理到 8000
```

浏览器打开 **http://localhost:5173** 即可使用。也可以在 VS Code 的「运行任务」中选择 **Agent full stack local**（见 `.vscode/tasks.json`，前端使用 5183 端口）一键同时启动前后端。

### 4. 单端口部署

```powershell
cd frontend
npm run build                     # 输出到 frontend/dist
cd ..
uvicorn api:app --host 0.0.0.0 --port 8000
```

后端会自动托管 `frontend/dist/`，访问 `http://服务器IP:8000` 即可。

### 5. 演示数据（可选）

```powershell
# 幂等同步本体结构
.venv\Scripts\python.exe scripts\expand_supply_chain_ontology.py

# 建 80 张实体表并写入种子数据
.venv\Scripts\python.exe scripts\seed_yuyi_db.py --database yuyi_synth

# 生成关系感知合成数据（每表 20 条，共 1600 条）
.venv\Scripts\python.exe scripts\generate_supply_chain_data.py --database yuyi_synth --rows-per-table 20

# 建索引并做只读审计
.venv\Scripts\python.exe scripts\ensure_relation_indexes.py --database yuyi_synth --apply
.venv\Scripts\python.exe scripts\audit_supply_chain_db.py --database yuyi_synth
```

### 可以这样问

- 查询企业列表
- 查询张三所在企业的销售订单
- 中国移动的每张销售订单分别买了哪些产品、各多少件？
- 订单 `so001` 发货后由哪家承运商企业运输？
- FusionServer 2288 的 BOM 用到哪些物料？
- 富士康作为供应商对应哪些采购订单？

更多已验证的多跳问题见 [当前数据库多跳查询题库](docs/当前数据库多跳查询题库.md)。

---

## 项目结构

```text
.
├── api.py                      # FastAPI 入口：/api/chat SSE、会话、配置、静态托管、/ontology 挂载
├── main.py                     # 命令行交互入口
├── config/                     # LLM / Redis / 后端地址 / 系统提示词 / 经验规则
├── core/
│   ├── agent/                  # 请求准备、AgentLoop、工具调用、确认门控、句柄、写策略
│   ├── runtime/                # Token 预算、执行控制、异常、模型降级
│   ├── storage/                # 语义缓存、计划缓存、Redis 会话存储
│   ├── observability/          # 日志、JSONL Trace、LLM 录制 / 回放
│   ├── learning/               # 经验反思与学习型 Skill
│   └── tools/                  # 统一工具执行器与 MCP 客户端
├── skills/                     # 技能实现 + 按需加载的 .md 文档
├── ontology_backend/           # 本体关系与 MySQL 数据后端（MCP / HTTP 双入口）
├── frontend/                   # React 18 + TypeScript + Vite 可视化工作台
│   └── src/
│       ├── App.tsx             # 三栏布局
│       ├── store.ts            # Zustand 会话状态（请求所有权 / revision）
│       ├── hooks/              # useStreamingChat（SSE 状态机）、useSessions、useWorkspaceInfo
│       └── components/         # Header、ChatMessages、MessageBubble、GraphPanel、ExecutionPanel…
├── benchmark/                  # 150 条 NL2SQL 用例、Gold 快照、行为评测与报告
├── scripts/                    # 本体扩展、建表种子、合成数据、验证脚本
├── tests/                      # pytest 单元与 API 集成测试
├── docs/                       # 架构、评测、设计专题与实现说明
└── logs/                       # trace.jsonl / experience.jsonl（已 gitignore）
```

---

## 接口

### Agent API

除 `/api/health` 与 `/api/docs` 外，所有 `/api/*` 接口需在请求头携带 `X-API-Key`（本地默认 `demo-key`）。

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/chat` | 发送消息，返回 SSE 事件流 |
| POST | `/api/requests/{request_id}/cancel` | 协作式取消（202 = 已受理） |
| GET | `/api/sessions` | 会话列表 |
| GET / DELETE | `/api/session/{session_id}` | 获取 / 删除会话 |
| GET / PUT | `/api/config/llm` | 读取 / 更新 LLM 配置 |
| GET | `/api/config/ontology` | 本体摘要（对象类型清单） |
| GET | `/api/redis/status` | Redis 状态 |
| GET | `/api/health` | 健康检查 |
| GET | `/api/docs` | Swagger 文档 |

<details>
<summary><b>SSE 事件类型（节选）</b></summary>

```jsonc
{"type": "session",               "session_id": "...", "request_id": "req_..."}
{"type": "execution_status",      "execution": { "revision": 3, "state": "running", "tool_calls": 1, "max_tool_calls": 24, "in_flight": {...} }}
{"type": "thinking",              "skill": "semantic_retrieval"}
{"type": "skill_start",           "skill": "query_data", "tool_call_id": "...", "params_preview": "..."}
{"type": "skill_end",             "skill": "query_data", "success": true, "duration_ms": 184}
{"type": "query_result",          "table": { "result_id": "R1", "columns": [...], "rows": [...], "row_count": 24 }}
{"type": "graph_update",          "data": { "nodes": [...], "edges": [...] }}
{"type": "answer_chunk",          "text": "..."}
{"type": "answer",                "text": "..."}
{"type": "pending_confirmation",  "confirm_token": "...", "plan": "..."}
{"type": "request_summary",       "request_id": "req_...", "total_tokens": 23299, "timeline": [...]}
{"type": "session_persistence",   "status": "saved | memory_only | unconfirmed"}
{"type": "error",                 "code": "...", "message": "...", "hint": "..."}
{"type": "done"}
```

</details>

### 工具下游接口（挂载在 `/ontology`）

| 技能 | 方法 | 路径 | 说明 |
|------|------|------|------|
| `list_entities` | GET | `/ontology/objectTypes` | 列出可用对象类型 |
| `semantic_retrieval` | POST | `/ontology/semantic-retrieval` | 按实体名检索关联路径 |
| `generate_sql` | POST | `/ontology/generate-sql` | 按本体路径生成 MySQL SQL |
| `execute_sql` | POST | `/ontology/execute-sql` | 执行只读 SQL |
| `query_action` | POST | `/ontology/queryAction` | 查询可触发的业务规则 |
| `func_execute` | POST | `/ontology/executeAction` | 执行业务函数（写操作，支持 undo） |
| `add_action` | POST | `/ontology/registerAction` | 动态注册业务 action |

---

## 测试与评测

```powershell
# Python 测试（离线门禁，2026-12-18 复跑 1119 项通过）
.venv\Scripts\python.exe -m pytest -q

# 前端：类型检查 + 单元测试 + 生产构建
cd frontend
npm run typecheck
npm test                          # Vitest：126 项通过
npm run build
```

| 评测 | 结果 | 说明 |
|------|------|------|
| 前端 Vitest | 126 项通过 | Store、SSE 状态机、执行审计面板、CSV 导出等 |
| Python pytest | 1119 项通过（2026-12-18 复跑） | Agent 状态机、确认门控、缓存、预算、会话存储、API 链路、本体完整性 |
| 离线行为评测 | 启用控制 12/12；仅禁用取消 / deadline / quota 准入的诊断消融 5/12 | 真实 `AgentLoop` + 脚本化 I/O，验证执行控制契约，不代表模型准确率 |
| 历史 composed 对照 | system 18/30、naive 23/30、no-heuristics 18/30（30 条 seed） | 如实记录负向结果，不是当前 AgentLoop 成绩 |
| 真实只读联调 | 「查询企业列表」返回 78 家企业；「查询张三所在企业的销售订单」返回 24 条 | 演示库 `yuyi`：80 张本体表，约 3.3 万行 |

---

## 文档导航

- [项目总览](docs/项目总览.md)：定位、主链路、能力与边界
- [架构深潜](docs/架构深潜.md)：AgentLoop、会话状态、工具、缓存、持久化边界
- [运行控制与行为评测](docs/运行控制与行为评测.md)：协作取消、原子准入、有界 SSE 与离线消融
- [长会话记忆与事实新鲜度](docs/长会话记忆与事实新鲜度.md)：摘要、证据时效、动态数据重查
- [评测与证据](docs/评测与证据.md)：NL2SQL 负向结果、行为评测口径与限制
- [产品对比与设计理念](docs/产品对比与设计理念.md)：本体理念与框架参考
- [全部文档](docs/README.md)

---

## 说明与边界

- 本项目是**单实例**架构：lease 与同会话锁为进程内锁，不是分布式锁；Redis 持久化不等于 exactly-once
- 取消与 deadline 是**协作式检查**，不硬杀在途 I/O，也不回滚已发生的写操作
- 高危写确认降低误操作风险，不等价于权限系统或事务级幂等；写结果未知时锁止写入需人工核实
- 行为评测为离线脚本 I/O，证明程序行为契约，不代表真实模型准确率；NL2SQL benchmark 的正式全量 baseline 与多 trial 仍在完善
- 演示库包含大量明确标记的虚构演示数据（如「华辰计算科技（演示）」）
- 浏览器构建产物中的 `VITE_AGENT_API_KEY` 是公开的演示值；生产部署请先实现服务端用户认证与访问控制

---

## License

[MIT](LICENSE) © 2026 1912080059