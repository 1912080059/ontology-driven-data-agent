import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from core.learning.experience import ExperienceStore, build_experience_injection
from core.learning.experience import infer_task_kind
from core.learning.evaluation_gate import candidate_evidence
from core.agent.grounding import GroundingMixin
from core.storage.session_store import strip_legacy_experience


def setup_store(tmp_path):
    config = {
        "enabled": True,
        "store_file": str(tmp_path / "experience.jsonl"),
        "rules_file": str(tmp_path / "rules.md"),
        "learned_skills_dir": str(tmp_path / "skills"),
        "learned_skills_enabled": False,
        "max_inject_chars": 800,
        "episodic_top_k": 2,
        "candidate_trial_enabled": True,
        "retire_min_trials": 4,
        "retire_win_rate": 0.5,
    }
    return ExperienceStore(config=config), config


def test_related_read_candidate_is_injected_and_feedback_can_retire_it(tmp_path):
    store, config = setup_store(tmp_path)
    entry = store.record("查询供应商的采购订单", "tool_error", reflection="先按供应商筛选采购订单")
    section, ids = build_experience_injection("查询供应商采购订单列表", store=store, config=config)
    assert ids == [entry["id"]]
    assert "候选试用经验" in section

    for _ in range(4):
        store.report_usage(ids, success=False)
    assert store.load()[0]["status"] == "retired"
    assert store.load()[0]["hits"] == 4
    assert build_experience_injection("查询供应商采购订单列表", store=store, config=config) == ("", [])


def test_candidate_does_not_enter_write_request_and_needs_validation_to_promote(tmp_path):
    store, config = setup_store(tmp_path)
    entry = store.record("修改企业行业", "tool_error", reflection="先确认企业和行业")
    assert build_experience_injection("修改企业行业", store=store, config=config) == ("", [])
    with pytest.raises(ValueError):
        store.mark_verified([entry["id"]])
    evidence = {"reviewed": True, "passed": True, "case_ids": ["tests/unit/test_case.py::test_update"],
                "paired_eval": {"cases": 10, "wins": 2, "losses": 0}}
    assert store.mark_verified([entry["id"]], validation=evidence) == 1
    section, ids = build_experience_injection("修改企业行业", store=store, config=config)
    assert ids == [entry["id"]]
    assert "已验证经验" in section
    for _ in range(4):
        store.report_usage(ids, success=False)
    assert store.load()[0]["status"] == "verified"


def test_unrelated_candidate_is_not_injected_and_disabled_store_stays_quiet(tmp_path):
    store, config = setup_store(tmp_path)
    store.record("查询采购订单供应商", "tool_error", reflection="先找采购订单")
    assert build_experience_injection("查询设备维护成本", store=store, config=config) == ("", [])
    config["enabled"] = False
    assert build_experience_injection("查询采购订单供应商", store=store, config=config) == ("", [])


def test_only_fully_included_lesson_returns_feedback_id(tmp_path):
    store, config = setup_store(tmp_path)
    entry = store.record("查询采购订单供应商", "tool_error", reflection="先找采购订单")
    config["max_inject_chars"] = 10
    assert build_experience_injection("查询采购订单供应商", store=store, config=config) == ("", [])
    assert json.loads(store.path.read_text(encoding="utf-8"))["status"] == "candidate"


def test_parallel_sessions_do_not_lose_usage_updates(tmp_path):
    store, config = setup_store(tmp_path)
    config["retire_min_trials"] = 100
    entry = store.record("查询供应商采购订单", "tool_error", reflection="先找采购订单")

    def record_success(_):
        ExperienceStore(path=store.path, config=config).report_usage([entry["id"]], success=True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(record_success, range(24)))
    result = store.load()[0]
    assert result["hits"] == 24
    assert result["wins"] == 24


def test_experience_is_sent_as_ephemeral_context_without_changing_history():
    class Agent(GroundingMixin):
        pass

    agent = Agent()
    agent.messages = [
        {"role": "system", "content": "base"},
        {"role": "user", "content": "查询供应商采购订单"},
    ]
    agent._active_experience_section = "- [候选试用经验] 先筛选供应商"
    agent._grounding_request_id = ""

    outgoing = agent._messages_with_evidence()
    assert agent.messages[-1]["content"] == "查询供应商采购订单"
    assert outgoing[1]["name"] == "experience_context"
    assert "先筛选供应商" in outgoing[1]["content"]
    assert outgoing[-1] == agent.messages[-1]


def test_restored_legacy_history_drops_embedded_experience():
    original = [{"role": "user", "content": "查询企业\n\n[历史经验参考]旧候选经验"}]
    cleaned = strip_legacy_experience(original)
    assert cleaned == [{"role": "user", "content": "查询企业"}]
    assert original[0]["content"].endswith("旧候选经验")


