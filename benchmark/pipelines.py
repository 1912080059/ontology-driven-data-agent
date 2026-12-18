# -*- coding: utf-8 -*-
"""三条对照链路的适配器。

- `system`：完整系统，走真实 AgentLoop + skills（HTTP 后端）
- `naive_llm`：只给 `SHOW CREATE TABLE` + 问题，直接产出 SQL，不经本体
- `no_heuristics`：同 `system`，但把检索与 SQL 编译在**本进程内**改道并关闭全部启发式；
  改道只发生在评测进程，不修改 skills 源码、不写任何持久化配置

分层入口（L1/L2/L3）对本体链路是显式的三段调用，供隔离口径使用；
`naive_llm` 没有这三层，统一返回 `supported=False`。
"""
from __future__ import annotations

import json
import os
import re
import uuid
from contextlib import contextmanager
from typing import Any

from benchmark import ontology_api
from benchmark.llm_client import CostMeter, EvalLLM

REFUSAL_MARKER = "__CANNOT_ANSWER__"

_ENTITY_SYSTEM_PROMPT = """你是供应链本体的实体抽取器。
下面是本体里全部对象类及其属性，你只能从中选择对象类名：

{catalog}

任务：读用户问题，输出回答该问题所需的对象类名列表。
要求：
- 覆盖问题涉及的全部对象类：筛选对象、明确的中间业务单据/环节（如 供应合同、采购订单、销售订单、发货单、运输任务、维护工单、BOM明细、物料清单、工序、工艺路线、工作中心）以及最终输出对象。
- 问题问"哪家企业/供应商企业/客户企业/生产企业/承运商企业/服务商"等主体时，要包含 企业 以及承载该角色的对象类（供应商供货→供应合同；采购→采购订单；客户/销售→销售订单；承运→承运商或运输任务；服务→维护工单）。若问题只是问某单据自身的属性（如"发货单的承运商和运单号"），不要额外添加 承运商、企业 等对象类。
- 产品名、企业名、人名、单号是筛选值而非对象类；不要添加问题未提到的对象类；同一对象类只输出一次。
输出严格的 JSON，不要任何解释、不要代码块：
{{"answerable": true, "entities": ["对象类名", ...]}}
若本体完全无法覆盖该问题（缺少对应对象类或属性），输出：
{{"answerable": false, "entities": []}}"""

_SQL_PAYLOAD_SYSTEM_PROMPT = """你是本体驱动的 SQL 编译参数生成器。
系统已经给出一条语义路径（节点与可用字段），你只需决定：输出哪些列、加什么过滤、要不要聚合。

字段引用格式必须是 `对象类名.属性名`；路径中同名对象类多次出现时用尾部序号区分
（如 企业1 表示路径中第 1 个企业节点，企业2 表示路径中第 2 个企业节点）。

【选列规则（严格执行）】
1. output 只放"回答问题所必需的结果列"：问题问几个要素就输出几列，不多不少；
   用于筛选/定位的字段不要再放进 output（例如按名称=某值时，name 只出现在 where）。
2. 不要额外输出主键/外键 id 或其他无关属性。只有问题明确要"编号/单号/号/ID"时，
   才输出对应的 id 或单号类字段（如 document_no、invoice_no、transaction_no 等）。
3. 问"是谁/哪家/哪款/哪台/什么/哪些"时，输出该对象用于辨识的字段（通常是 name，
   如"哪家企业"→企业.name，"哪款产品"→产品.name）；问"多少/数量/金额/得分"时输出对应数值字段；
   问"什么时间/日期"时输出对应时间字段；问"哪张/哪条 + 记录"时输出该记录的 id 或单号字段。
4. 问"两边分别是谁/各自是什么"这类比较问题时，每个角色各输出一列，用路径中的
   企业序号（企业1/企业2…）对应其关系角色（如 生产企业/客户/供应商/承运商/服务商）。
5. 只有当问题明确要求汇总统计（合计/总和/平均/最大/最小/一共多少个/每种各多少）时才用聚合：
   聚合放 aggregations（可带 alias），分组维度放 group_by；此时 output 只放非聚合的分组维度，
   不要再把聚合字段原样放进 output。问"数量/金额/得分是多少"通常输出对应明细字段（除非明确要合计）。
   不需要聚合时 aggregations 与 group_by 必须为空数组。
6. where 只写问题里明确给出的筛选条件：名称/编号/状态/日期等按字段含义选列，值保持原值；
   operator 只能用 =、>、<、like；等值用 =，包含/模糊用 like。
7. 不要输出 SQL、不要解释。

输出严格的 JSON，不要任何解释、不要代码块：
{"output": ["对象类.字段", ...],
 "where": [{"key": "对象类.字段", "operator": "=", "value": "值"}],
 "group_by": ["对象类.字段", ...],
 "aggregations": [{"func": "sum", "field": "对象类.字段", "alias": "别名"}]}"""

