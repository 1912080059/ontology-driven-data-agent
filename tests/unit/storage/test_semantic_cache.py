from __future__ import annotations

from core.storage import cache as cache_module
from core.storage.cache import SemanticCache


def make_cache(**kwargs) -> SemanticCache:
    return SemanticCache(
        enabled=True,
        threshold=kwargs.pop("threshold", 0.8),
        direct_threshold=kwargs.pop("direct_threshold", 0.95),
        ttl_seconds=kwargs.pop("ttl_seconds", 60),
        max_size=kwargs.pop("max_size", 2),
        **kwargs,
    )


def test_static_entry_hits_and_reports_direct_threshold() -> None:
    cache = make_cache()
    cache.set("s1", "什么是本体", "概念说明", [1.0, 0.0], "cfg", "ontology")

    result = cache.get("s1", [1.0, 0.0], "cfg", "ontology", "什么是本体")

    assert result == {
        "answer": "概念说明",
        "cached_question": "什么是本体",
        "similarity": 1.0,
        "direct": True,
    }
    assert cache.stats()["hits"] == 1


def test_write_entries_are_not_cached_and_cross_intent_hit_is_blocked() -> None:
    cache = make_cache()
    cache.set("s1", "删除企业", "已删除", [1.0, 0.0], "cfg", "ontology")
    assert cache.stats()["size"] == 0

    cache.set("s1", "什么是本体", "概念说明", [1.0, 0.0], "cfg", "ontology")
    assert cache.get("s1", [1.0, 0.0], "cfg", "ontology", "删除企业") is None
    assert cache.stats()["intent_blocked"] == 1


def test_threshold_and_signatures_prevent_false_hits() -> None:
    cache = make_cache(threshold=0.9)
    cache.set("s1", "什么是本体", "概念说明", [1.0, 0.0], "cfg", "ontology")

    assert cache.get("s1", [0.7, 0.7], "cfg", "ontology", "什么是本体") is None
    assert cache.get("s1", [1.0, 0.0], "other", "ontology", "什么是本体") is None
    assert cache.get("s1", [1.0, 0.0], "cfg", "other", "什么是本体") is None


def test_expired_entries_are_pruned(monkeypatch) -> None:
    now = 1000.0
    monkeypatch.setattr(cache_module.time, "time", lambda: now)
    cache = make_cache(ttl_seconds=10)
    cache.set("s1", "什么是本体", "概念说明", [1.0], "cfg", "ontology")

    now = 1011.0

    assert cache.get("s1", [1.0], "cfg", "ontology", "什么是本体") is None
    assert cache.stats()["size"] == 0


def test_capacity_evicts_oldest_and_clear_session_invalidates_all() -> None:
    cache = make_cache(max_size=2)
    cache.set("s1", "什么是本体", "一", [1.0, 0.0], "cfg", "ontology")
    cache.set("s1", "什么是主键", "二", [0.0, 1.0], "cfg", "ontology")
    cache.set("s1", "什么是外键", "三", [-1.0, 0.0], "cfg", "ontology")

    assert cache.get("s1", [1.0, 0.0], "cfg", "ontology", "什么是本体") is None
    assert cache.clear_session("s1") == 2
    assert cache.stats()["size"] == 0