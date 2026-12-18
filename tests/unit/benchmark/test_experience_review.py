import json

import pytest

from benchmark.review_rejections import apply_review, export_review


def test_rejection_review_requires_explicit_labels_and_keeps_raw_report(tmp_path):
    report = tmp_path / "raw.json"
    report.write_text(json.dumps([
        {"case_id": "reject_001", "kind": "reject", "baseline": {"pass": None, "answer": "无法回答"},
         "experience": {"pass": None, "answer": "编造答案"}, "delta_pass": None},
    ], ensure_ascii=False), encoding="utf-8")
    worksheet, reviewed = tmp_path / "review.json", tmp_path / "reviewed.json"
    assert export_review(report, worksheet) == 1
    labels = json.loads(worksheet.read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        apply_review(report, worksheet, reviewed)
    labels[0].update(baseline_pass=True, experience_pass=False, review_note="Only baseline refused")
    worksheet.write_text(json.dumps(labels, ensure_ascii=False), encoding="utf-8")
    assert apply_review(report, worksheet, reviewed) == 1
    assert json.loads(reviewed.read_text(encoding="utf-8"))[0]["delta_pass"] == -1
    assert json.loads(report.read_text(encoding="utf-8"))[0]["delta_pass"] is None