def test_unlabeled_online_usage_does_not_change_accuracy_or_retire(tmp_path):
    store, config = setup_store(tmp_path)
    entry = store.record("查询供应商采购订单", "tool_error", reflection="先找采购订单")
    for _ in range(10):
        store.report_usage([entry["id"]])
    saved = store.load()[0]
    assert saved["hits"] == 10
    assert saved.get("wins", 0) == saved.get("losses", 0) == 0
    assert saved["status"] == "candidate"


def test_aggregation_lesson_does_not_enter_non_aggregate_question(tmp_path):
    store, config = setup_store(tmp_path)
    entry = store.record("所有设备的平均 OEE 是多少", "tool_error", entities=["设备"],
                         reflection="平均值应使用聚合", task_kind="aggregation")
    assert infer_task_kind("设备点检关联了哪张维护工单，点检结果是什么？") == "general_read"
    assert build_experience_injection("设备点检关联了哪张维护工单，点检结果是什么？",
                                      store=store, config=config)[1] == []
    assert build_experience_injection("设备的平均 OEE 是多少？", store=store, config=config)[1] == [entry["id"]]


def test_candidate_requires_declared_entity_even_with_text_overlap(tmp_path):
    store, config = setup_store(tmp_path)
    entry = store.record("查询设备维护成本", "tool_error", entities=["设备"],
                         reflection="确认设备和维护记录的关联")
    assert build_experience_injection("查询维护成本", store=store, config=config)[1] == []
    assert build_experience_injection("查询设备维护成本", store=store, config=config)[1] == [entry["id"]]


def test_structured_applicability_prevents_broad_role_leakage(tmp_path):
    store, config = setup_store(tmp_path)
    entry = store.record(
        "企业角色策略", "distilled_candidate", entities=["企业"],
        reflection="生产企业和客户企业必须沿各自关系端点分别查询，不能合并角色。",
        source="trajectory_distillation",
        applicability={"all_term_groups": [["生产企业", "制造企业"], ["客户企业", "客户"]]},
    )
    assert build_experience_injection("产品的生产企业和客户分别是谁", store=store, config=config)[1] == [entry["id"]]
    assert build_experience_injection("产品的生产企业是谁", store=store, config=config)[1] == []


def test_paired_gate_requires_single_lesson_and_disjoint_cases(tmp_path):
    path = tmp_path / "paired.json"
    path.write_text(json.dumps([
        {"case_id": "dev_001", "baseline": {"pass": False},
         "experience": {"pass": True, "experience_ids": ["exp-a"]}},
        {"case_id": "holdout_001", "baseline": {"pass": False},
         "experience": {"pass": True, "experience_ids": ["exp-a", "exp-b"]}},
        {"case_id": "holdout_002", "baseline": {"pass": False},
         "experience": {"pass": True, "experience_ids": ["exp-a"]}},
    ]), encoding="utf-8")
    evidence = candidate_evidence("exp-a", ["dev_001"], [path])
    assert evidence["cases"] == 1 and evidence["wins"] == 1
    assert evidence["utility"] == 1 and evidence["disjoint_holdout"] is True


def test_automated_promotion_requires_disjoint_positive_holdout(tmp_path):
    store, config = setup_store(tmp_path)
    config.update({"promotion_min_cases": 2, "promotion_min_wins": 1,
                   "promotion_max_losses": 0, "promotion_min_utility": 1})
    entry = store.record("角色策略", "distilled_candidate", reflection="按关系端点区分企业角色",
                         source="trajectory_distillation", case_ids=["train_1"])
    validation = {"automated": True, "passed": True, "case_ids": ["tests/x.py::test_x"],
                  "paired_eval": {"cases": 2, "wins": 1, "losses": 0,
                                  "utility": 1, "disjoint_holdout": True}}
    assert store.mark_verified([entry["id"]], validation) == 1


def test_evaluated_candidate_retires_after_enough_no_gain_cases(tmp_path):
    store, config = setup_store(tmp_path)
    config.update({"promotion_min_cases": 2, "promotion_max_losses": 0,
                   "promotion_min_utility": 1})
    entry = store.record("角色策略", "distilled_candidate", reflection="分别核对企业角色",
                         source="trajectory_distillation")
    status = store.apply_evaluation(entry["id"], {
        "cases": 2, "wins": 0, "losses": 0, "ties": 2,
        "utility": 0, "disjoint_holdout": True,
    })
    assert status == "retired"
    assert store.load()[0]["validation"]["paired_eval"]["cases"] == 2
