import json
from types import SimpleNamespace

import pytest

from core.learning.distillation import Episode, distill, parse_candidate
from core.learning.experience import ExperienceStore


def _client(payload):
    message = SimpleNamespace(content=json.dumps(payload, ensure_ascii=False))
    response = SimpleNamespace(choices=[SimpleNamespace(message=message)])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: response)))


def test_distillation_creates_scoped_candidate_without_sql(tmp_path):
    config = {"enabled": True, "store_file": str(tmp_path / "exp.jsonl"),
              "distill_min_cluster_size": 3}
    store = ExperienceStore(config=config)
    episodes = [Episode(f"c{i}", f"问题{i}", "role_ambiguous", ("企业",), "bad", "good")
                for i in range(3)]
    entry = distill(_client({"lesson": "供应企业与生产企业应沿不同关系端点查询，不能合并。",
                             "all_term_groups": [["供应企业", "供应商"], ["生产企业"]]}),
                    "model", episodes, store)
    assert entry["status"] == "candidate"
    assert entry["case_ids"] == ["c0", "c1", "c2"]
    assert len(entry["applicability"]["all_term_groups"]) == 2


def test_distillation_rejects_executable_or_concrete_memory():
    with pytest.raises(ValueError):
        parse_candidate('{"lesson":"SELECT * FROM company WHERE id=po001"}', ["问题"])
