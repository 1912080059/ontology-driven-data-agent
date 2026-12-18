"""Legacy imports must share the canonical module, including monkeypatch state."""
import importlib

import pytest


@pytest.mark.parametrize(
    ("legacy", "canonical"),
    [
        ("core.experience", "core.learning.experience"),
        ("core.learned_skills", "core.learning.learned_skills"),
        ("core.plan_cache", "core.storage.plan_cache"),
        ("core.session_store", "core.storage.session_store"),
        ("core.tool_executor", "core.tools.tool_executor"),
    ],
)
def test_legacy_import_is_canonical_module(legacy, canonical, monkeypatch):
    old_module = importlib.import_module(legacy)
    new_module = importlib.import_module(canonical)
    assert old_module is new_module
    marker = object()
    monkeypatch.setattr(old_module, "_compatibility_probe", marker, raising=False)
    assert new_module._compatibility_probe is marker