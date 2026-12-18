from __future__ import annotations

import importlib
import pathlib
import sys

import pytest


BACKEND_DIR = pathlib.Path(__file__).parents[3] / "ontology_backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

actions = importlib.import_module("执行action")


def object_def(capability: dict) -> dict:
    return {
        "id": "object-1",
        "name": "测试对象",
        "write_capability": capability,
        "data_properties": [
            {"name": "id", "type": "string"},
            {"name": "name", "type": "string"},
            {"name": "secret", "type": "string"},
            {"name": "updated_at", "type": "datetime"},
        ],
    }


def test_handwritten_action_cannot_bypass_add_capability() -> None:
    action = {"action_type": "add", "rules": [{"type": "createObject"}]}
    with pytest.raises(actions.WriteCapabilityDenied):
        actions.enforce_action_write_capability(
            action, object_def({"add": False, "delete": False, "updatable_fields": []}),
        )


def test_handwritten_action_update_fields_use_backend_allowlist() -> None:
    action = {
        "action_type": "modify",
        "rules": [{
            "type": "modifyObject",
            "propertyUpdates": [
                {"property": "name", "value": "$name"},
                {"property": "secret", "value": "$secret"},
                {"property": "updated_at", "value": "$now"},
            ],
        }],
    }
    with pytest.raises(actions.WriteCapabilityDenied) as exc:
        actions.enforce_action_write_capability(
            action, object_def({"add": True, "delete": True, "updatable_fields": ["name"]}),
        )
    assert exc.value.denied_fields == ["secret"]
