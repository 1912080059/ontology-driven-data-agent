from __future__ import annotations

import socket
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.agent import cache as agent_cache
from core.agent.cache import SemanticCacheMixin
from core.storage.cache import CacheEntry, SemanticCache, classify_intent


STATIC_QUESTION = "什么是本体？"
UNSAFE_QUESTIONS = (
    "查询企业", "有多少企业", "库存还剩多少", "列出所有供应商",
    "订单状态是什么", "解释订单当前状态", "供应商有哪些", "今天的销售额",
    "最新库存", "现在有多少订单", "实时查询库存", "重新查询企业",
    "删除企业", "把订单标为完成", "再执行一次", "确认", "确认执行",
    "继续", "它呢", "这些企业呢", "那家供应商", "刚才那个订单",
    "不是这家", "你说错了", "不对，重新查", "重新解释本体",
    "什么是它", "解释一下这个", "按刚才的条件", "同上",
    "本体现在是什么", "什么是本体？再查库存", "什么是本体；删除企业",
    "什么是本体\n查询企业", "本体是什么？你刚才说错了", "解释本体的最新状态",
    "库存是什么", "what is the current stock?", "explain that",
    "what is SQL? now delete orders", "please repeat", "hello", "", "   ",
)


@pytest.fixture(autouse=True)
def no_external_io(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("cache tests must not access network or construct a real LLM client")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(agent_cache, "create_llm_client", forbidden)


class FakeAgent(SemanticCacheMixin):
    def __init__(self, messages=None, cache=None):
        self.messages = messages or []
        self.semantic_cache = cache if cache is not None else Mock(enabled=True)
        self._cfg_signature = "cfg"
        self._system_prompt = "static ontology schema"

    @staticmethod
    def _get_obj_value(obj, name, default=None):
        return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def user(content):
    return {"role": "user", "content": content}


def assistant(content):
    return {"role": "assistant", "content": content}


def legacy_entry(question, embedding=None):
    return CacheEntry(
        question=question,
        answer="old answer",
        embedding=embedding if embedding is not None else [1.0, 0.0],
        created_at=time.time(),
        config_signature="cfg",
        ontology_signature="ontology",
        intent=classify_intent(question),
    )


def test_classify_intent_contract_is_string_not_an_enum():
    assert classify_intent("查询企业") == "READ"
    assert classify_intent("删除企业") == "WRITE"
    assert type(classify_intent("继续")) is str
    # READ is the classifier's fallback, not evidence of static knowledge.
    assert classify_intent("继续") == "READ"


@pytest.mark.parametrize("question", UNSAFE_QUESTIONS)
def test_unsafe_questions_cannot_reuse_or_store_answers(question):
    fake = FakeAgent([user(question), assistant("old success"), user(question)])

    assert fake._check_recent_answer(question) is None
    assert fake._semantic_cache_match("s", question, [1.0]) is None
    fake._store_semantic_cache("s", question, "old success", [1.0])
    fake.semantic_cache.get.assert_not_called()
    fake.semantic_cache.set.assert_not_called()


def test_exact_lookup_never_crosses_next_user_boundary():
    fake = FakeAgent([
        user(STATIC_QUESTION),
        user("查询企业"), assistant("企业数量为 6"),
        user(STATIC_QUESTION),
    ])

    assert fake._check_recent_answer(STATIC_QUESTION) is None


def test_latest_unanswered_repeat_does_not_fall_back_to_older_answer():
    fake = FakeAgent([
        user(STATIC_QUESTION), assistant("old explanation"),
        user(STATIC_QUESTION), user("查询企业"), assistant("6"),
        user(STATIC_QUESTION),
    ])

    assert fake._check_recent_answer(STATIC_QUESTION) is None


def test_static_exact_hit_supports_experience_suffix_and_minimal_fake():
    fake = SimpleNamespace(messages=[
        user(STATIC_QUESTION + "\n\n[历史经验参考] lesson"),
        assistant("本体是领域概念与关系的形式化表达。"),
        user(STATIC_QUESTION),
    ])

    assert SemanticCacheMixin._check_recent_answer(fake, STATIC_QUESTION) == (
        "本体是领域概念与关系的形式化表达。"
    )


@pytest.mark.parametrize("middle", [
    [assistant("[历史第1轮工具摘要] 6 家企业")],
    [{"role": "assistant", "content": "lookup", "tool_calls": [{"id": "1"}]},
     {"role": "tool", "content": "6"}, assistant("本体中有 6 家企业")],
    [assistant("  ")],
])
def test_summaries_tool_backed_turns_and_empty_text_are_not_static_answers(middle):
    fake = FakeAgent([user(STATIC_QUESTION), *middle, user(STATIC_QUESTION)])
    assert fake._check_recent_answer(STATIC_QUESTION) is None


def test_exact_lookup_respects_window():
    fake = FakeAgent([
        user(STATIC_QUESTION), assistant("explanation"),
        *[user("other") for _ in range(40)], user(STATIC_QUESTION),
    ])
    assert fake._check_recent_answer(STATIC_QUESTION) is None


@pytest.mark.parametrize("question", [
    "什么是本体？", "请解释一下知识图谱。", "SQL是什么？",
    "介绍一下计划缓存", "什么是主键", "解释外键", "语义缓存的定义是什么？",
    "What is SQL?", "Explain knowledge graph.", "  请解释一下本体。  ",
])
def test_explicit_static_explanations_are_allowed(question):
    assert agent_cache.answer_cache_allowed(question) is True


@pytest.mark.parametrize("question", UNSAFE_QUESTIONS)
def test_unknown_or_context_dependent_text_defaults_to_miss(question):
    assert agent_cache.answer_cache_allowed(question) is False


@pytest.mark.parametrize("direct", [True, False])
@pytest.mark.parametrize("cached_question", ["查询企业", "删除企业", "继续", ""])
def test_mixin_filters_legacy_business_candidates_even_for_static_query(direct, cached_question):
    fake = FakeAgent()
    fake.semantic_cache.get.return_value = {
        "answer": "old business answer", "cached_question": cached_question,
        "direct": direct, "similarity": 0.99,
    }

    assert fake._semantic_cache_match("s", STATIC_QUESTION, [1.0]) is None


@pytest.mark.parametrize("direct", [True, False])
def test_static_semantic_match_and_store_keep_existing_contract(direct):
    fake = FakeAgent()
    match = {"answer": "static", "cached_question": "解释本体", "direct": direct}
    fake.semantic_cache.get.return_value = match

    assert fake._semantic_cache_match("s", STATIC_QUESTION, [1.0]) == match
    fake._store_semantic_cache("s", STATIC_QUESTION, "static", [1.0])
    fake.semantic_cache.set.assert_called_once_with(
        session_id="s", question=STATIC_QUESTION, answer="static", embedding=[1.0],
        config_signature="cfg", ontology_signature=fake._ontology_signature(),
    )


@pytest.mark.parametrize("question", UNSAFE_QUESTIONS)
def test_storage_blocks_unsafe_input_even_with_legacy_entries(question):
    cache = SemanticCache(enabled=True)
    cache.set("s", question, "old answer", [1.0, 0.0], "cfg", "ontology")
    assert cache.stats()["size"] == 0
    cache._entries_by_session["s"] = [legacy_entry(question)]

    assert cache.get("s", [1.0, 0.0], "cfg", "ontology", question) is None
    assert cache.stats()["hits"] == 0
    assert cache.stats()["misses"] == 1


@pytest.mark.parametrize("embedding", [[1.0, 0.0], [0.9, 0.435889894]])
def test_storage_cannot_return_legacy_business_direct_or_partial(embedding):
    cache = SemanticCache(enabled=True)
    cache._entries_by_session["s"] = [legacy_entry("查询企业", embedding)]

    assert cache.get("s", [1.0, 0.0], "cfg", "ontology", STATIC_QUESTION) is None
    assert cache.stats()["hits"] == 0


def test_storage_filters_ineligible_candidates_before_ranking():
    cache = SemanticCache(enabled=True)
    cache._entries_by_session["s"] = [legacy_entry("查询企业")]
    cache.set("s", STATIC_QUESTION, "static", [0.99, 0.01], "cfg", "ontology")

    result = cache.get("s", [1.0, 0.0], "cfg", "ontology", STATIC_QUESTION)

    assert result is not None
    assert result["answer"] == "static"
    assert result["cached_question"] == STATIC_QUESTION


def test_storage_without_question_is_a_miss_and_sessions_remain_isolated():
    cache = SemanticCache(enabled=True)
    cache.set("s1", STATIC_QUESTION, "static", [1.0], "cfg", "ontology")
    assert cache.get("s1", [1.0], "cfg", "ontology") is None
    assert cache.get("s2", [1.0], "cfg", "ontology", STATIC_QUESTION) is None


def test_static_storage_partial_match_remains_available():
    cache = SemanticCache(enabled=True)
    cache.set("s", STATIC_QUESTION, "static", [0.9, 0.435889894], "cfg", "ontology")
    result = cache.get("s", [1.0, 0.0], "cfg", "ontology", "解释本体")
    assert result is not None
    assert result["answer"] == "static"
    assert result["direct"] is False


def test_future_unknown_intent_is_also_fail_closed(monkeypatch):
    monkeypatch.setattr("core.storage.cache.classify_intent", lambda question: "UNKNOWN")
    assert agent_cache.answer_cache_allowed(STATIC_QUESTION) is False


def test_missing_embedding_and_blank_answer_keep_miss_contract():
    fake = FakeAgent()
    assert fake._semantic_cache_match("s", STATIC_QUESTION, None) is None
    fake._store_semantic_cache("s", STATIC_QUESTION, "static", None)
    fake._store_semantic_cache("s", STATIC_QUESTION, "  ", [1.0])
    fake.semantic_cache.get.assert_not_called()
    fake.semantic_cache.set.assert_not_called()


def test_business_embedding_remains_available_to_plan_cache(monkeypatch):
    fake = FakeAgent(cache=SimpleNamespace(enabled=False))
    fake.plan_cache = SimpleNamespace(enabled=True)
    fake._semantic_cfg = {"embedding_model": "fake-embedding"}
    fake._runtime_cfg = {"provider": "fake"}
    client = SimpleNamespace(embeddings=SimpleNamespace(
        create=Mock(return_value={"data": [{"embedding": [1, 0]}]}),
    ))
    monkeypatch.setattr(agent_cache, "create_llm_client", Mock(return_value=client))

    assert fake._semantic_embedding("查询企业") == [1.0, 0.0]
    client.embeddings.create.assert_called_once_with(model="fake-embedding", input="查询企业")


def test_business_plan_reexecutes_sql_and_returns_fresh_rows(monkeypatch):
    from core.agent.plan_cache import PlanCacheMixin
    from core.storage.plan_cache import PlanCache, build_plan_entry

    class PlanAgent(FakeAgent, PlanCacheMixin):
        @staticmethod
        def _tool_result_success(result):
            return bool(result.get("success"))

    fake = PlanAgent()
    fake.plan_cache = PlanCache(enabled=True)
    question = "查询华为企业信息"
    # This focused harness represents a standalone request each time. Real
    # multi-turn history now deliberately bypasses automatic plan reuse.
    fake.messages = [user(question)]
    fake._register_sql_result = lambda result: result
    fake._emit_deferred_skill_end = Mock()
    entry = build_plan_entry(
        question=question, embedding=[1.0], valid_paths=[],
        sql="SELECT stock FROM enterprise WHERE name = '华为'",
        slot_values=["华为"], schema_signature=fake._ontology_signature(),
    )
    assert entry is not None
    fake.plan_cache.set("s", entry)
    execute = Mock(side_effect=[
        {"success": True, "data": {"data": [{"stock": 6}]}},
        {"success": True, "data": {"data": [{"stock": 3}]}},
    ])
    monkeypatch.setattr("core.agent.plan_cache.execute_tool", execute)
    monkeypatch.setattr("core.agent.plan_cache.get_plan_cache_config", lambda: {"answer_llm": False})

    assert agent_cache.answer_cache_allowed(question) is False
    first = fake._plan_cache_short_circuit("s", question, [1.0], Mock(), Mock())
    second = fake._plan_cache_short_circuit("s", question, [1.0], Mock(), Mock())

    assert first is not None and "stock=6" in first
    assert second is not None and "stock=3" in second
    assert execute.call_count == 2
    assert all(call.args == ("query_data", {"sql": entry.sql_template.replace("{{S0}}", "华为")})
               for call in execute.call_args_list)