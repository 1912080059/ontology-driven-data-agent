import asyncio
from copy import deepcopy
import importlib
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError as SchemaError

sys.path.insert(0, str(Path(__file__).parents[3] / "ontology_backend"))
registration = importlib.import_module("注册action")
execution = importlib.import_module("执行action")
discovery = importlib.import_module("根据对象类查询行动类接口")


@pytest.fixture
def registry(monkeypatch):
    obj = {"id": "test", "name": "对象", "data_properties": [
        {"name": "id", "type": "string"}, {"name": "status", "type": "string"}],
        "write_capability": {"add": True, "delete": True, "updatable_fields": ["status"]}}
    data = {"object_types": [obj], "action_types": []}
    save = Mock()
    monkeypatch.setattr(registration, "_load_ontology", lambda: deepcopy(data))
    monkeypatch.setattr(registration, "_save_ontology", save)
    return save


def request(condition):
    return registration.RegisterActionRequest(name="新增对象", action_type="add", object_type_id="test",
        parameters=[{"name": "status", "type": "string", "required": True}],
        submissionCriteria={"logic": "AND", "conditions": [condition]})


def test_comparison_value_roundtrips_and_is_enforced(registry):
    registration.register_action(request({"field": "status", "operator": "==", "value": "draft"}))
    action = registry.call_args.args[0]["action_types"][0]
    rule = action["submissionCriteria"]
    assert rule["conditions"][0]["value"] == "draft"
    execution.execute_submission_criteria(rule, {"status": "draft"}, {}, None)
    with pytest.raises(execution.ValidationError):
        execution.execute_submission_criteria(rule, {"status": "approved"}, {}, None)


@pytest.mark.parametrize("condition", [
    {"field": "status", "operator": "=="},
    {"field": "missing", "operator": "not_empty"},
    {"field": "status", "operator": "==", "value": "$missing"},
    {"field": "status", "operator": "exist", "object_type_id": "missing"},
])
def test_invalid_rules_never_saved(registry, condition):
    with pytest.raises(HTTPException):
        registration.register_action(request(condition))
    registry.assert_not_called()


def test_explicit_null_is_not_lost(registry):
    registration.register_action(request({"field": "status", "operator": "!=", "value": None}))
    assert "value" in registry.call_args.args[0]["action_types"][0]["submissionCriteria"]["conditions"][0]


def test_unknown_condition_operator_rejected():
    with pytest.raises(SchemaError):
        request({"field": "status", "operator": "execute_python", "value": "x"})


@pytest.mark.parametrize("kind,value", [("int", True), ("int", 1.5), ("int", "1"),
    ("boolean", 1), ("decimal", "NaN"), ("decimal", "Infinity"), ("decimal", True)])
def test_typed_parameters_fail_before_database(kind, value):
    with pytest.raises(execution.ValidationError):
        execution.bind_parameters([{"name": "value", "type": kind, "required": True}], {"value": value})


def test_discovery_exposes_criteria_without_mutating_definition(monkeypatch):
    condition = {"object_type_id": "obj"}
    data = {"object_types": [{"id": "obj", "name": "对象"}], "action_types": [{
        "action_id": "act", "name": "修改", "object_type_id": "obj", "action_type": "update",
        "condition": condition, "submissionCriteria": {"logic": "AND", "conditions": []},
        "rules": [{"type": "modifyObject", "target": "对象", "propertyUpdates": [{"property": "status", "value": "$status"}]}]}]}
    monkeypatch.setattr(discovery, "load_data", lambda: data)
    monkeypatch.setattr(discovery, "NAME_TO_ID_MAP", {"对象": "obj"})
    monkeypatch.setattr(discovery, "ID_TO_NAME_MAP", {"obj": "对象"})
    result = asyncio.run(discovery.query_by_object_type(discovery.QueryRequest(entities=["对象"])))
    output = result["data"][0].model_dump()
    assert output["submissionCriteria"] == {"logic": "AND", "conditions": []}
    assert output["effects"][0]["fields"] == ["status"]
    assert condition == {"object_type_id": "obj"}