_NAIVE_SYSTEM_PROMPT = """You are a text-to-SQL engine for MySQL.
Given the DDL below and a question in Chinese, output exactly one SELECT statement.

{ddl}

Rules:
- Output only the SQL, no explanation, no code fence.
- Use only tables and columns that appear in the DDL.
- If the schema cannot answer the question, output exactly: """ + REFUSAL_MARKER


def _parse_json_object(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?|```$", "", str(text or "").strip(), flags=re.M).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError(f"未从模型输出里解析出 JSON：{cleaned[:200]}")
    return json.loads(cleaned[start:end + 1])


def _strip_sql_fence(text: str) -> str:
    cleaned = re.sub(r"^```(?:sql)?|```$", "", str(text or "").strip(), flags=re.M).strip()
    return cleaned


def _llm_call(llm: EvalLLM, system_prompt: str, user_prompt: str, meter: CostMeter) -> tuple[str, str]:
    """统一承载一次 LLM 调用，返回 `(内容, 错误串)`，不把异常抛给整轮评测。

    全量跑批（150 题 × 3 链路 × 3 trial）历时数小时，一次网络抖动或单次限流
    不该报废已经跑完的结果。因此这里把失败降级为「该条用例失败」。

    但整体不可用（密钥错误、额度耗尽、网关 5xx）必须仍然显式失败：
    `run_eval` 会统计 llm_error 占比，超过阈值即判定本轮无效并以非零码结束，
    避免把「全 0」当成一份合法基线。
    """
    try:
        return llm.complete(system_prompt, user_prompt, meter), ""
    except Exception as exc:  # noqa: BLE001 - 单条调用失败不应中断整轮
        return "", f"llm_error: {type(exc).__name__}: {exc}"


@contextmanager
def evaluation_isolation():
    """关闭语义缓存、计划缓存与经验注入，避免评测污染生产状态、指标虚高。"""
    overrides = {
        "SEMANTIC_CACHE_ENABLED": "false",
        "PLAN_CACHE_ENABLED": "false",
        "EXPERIENCE_ENABLED": "false",
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class BasePipeline:
    name = ""
    supports_layers = True

    def __init__(self, llm: EvalLLM) -> None:
        self.llm = llm

    def extract_entities(self, question: str, meter: CostMeter) -> dict[str, Any]:
        raise NotImplementedError

    def retrieve_path(self, entities: list[str], meter: CostMeter) -> dict[str, Any]:
        raise NotImplementedError

    def compile_sql(self, question: str, valid_paths: list[dict], meter: CostMeter) -> dict[str, Any]:
        raise NotImplementedError

    def end_to_end(self, question: str, meter: CostMeter) -> dict[str, Any]:
        raise NotImplementedError


class OntologyPipeline(BasePipeline):
    """本体链路的分层实现，`system` 与 `no_heuristics` 的公共部分。"""

    def __init__(self, llm: EvalLLM, heuristics: dict | None = None) -> None:
        super().__init__(llm)
        self.heuristics = heuristics
        self._catalog = ontology_api.entity_catalog()

    def extract_entities(self, question: str, meter: CostMeter) -> dict[str, Any]:
        raw, llm_error = _llm_call(
            self.llm, _ENTITY_SYSTEM_PROMPT.format(catalog=self._catalog), question, meter
        )
        if llm_error:
            return {"entities": [], "refused": False, "error": llm_error, "llm_error": True}
        try:
            payload = _parse_json_object(raw)
        except ValueError as exc:
            return {"entities": [], "refused": False, "error": str(exc), "llm_error": False}
        entities = [str(e) for e in (payload.get("entities") or [])]
        return {
            "entities": entities,
            "refused": not bool(payload.get("answerable", True)),
            "error": "",
            "llm_error": False,
        }

    def retrieve_path(self, entities: list[str], meter: CostMeter) -> dict[str, Any]:
        if not entities:
            return {"valid_paths": [], "refused": True, "error": "无实体输入", "raw": {}}
        result = ontology_api.semantic_retrieval(entities, heuristics=self.heuristics)
        paths = result.get("valid_paths") or []
        return {
            "valid_paths": paths,
            "refused": not paths,
            "error": str(result.get("note", "")) if not paths else "",
            "raw": result,
        }

    def compile_sql(self, question: str, valid_paths: list[dict], meter: CostMeter) -> dict[str, Any]:
        if not valid_paths:
            return {"sql": "", "refused": True, "error": "无可用路径", "llm_error": False}

        path = valid_paths[0]
        nodes = path.get("nodes", []) or []
        totals: dict[str, int] = {}
        for node in nodes:
            name = str(node.get("name", ""))
            totals[name] = totals.get(name, 0) + 1
        seen: dict[str, int] = {}
        labeled_nodes = []
        for node in nodes:
            name = str(node.get("name", ""))
            seen[name] = seen.get(name, 0) + 1
            label = f"{name}{seen[name]}" if totals.get(name, 0) > 1 else name
            labeled_nodes.append({"name": label, "properties": node.get("properties", [])})
        user_prompt = (
            f"问题：{question}\n\n"
            f"语义路径：{path.get('path', '')}\n"
            f"路径节点与可用字段（同名实体已按出现顺序编号，如 企业1/企业2）："
            f"{ontology_api.dumps(labeled_nodes)}"
        )
        raw, llm_error = _llm_call(self.llm, _SQL_PAYLOAD_SYSTEM_PROMPT, user_prompt, meter)
        if llm_error:
            return {"sql": "", "refused": False, "error": llm_error, "llm_error": True}
        try:
            payload = _parse_json_object(raw)
        except ValueError as exc:
            return {"sql": "", "refused": False, "error": str(exc), "llm_error": False}

        request = {
            "valid_paths": valid_paths,
            "output": [str(o) for o in (payload.get("output") or [])],
            "where": list(payload.get("where") or []),
            "group_by": [str(g) for g in (payload.get("group_by") or [])],
            "aggregations": list(payload.get("aggregations") or []),
        }
        compiled = ontology_api.generate_sql(request, heuristics=self.heuristics)
        if compiled.get("code") != 200:
            return {"sql": "", "refused": False,
                    "error": str(compiled.get("error") or compiled), "llm_error": False}
        return {"sql": str(compiled.get("sql") or ""), "refused": False, "error": "", "llm_error": False}

    def end_to_end(self, question: str, meter: CostMeter) -> dict[str, Any]:
        """默认端到端 = 分层串联（级联口径），子类可改为真实 agent 循环。"""
        step1 = self.extract_entities(question, meter)
        if step1["refused"]:
            return {"sql": "", "entities": [], "valid_paths": [], "refused": True, "error": ""}
        step2 = self.retrieve_path(step1["entities"], meter)
        if step2["refused"]:
            return {
                "sql": "", "entities": step1["entities"], "valid_paths": [],
                "refused": True, "error": step2["error"],
            }
        step3 = self.compile_sql(question, step2["valid_paths"], meter)
        return {
            "sql": step3["sql"],
            "entities": step1["entities"],
            "valid_paths": step2["valid_paths"],
            "refused": step3["refused"],
            "error": step3["error"],
        }


class SystemPipeline(OntologyPipeline):
    """完整系统：端到端复用真实 AgentLoop + skills 调用路径。"""

    name = "system"

    def __init__(self, llm: EvalLLM, use_agent: bool = True) -> None:
        super().__init__(llm, heuristics=None)
        self.use_agent = use_agent

    def end_to_end(self, question: str, meter: CostMeter) -> dict[str, Any]:
        if not self.use_agent:
            return super().end_to_end(question, meter)

        from core.agent_loop import AgentLoop

        loop = AgentLoop()
        session_id = f"eval::{self.name}::{uuid.uuid4().hex[:12]}"
        turns = {"count": 0}
        usages: list[dict] = []
        summaries: list[dict] = []

        def on_event(event: dict) -> None:
            if event.get("type") == "tool_call":
                turns["count"] += 1
            if event.get("type") == "llm_usage":
                usages.append(event)
            if event.get("type") == "request_summary":
                summaries.append(event)

        import time

        started = time.time()
        try:
            answer = loop.run(question, event_callback=on_event, session_id=session_id)
            error = ""
        except Exception as exc:  # noqa: BLE001 - 单条用例失败不应中断整轮评测
            answer, error = "", f"{type(exc).__name__}: {exc}"
        latency_ms = int((time.time() - started) * 1000)

        meter.record(
            {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": getattr(loop.budget, "total_tokens", 0),
                "cache_hit_tokens": 0,
            },
            latency_ms,
            turns=max(turns["count"], 1),
        )

        sql = str(getattr(loop, "_last_sql", "") or "")
        return {
            "sql": sql,
            "entities": ontology_api.path_node_names(getattr(loop, "_last_valid_paths", None)),
            "valid_paths": getattr(loop, "_last_valid_paths", None) or [],
            "refused": not sql,
            "error": error,
            "llm_error": bool(error),
            "answer": answer,
            "summary": summaries[-1] if summaries else {},
        }


class NoHeuristicsPipeline(OntologyPipeline):
    """完整系统但关闭全部启发式；开关随入参传递，仅在本次进程内生效。"""

    name = "no_heuristics"

    def __init__(self, llm: EvalLLM) -> None:
        super().__init__(
            llm,
            heuristics={
                "role_pruning": False,
                "required_relations": False,
                "sales_order_tail_patch": False,
                "materialize_roles": False,
            },
        )


class NaiveLLMPipeline(BasePipeline):
    """裸 LLM 基线：上下文只有建表语句与问题，不注入任何本体信息。"""

    name = "naive_llm"
    supports_layers = False

    def __init__(self, llm: EvalLLM) -> None:
        super().__init__(llm)
        self._system_prompt = _NAIVE_SYSTEM_PROMPT.format(ddl=ontology_api.show_create_tables())

    def extract_entities(self, question: str, meter: CostMeter) -> dict[str, Any]:
        return {"entities": [], "refused": False, "error": "", "supported": False}

    def retrieve_path(self, entities: list[str], meter: CostMeter) -> dict[str, Any]:
        return {"valid_paths": [], "refused": False, "error": "", "supported": False}

    def compile_sql(self, question: str, valid_paths: list[dict], meter: CostMeter) -> dict[str, Any]:
        return {"sql": "", "refused": False, "error": "", "supported": False}

    def end_to_end(self, question: str, meter: CostMeter) -> dict[str, Any]:
        content, llm_error = _llm_call(self.llm, self._system_prompt, question, meter)
        if llm_error:
            return {"sql": "", "entities": [], "valid_paths": [], "refused": False,
                    "error": llm_error, "llm_error": True}
        raw = _strip_sql_fence(content)
        if REFUSAL_MARKER in raw:
            return {"sql": "", "entities": [], "valid_paths": [], "refused": True,
                    "error": "", "llm_error": False}
        return {"sql": raw, "entities": [], "valid_paths": [], "refused": not raw,
                "error": "", "llm_error": False}


PIPELINE_NAMES = ("system", "naive_llm", "no_heuristics")


def build_pipeline(name: str, llm: EvalLLM, use_agent: bool = True) -> BasePipeline:
    if name == "system":
        return SystemPipeline(llm, use_agent=use_agent)
    if name == "no_heuristics":
        return NoHeuristicsPipeline(llm)
    if name == "naive_llm":
        return NaiveLLMPipeline(llm)
    raise ValueError(f"未知链路：{name}，可选 {list(PIPELINE_NAMES)}")
