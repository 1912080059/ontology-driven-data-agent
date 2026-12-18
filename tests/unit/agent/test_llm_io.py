from __future__ import annotations

import pytest

from core.agent.llm_io import LLMClientMixin

fingerprint = LLMClientMixin._tool_call_fingerprint


def test_handle_ids_do_not_break_dedup() -> None:
    """path_id 每次检索都重新分配，同参调用不应因此穿透防重。"""
    a = fingerprint("query_data", {"path_id": "P1", "output": ["企业.name"]})
    b = fingerprint("query_data", {"path_id": "P7", "output": ["企业.name"]})

    assert a == b


def test_substantive_params_still_separate_calls() -> None:
    a = fingerprint("query_data", {"path_id": "P1", "output": ["企业.name"]})
    b = fingerprint("query_data", {"path_id": "P1", "output": ["产品.name"]})

    assert a != b


def test_list_order_is_normalized() -> None:
    a = fingerprint("semantic_retrieval", {"entities": ["企业", "产品"]})
    b = fingerprint("semantic_retrieval", {"entities": ["产品", "企业"]})

    assert a == b


@pytest.mark.parametrize("tool,key,values", [
    ("handle_data", "attributes", ["stock", "reserved"]),
    ("handle_data", "list", [10, 20]),
    ("handle_data", "ranges", [[0, 100], [100, 200]]),
    ("query_data", "output", ["id", "name"]),
    ("query_data", "order_by", [{"field": "a"}, {"field": "b"}]),
    ("other_tool", "entities", ["企业", "产品"]),
])
def test_lists_are_ordered_by_default(tool, key, values):
    assert fingerprint(tool, {key: values}) != fingerprint(tool, {key: values[::-1]})


def test_nested_lists_are_not_sets_even_when_named_entities():
    a = {"payload": {"entities": ["a", "b"]}, "ranges": [[0, 100]]}
    b = {"payload": {"entities": ["b", "a"]}, "ranges": [[0, 100]]}
    assert fingerprint("semantic_retrieval", a) != fingerprint("semantic_retrieval", b)
    assert fingerprint("handle_data", {"ranges": [[0, 100]]}) != fingerprint(
        "handle_data", {"ranges": [[100, 0]]}
    )


def test_dictionary_key_order_remains_irrelevant():
    assert fingerprint("handle_data", {"list": [{"a": 1, "b": 2}]}) == fingerprint(
        "handle_data", {"list": [{"b": 2, "a": 1}]}
    )
