# -*- coding: utf-8 -*-
"""一次性回归校验：确认启发式开关的默认值不改变 `semantic_retrieval` 的输出。

`ontology_backend/` 未纳入 git，拿不到改造前的版本，因此这里用一组**逆向替换**
从当前源码重建"未引入开关"的实现，再对两两 / 三三概念组合逐字节比对两者输出。
每条逆向替换都要求恰好命中一次，命中数不符即视为源码已漂移、校验失效。

用法（项目根目录）：
    python scripts/diff_semantic_retrieval.py --pairs
    python scripts/diff_semantic_retrieval.py --pairs --triples 3000
"""
from __future__ import annotations

import argparse
import importlib.util
import itertools
import json
import random
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "ontology_backend"
TARGET = BACKEND / "语义检索链路接口.py"

# (改造后片段, 改造前片段)
REVERSE_PATCHES: list[tuple[str, str]] = [
    (
        """# 本模块会被单文件方式加载（单测的 spec_from_file_location），先保证同目录模块可导入
_BACKEND_DIR = str(pathlib.Path(__file__).resolve().parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)
from heuristics import Heuristics  # noqa: E402

""",
        "",
    ),
    ("import pathlib\nimport sys\n", "import pathlib\n"),
    (
        """    max_hops: int = 8,
    heuristics=None
):
    # heuristics=None 即全开，输出与引入开关前逐字节一致；仅评测对照组会显式关闭
    heur = Heuristics.coerce(heuristics)

    # 构建映射""",
        """    max_hops: int = 8
):
    # 构建映射""",
    ),
    (
        """    required_relations = (
        PRODUCT_ATTRIBUTION_REQUIRED_RELATIONS.get(frozenset(target_set), set())
        if heur.required_relations
        else set()
    )""",
        """    required_relations = PRODUCT_ATTRIBUTION_REQUIRED_RELATIONS.get(
        frozenset(target_set), set()
    )""",
    ),
    (
        'if heur.role_pruning and node_path[-1] == "企业" and edge_names:',
        'if node_path[-1] == "企业" and edge_names:',
    ),
    (
        """                next_role = (
                    ENTERPRISE_RELATION_ROLES.get(rel_name)
                    if heur.role_pruning and next_name == "企业"
                    else None
                )""",
        """                next_role = ENTERPRISE_RELATION_ROLES.get(rel_name) if next_name == "企业" else None""",
    ),
    (
        'if heur.sales_order_tail_patch and "企业" in target_set',
        'if "企业" in target_set',
    ),
    (
        "class SemanticRequest(BaseModel):\n    entities: List[str]\n    heuristics: Optional[dict] = None",
        "class SemanticRequest(BaseModel):\n    entities: List[str]",
    ),
    (
        "res = semantic_retrieval(ONTOLOGY, req.entities, heuristics=req.heuristics)",
        "res = semantic_retrieval(ONTOLOGY, req.entities)",
    ),
]


def build_baseline_source(current: str) -> str:
    source = current
    for after, before in REVERSE_PATCHES:
        hits = source.count(after)
        if hits != 1:
            raise SystemExit(f"逆向替换命中 {hits} 次（应为 1 次），源码已漂移：\n{after[:80]}...")
        source = source.replace(after, before, 1)
    return source


def load_module(name: str, source: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_loader(name, loader=None, origin=str(path))
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(path)
    sys.modules[name] = module
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description="校验启发式开关默认值下的输出一致性")
    parser.add_argument("--pairs", action="store_true", help="遍历全部两两组合")
    parser.add_argument("--triples", type=int, default=0, help="随机抽样的三三组合数量（0 表示不跑）")
    parser.add_argument("--seed", type=int, default=20260901)
    args = parser.parse_args()

    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))

    current_source = TARGET.read_text(encoding="utf-8")
    baseline_source = build_baseline_source(current_source)

    current = load_module("semantic_retrieval_current", current_source, TARGET)
    baseline = load_module("semantic_retrieval_baseline", baseline_source, TARGET)

    ontology = current.ONTOLOGY
    names = sorted(obj["name"] for obj in ontology["object_types"])
    print(f"对象类数量：{len(names)}")

    combos: list[tuple[str, ...]] = []
    if args.pairs:
        combos.extend(itertools.combinations(names, 2))
    if args.triples > 0:
        rng = random.Random(args.seed)
        all_triples = list(itertools.combinations(names, 3))
        combos.extend(rng.sample(all_triples, min(args.triples, len(all_triples))))

    if not combos:
        parser.error("至少指定 --pairs 或 --triples")

    mismatches = []
    for index, combo in enumerate(combos, 1):
        concepts = list(combo)
        got = json.dumps(current.semantic_retrieval(ontology, concepts), ensure_ascii=False, sort_keys=True)
        want = json.dumps(baseline.semantic_retrieval(ontology, concepts), ensure_ascii=False, sort_keys=True)
        if got != want:
            mismatches.append(concepts)
        if index % 500 == 0:
            print(f"  已比对 {index}/{len(combos)}，差异 {len(mismatches)}")

    print(f"比对组合数：{len(combos)}，差异：{len(mismatches)}")
    for concepts in mismatches[:20]:
        print("  差异：" + "、".join(concepts))
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
