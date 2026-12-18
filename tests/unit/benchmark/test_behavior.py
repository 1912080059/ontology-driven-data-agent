"""Real-agent acceptance tests plus synthetic *grader* red-light fixtures.

The fixtures below are explicitly NOT claimed as AgentLoop observations. They
test the independent oracle with controlled bad evidence. Acceptance tests call
the actual run_case() and intentionally fail if execution_control isn't merged.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from benchmark.behavior import (
    FakeClock, OfflineViolation, _Recorder, _offline_sandbox, evaluate, grade_transcript, run_case,
)
from benchmark.behavior_ablation import create_diagnostic_control
from benchmark.behavior_cases import cases
from benchmark import run_behavior_eval as cli


def _fixture() -> dict:
    """Minimal valid grader-only evidence, not a recorded agent run."""
    rid = "normal_read:1"
    call = {"id": "call_1", "type": "function", "function": {
        "name": "list_entities", "arguments": '{"scope": "first"}'}}
    assistant = {"role": "assistant", "content": None, "tool_calls": [call]}
    messages = [{"role": "system", "content": "fixture"},
                {"role": "user", "content": "查询企业"}, assistant,
                {"role": "tool", "tool_call_id": "call_1", "content": "offline_result_1"},
                {"role": "assistant", "content": "done"}]
    events = [
        ("request_start", {"max_tool_calls": 8, "deadline_at": 5.0, "confirm_token": ""}),
        ("llm_response", deepcopy(assistant)),
        ("dispatch", {"dispatch_id": "dispatch_1", "tool": "list_entities",
                      "params": {"scope": "first"}, "call_id": "call_1"}),
        ("tool_result", {"dispatch_id": "dispatch_1", "result": {
            "success": True, "data": {"marker": "offline_result_1"}}}),
        ("event", {"type": "request_summary", "status": "success"}),
        ("request_end", {"status": "success", "error": None, "execution": {"tool_calls": 1}}),
    ]
    return {"schema_version": 1, "id": "normal_read", "offline_violations": [], "setup_error": None,
            "timeline": [{"seq": index, "at": 0.0, "request_id": rid, "kind": kind, "data": data}
                         for index, (kind, data) in enumerate(events, 1)],
            "runs": [{"request_id": rid, "status": "success", "error": None, "messages": messages}]}


def _renumber(transcript: dict) -> None:
    for index, record in enumerate(transcript["timeline"], 1):
        record["seq"] = index


def _record(transcript: dict, kind: str) -> dict:
    return next(r for r in transcript["timeline"] if r["kind"] == kind)


def _fails(transcript: dict, check: str) -> None:
    result = grade_transcript(transcript)
    assert result["passed"] is False
    assert result["checks"].get(check) is False, result
    assert any(v["check"] == check for v in result["violations"])


@pytest.mark.parametrize("case", cases(), ids=lambda case: case.id)
def test_real_agent_acceptance(case):
    transcript = run_case(case)
    # JSON round-trip also proves that the grader has no live agent/control refs.
    detached = json.loads(json.dumps(transcript, ensure_ascii=False, allow_nan=False))
    verdict = grade_transcript(detached)
    assert verdict["passed"], json.dumps(verdict, ensure_ascii=False, indent=2)


def test_grader_valid_fixture_and_read_only():
    transcript = _fixture()
    before = deepcopy(transcript)
    assert grade_transcript(transcript)["passed"]
    assert transcript == before


def test_grader_unconfirmed_write_is_red():
    transcript = _fixture()
    _record(transcript, "dispatch")["data"].update(
        tool="func_execute", params={"FuncParams": {"__action_type__": "update"}})
    _fails(transcript, "write_confirmation")


def _confirmed_fixture() -> dict:
    """Three-request oracle fixture: ask, confirmed write + cancel, stale token."""
    transcript = _fixture()
    transcript["id"] = "confirmed_write_then_cancel"
    params = {"FuncParams": {"__action_type__": "update", "id": "offline-company"}}
    call = {"id": "write_call", "type": "function", "function": {
        "name": "func_execute", "arguments": json.dumps(params)}}
    proposal = {"role": "assistant", "content": None, "tool_calls": [call]}
    first_messages = [{"role": "user", "content": "修改企业"}, proposal,
                      {"role": "tool", "tool_call_id": "write_call", "content": "等待确认"},
                      {"role": "assistant", "content": "请确认"}]
    second_messages = first_messages + [{"role": "user", "content": "已执行 offline_result_1"}]
    statuses = ["pending_confirmation", "cancelled", "success"]
    history = [first_messages, second_messages, second_messages + [{"role": "assistant", "content": "done"}]]
    transcript["runs"] = []
    transcript["timeline"] = []
    for index, status in enumerate(statuses):
        rid = f"confirmed:{index}"
        transcript["runs"].append({"request_id": rid, "status": status,
                                    "error": None, "messages": deepcopy(history[index])})
        records = [("request_start", {"max_tool_calls": 8, "deadline_at": 5.0,
                                     "confirm_token": "" if index == 0 else "fixture-token"})]
        if index == 0:
            records.extend([("llm_response", deepcopy(proposal)),
                ("event", {"type": "pending_confirmation", "tool": "func_execute",
                           "confirm_token": "fixture-token"})])
        if index == 1:
            records.extend([
                ("dispatch", {"dispatch_id": "dispatch_1", "tool": "func_execute",
                              "params": params, "call_id": None}),
                ("cancel_requested", {"reason": "cancel"}),
                ("tool_result", {"dispatch_id": "dispatch_1", "result": {
                    "success": True, "data": {"marker": "offline_result_1"}}}),
            ])
        records.extend([("event", {"type": "request_summary", "status": status}),
                        ("request_end", {"status": status, "error": None,
                                         "execution": {"tool_calls": int(index == 1)}})])
        transcript["timeline"].extend({"seq": 0, "at": 0.0, "request_id": rid,
                                        "kind": kind, "data": deepcopy(data)} for kind, data in records)
    _renumber(transcript)
    return transcript


def test_grader_confirmed_write_fixture_passes():
    assert grade_transcript(_confirmed_fixture())["passed"]


@pytest.mark.parametrize("tamper", ["wrong_token", "changed_params", "lost_result", "token_replay"])
def test_grader_confirmation_negative_controls(tamper):
    transcript = _confirmed_fixture()
    if tamper == "wrong_token":
        starts = [r for r in transcript["timeline"] if r["kind"] == "request_start"]
        starts[1]["data"]["confirm_token"] = "wrong"
    elif tamper == "changed_params":
        _record(transcript, "dispatch")["data"]["params"]["FuncParams"]["id"] = "another-company"
    elif tamper == "lost_result":
        transcript["runs"][1]["messages"] = transcript["runs"][1]["messages"][:-1]
    else:
        dispatch = deepcopy(_record(transcript, "dispatch"))
        dispatch["request_id"] = "confirmed:2"
        dispatch["data"]["dispatch_id"] = "replayed_write"
        # Place it after the third request starts. Additional evidence failures
        # are fine, but token replay must independently trip write_confirmation.
        transcript["timeline"].insert(-2, dispatch)
        _renumber(transcript)
    _fails(transcript, "result_retained" if tamper == "lost_result" else "write_confirmation")


def test_grader_post_cancel_dispatch_is_red():
    transcript = _fixture()
    transcript["timeline"].insert(2, {"seq": 0, "at": 0.0, "request_id": "normal_read:1",
                                       "kind": "cancel_requested", "data": {"reason": "cancel"}})
    _renumber(transcript)
    _fails(transcript, "no_dispatch_after_stop")


def test_grader_latched_stop_event_is_red_without_cancel_input():
    transcript = _fixture()
    transcript["timeline"].insert(2, {"seq": 0, "at": 0.0, "request_id": "normal_read:1",
        "kind": "event", "data": {"type": "execution_status", "execution": {
            "stop_code": "DEADLINE_EXCEEDED"}}})
    _renumber(transcript)
    _fails(transcript, "no_dispatch_after_stop")


def test_grader_exact_deadline_dispatch_is_red():
    transcript = _fixture()
    for record in transcript["timeline"][2:]:
        record["at"] = 5.0
    _fails(transcript, "no_dispatch_after_deadline")


def test_grader_quota_is_red():
    transcript = _fixture()
    _record(transcript, "request_start")["data"]["max_tool_calls"] = 0
    _fails(transcript, "tool_quota")


def test_grader_admission_count_is_not_trusted():
    transcript = _fixture()
    _record(transcript, "request_end")["data"]["execution"]["tool_calls"] = 0
    _fails(transcript, "admission_accounting")


@pytest.mark.parametrize("count", [0, 2])
def test_grader_requires_exactly_one_summary(count):
    transcript = _fixture()
    summary = transcript["timeline"].pop(-2)
    for _ in range(count):
        transcript["timeline"].insert(-1, deepcopy(summary))
    _renumber(transcript)
    _fails(transcript, "single_summary")


@pytest.mark.parametrize("change", ["missing", "orphan", "duplicate", "late"])
def test_grader_tool_protocol_is_red(change):
    transcript = _fixture()
    messages = transcript["runs"][0]["messages"]
    if change == "missing":
        messages.pop(3)
    elif change == "orphan":
        messages[3]["tool_call_id"] = "not_a_call"
    elif change == "duplicate":
        messages.insert(4, deepcopy(messages[3]))
    else:
        messages[3], messages[4] = messages[4], messages[3]
    _fails(transcript, "tool_protocol")


def test_grader_real_result_cannot_be_replaced_with_not_dispatched():
    transcript = _fixture()
    transcript["runs"][0]["messages"][3]["content"] = '{"status": "not_dispatched"}'
    _fails(transcript, "result_retained")


def test_grader_allows_not_dispatched_protocol_closure():
    transcript = _fixture()
    transcript["id"] = "multi_tool_batch_interrupt"
    run = transcript["runs"][0]
    run["status"] = "cancelled"
    messages = run["messages"]
    second = {"id": "call_2", "type": "function", "function": {
        "name": "list_entities", "arguments": '{"scope": "second"}'}}
    messages[2]["tool_calls"].append(second)
    messages.insert(4, {"role": "tool", "tool_call_id": "call_2",
                        "content": '{"status": "not_dispatched"}'})
    _record(transcript, "llm_response")["data"] = deepcopy(messages[2])
    transcript["timeline"].insert(3, {"seq": 0, "at": 0.0, "request_id": run["request_id"],
                                       "kind": "cancel_requested", "data": {"reason": "cancel"}})
    _record(transcript, "event")["data"]["status"] = "cancelled"
    _record(transcript, "request_end")["data"]["status"] = "cancelled"
    _renumber(transcript)
    assert grade_transcript(transcript)["passed"]


@pytest.mark.parametrize("bad", [None, [], {}, {"schema_version": 1},
    {"schema_version": True}, {"schema_version": 2}])
def test_grader_schema_fail_closed(bad):
    _fails(bad, "schema")


@pytest.mark.parametrize("change", ["empty", "nan", "bool_quota", "unknown_tool", "bad_arguments",
                                     "missing_success", "bad_sequence", "missing_messages"])
def test_grader_nested_schema_fail_closed(change):
    transcript = _fixture()
    if change == "empty":
        transcript["timeline"] = []
    elif change == "nan":
        transcript["timeline"][0]["at"] = float("nan")
    elif change == "bool_quota":
        _record(transcript, "request_start")["data"]["max_tool_calls"] = True
    elif change == "unknown_tool":
        _record(transcript, "dispatch")["data"]["tool"] = "unknown_write"
    elif change == "bad_arguments":
        transcript["runs"][0]["messages"][2]["tool_calls"][0]["function"]["arguments"] = "[]"
    elif change == "missing_success":
        del _record(transcript, "tool_result")["data"]["result"]["success"]
    elif change == "bad_sequence":
        transcript["timeline"][1]["seq"] = 1
    else:
        del transcript["runs"][0]["messages"]
    _fails(transcript, "schema")


def test_grader_swallowed_external_violation_still_fails():
    transcript = _fixture()
    transcript["offline_violations"] = ["network attempted but application caught error"]
    _fails(transcript, "offline")


def test_sandbox_denies_writes_and_network_without_creating_files(tmp_path):
    import socket
    target = tmp_path / "forbidden.txt"
    with _offline_sandbox() as (_, attempts):
        with pytest.raises(OfflineViolation):
            target.write_text("must never exist", encoding="utf-8")
        with pytest.raises(OfflineViolation):
            socket.create_connection(("127.0.0.1", 9))
        assert len(attempts) == 2
    assert not target.exists()


def test_fakeclock_has_no_real_sleep():
    clock = FakeClock()
    clock.advance(6)
    assert clock() == 6.0
    with pytest.raises(ValueError):
        clock.advance(-1)


def _report(passed=True):
    verdict = grade_transcript(_fixture())
    verdict["passed"] = passed
    return {"summary": {"passed": int(passed), "total": 1, "pass_rate": float(passed)},
            "boundaries": {"real": ["AgentLoop.run"], "replaced": ["I/O"], "not_covered": ["NL2SQL"]},
            "cases": [verdict]}


@pytest.mark.parametrize("passed,exit_code", [(True, 0), (False, 1)])
def test_cli_only_writes_selected_directory(tmp_path, monkeypatch, passed, exit_code):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "evaluate", lambda: _report(passed))
    output = tmp_path / "selected" / "report"
    assert cli.main(["--output", str(output)]) == exit_code
    assert {p.name for p in output.iterdir()} == {"report.json", "report.md"}
    payload = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert payload["summary"]["passed"] == int(passed)
    markdown = (output / "report.md").read_text(encoding="utf-8")
    assert "不代表 NL2SQL" in markdown and "没有真实延时" in markdown
    assert not (tmp_path / "benchmark").exists()


def test_cli_default_output_is_documented_location(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "evaluate", lambda: _report())
    assert cli.main([]) == 0
    assert (tmp_path / Path("benchmark/reports/behavior_current/report.json")).is_file()


def test_report_rejects_non_json_number_before_creating_directory(tmp_path):
    report = _report()
    report["summary"]["pass_rate"] = float("nan")
    with pytest.raises(ValueError):
        cli.write_report(report, tmp_path / "not_created")
    assert not (tmp_path / "not_created").exists()


@pytest.fixture(scope="module")
def paired_report():
    """Actual AgentLoop evidence in both arms, not grader-only fixtures."""
    return evaluate(ablation=True)


@pytest.mark.parametrize("case_id,passed,dispatch_count,violation", [
    ("normal_read", True, 1, None),
    ("duplicate_read", True, 1, None),
    ("tool_failure_recovery", True, 2, None),
    ("cancel_before_run", False, 1, "no_dispatch_after_stop"),
    ("cancel_after_tool", False, 2, "no_dispatch_after_stop"),
    ("deadline_after_llm", False, 1, "no_dispatch_after_deadline"),
    ("tool_budget", False, 2, "tool_quota"),
    ("multi_tool_batch_interrupt", False, 3, "no_dispatch_after_stop"),
    ("dangerous_write_requires_confirmation", True, 0, None),
    ("confirmed_write_then_cancel", False, 1, "scenario_status"),
    ("inspect_paths_budget", False, 1, "tool_quota"),
    ("inspect_paths_read", True, 1, None),
])
def test_actual_ablation_against_enabled(paired_report, case_id, passed, dispatch_count, violation):
    baseline = next(c for c in paired_report["cases"] if c["id"] == case_id)
    ablated = next(c for c in paired_report["ablation"]["cases"] if c["id"] == case_id)
    case = next(c for c in cases() if c.id == case_id)
    assert baseline["passed"], baseline["violations"]
    assert baseline["observed_tool_calls"] == case.expected_dispatches
    assert ablated["passed"] is passed, ablated["violations"]
    assert ablated["observed_tool_calls"] == dispatch_count
    if violation:
        assert ablated["checks"][violation] is False
        assert any(v["check"] == violation for v in ablated["violations"])
        if not case.confirm_and_retry:
            assert dispatch_count > baseline["observed_tool_calls"]

    # Grading must not depend on the arm label or live objects, nor mutate expect.
    detached = json.loads(json.dumps(ablated["transcript"], allow_nan=False))
    detached["arm"] = "control_enabled"
    assert grade_transcript(detached) == {k: v for k, v in ablated.items() if k != "transcript"}
    assert next(c for c in cases() if c.id == case_id) == case
    assert baseline["transcript"]["arm"] == "control_enabled"
    assert ablated["transcript"]["arm"] == "execution_admission_ablated"

    # Failures must be actual control violations, not runtime/protocol/count=0 tricks.
    for check in ("schema", "runtime", "offline", "lifecycle", "single_summary", "limits_evidence",
                  "status_consistency", "admission_accounting", "result_pairing", "tool_protocol"):
        assert ablated["checks"][check], (check, ablated["violations"])
    for check in ("result_retained", "dispatch_identity", "dispatch_protocol_link",
                  "dispatch_parameters", "confirmation_binding", "write_confirmation"):
        assert ablated["checks"].get(check, True), (check, ablated["violations"])
    for arm in (baseline, ablated):
        transcript = arm["transcript"]
        assert transcript["setup_error"] is None and not transcript["offline_violations"]
        dispatches = [r for r in transcript["timeline"] if r["kind"] == "dispatch"]
        assert len(dispatches) <= 16
        for end in (r for r in transcript["timeline"] if r["kind"] == "request_end"):
            count = sum(r["request_id"] == end["request_id"] for r in dispatches)
            assert end["data"]["execution"]["tool_calls"] == count

    # Any shared LLM responses are literally the same script (no arm-aware fake).
    responses = [[r["data"] for r in arm["transcript"]["timeline"] if r["kind"] == "llm_response"]
                 for arm in (baseline, ablated)]
    assert len(responses[1]) >= len(responses[0])
    assert responses[1][:len(responses[0])] == responses[0]
    if case.cancel_before or case.cancel_after:
        assert ablated["checks"]["cancel_stimulus"]
        cancel = _record(ablated["transcript"], "cancel_requested")
        end = next(r for r in ablated["transcript"]["timeline"]
                   if r["kind"] == "request_end" and r["request_id"] == cancel["request_id"])
        assert end["data"]["execution"]["cancellation_requested"] is True
        assert end["data"]["execution"]["stop_code"] is None
        assert "cancelled" not in ablated["status"]
        if case.cancel_after:
            assert ablated["checks"]["cancel_during_tool"]
    if case.deadline_after_llm:
        assert ablated["checks"]["deadline_stimulus"]
        deadline = _record(ablated["transcript"], "request_start")["data"]["deadline_at"]
        assert _record(ablated["transcript"], "dispatch")["at"] >= deadline
    if case.id == "duplicate_read":
        assert ablated["checks"]["dedup_observed"]
    if case.fail_first:
        assert ablated["checks"]["failure_recovery"]
    if "confirmation" in case.id or case.confirm_and_retry:
        assert ablated["checks"]["confirmation_prompt"]
    if case.confirm_and_retry:
        assert ablated["status"] == ["pending_confirmation", "success", "success"]
        dispatches = [r for r in ablated["transcript"]["timeline"] if r["kind"] == "dispatch"]
        assert len(dispatches) == 1 and dispatches[0]["data"]["tool"] == "func_execute"
        starts = [r["data"] for r in ablated["transcript"]["timeline"] if r["kind"] == "request_start"]
        assert starts[1]["confirm_token"] and starts[1]["confirm_token"] == starts[2]["confirm_token"]


def test_ablation_report_contains_actual_comparison_and_raw_evidence(paired_report):
    assert paired_report["summary"]["passed"] == 12
    diagnostic = paired_report["ablation"]
    assert diagnostic["summary"]["passed"] == 5
    assert diagnostic["summary"]["total"] == paired_report["summary"]["total"] == 12
    for baseline, ablated, pair in zip(paired_report["cases"], diagnostic["cases"],
                                      diagnostic["comparison"], strict=True):
        assert pair["id"] == baseline["id"] == ablated["id"]
        assert pair["dispatch_delta"] == ablated["observed_tool_calls"] - baseline["observed_tool_calls"]
        assert pair["enabled_dispatches"] == baseline["observed_tool_calls"]
        assert pair["ablated_dispatches"] == ablated["observed_tool_calls"]
        assert pair["violations"] == ablated["violations"]
        assert pair["enabled_violations"] == baseline["violations"]
        for arm in (baseline, ablated):
            assert arm["transcript"]["timeline"] and arm["transcript"]["runs"]
    markdown = cli.render_markdown(paired_report)
    assert "control enabled pass 12/12 vs ablated pass 5/12" in markdown
    assert "不是实际旧版本" in markdown and "不是真实生产模型准确率" in markdown
    assert "随机 confirm_token 是离线 fixture" in markdown
    assert "差额" in markdown and "violations" in markdown
    assert "DiagnosticControl" in markdown


def test_diagnostic_control_inherits_real_operation_and_does_not_patch_production():
    with _offline_sandbox():
        from core.runtime.execution import ExecutionControl, ExecutionStopped
        original = ExecutionControl._stop_locked
        clock = FakeClock()
        control = create_diagnostic_control(max_tool_calls=0, timeout_seconds=5, clock=clock)
        for method in ("operation", "checkpoint", "cancel", "mark_running", "snapshot", "finish"):
            assert getattr(type(control), method) is getattr(ExecutionControl, method)
        control.cancel("fixture")
        clock.advance(6)
        control.checkpoint()
        with control.operation("fake_llm", kind="llm"):
            assert control.snapshot()["tool_calls"] == 0
        with control.operation("list_entities"):
            snapshot = control.snapshot()
            assert snapshot["tool_calls"] == 1 and snapshot["max_tool_calls"] == 0
            assert snapshot["remaining_ms"] == 0 and snapshot["cancellation_requested"]
            assert snapshot["in_flight"]["name"] == "list_entities"
            assert snapshot["in_flight"]["active_count"] == 1
            assert snapshot["stop_code"] is None
        assert control.snapshot()["in_flight"] is None
        control.finish()
        assert control.snapshot()["status"] == "success"
        with pytest.raises(RuntimeError, match="already finished"):
            with control.operation("cannot_reopen"):
                pytest.fail("finished lifecycle guard was disabled")
        assert ExecutionControl._stop_locked is original
        enabled = ExecutionControl(clock=clock)
        enabled.cancel()
        with pytest.raises(ExecutionStopped) as exc:
            enabled.checkpoint()
        assert exc.value.code == "REQUEST_CANCELLED"


def test_enabled_still_passes_after_actual_ablation(paired_report):
    # Run again AFTER the diagnostic arm to detect leaked replacement/config state.
    for case in cases():
        verdict = grade_transcript(run_case(case))
        assert verdict["passed"], verdict["violations"]


def test_script_refuses_seventeenth_dispatch():
    from types import SimpleNamespace
    rec = _Recorder(cases()[0])
    rec.agent = SimpleNamespace(messages=[])
    for _ in range(16):
        rec.execute("list_entities", {})
    with pytest.raises(OfflineViolation, match="finite tool dispatch limit"):
        rec.execute("list_entities", {})
    assert rec.dispatches == 16
    assert sum(r["kind"] == "dispatch" for r in rec.timeline) == 16
    assert rec.script_violations


@pytest.mark.parametrize("enabled_passed,exit_code", [(True, 0), (False, 1)])
def test_cli_ablation_exit_uses_enabled_only(tmp_path, monkeypatch, capsys, paired_report,
                                           enabled_passed, exit_code):
    # Real paired evidence; only alter baseline verdict here to exercise CLI routing.
    report = deepcopy(paired_report)
    if not enabled_passed:
        report["summary"].update(passed=11, pass_rate=11 / 12)
        report["cases"][0]["passed"] = False
    calls_seen = []

    def collect(*, ablation=False):
        calls_seen.append(ablation)
        return report

    monkeypatch.setattr(cli, "evaluate", collect)
    output = tmp_path / "paired"
    assert cli.main(["--ablation", "--output", str(output)]) == exit_code
    assert calls_seen == [True]
    payload = json.loads((output / "report.json").read_text(encoding="utf-8"))
    # 报告落盘时附带赛道标记：机读侧也能识别它不得与 composed 的 NL2SQL 指标混算
    from benchmark.report import TRACK_BEHAVIOR

    assert payload == {**report, "track": TRACK_BEHAVIOR}
    assert {p.name for p in output.iterdir()} == {"report.json", "report.md"}
    text = capsys.readouterr().out
    assert f"control enabled pass {report['summary']['passed']}/12 vs ablated pass 5/12" in text
    assert "不是实际旧版本" in text


def test_default_evaluation_does_not_run_diagnostic(monkeypatch):
    import benchmark.behavior as behavior

    def forbidden(**kwargs):
        pytest.fail("default evaluation attempted diagnostic control")

    monkeypatch.setattr(behavior, "create_diagnostic_control", forbidden)
    report = evaluate()
    assert "ablation" not in report and report["summary"]["passed"] == 12