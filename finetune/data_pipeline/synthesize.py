# -*- coding: utf-8 -*-
"""步骤2：调用大模型反向合成训练问法。

输入:  finetune/data/pairs.jsonl        (enumerate_pairs.py 产物)
输出:  finetune/data/raw_samples.jsonl  (每行 {question, entities, pair_id, style})

设计:
- 反向生成: 标签(实体组合)是给定的, 让大模型围绕标签+路径语义生成 K 个问法 → 标签天然对齐
- 多样性: 每个组合覆盖正式/口语/同义词/隐式提及/带条件 5 种风格
- 断点续跑: 已完成的 pair_id 跳过, 中断后重跑即可
- 复用项目 LLM 配置: config/llm_config.py (.env 中的 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL)

用法:
    python finetune/data_pipeline/synthesize.py                 # 全量
    python finetune/data_pipeline/synthesize.py --limit 5       # 试跑 5 个组合
    python finetune/data_pipeline/synthesize.py --kind negative # 只生成拒识/易混样本
"""
import argparse
import json
import pathlib
import random
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from config.llm_config import create_llm_client, get_llm_config  # noqa: E402

PAIRS_PATH = ROOT / "finetune" / "data" / "pairs.jsonl"
OUT_PATH = ROOT / "finetune" / "data" / "raw_samples.jsonl"

QUESTIONS_PER_PAIR = 9      # 单组合生成问法数
QUESTIONS_PER_SINGLE = 6    # 单实体组合生成问法数

STYLE_GUIDE = """风格要求（各风格至少 1 条，混合分布）:
1. formal: 正式书面语，如"查询所有销售订单对应的客户企业名称"
2. colloquial: 口语化，如"帮我看看这些订单都是哪些公司下的"
3. synonym: 使用同义词/行业别称指代实体，如 企业→公司/厂商/供应商、产品→商品/货品、销售订单→订单/单子
4. implicit: 不直接说出实体名，通过语境暗示，如"张伟买了什么" 暗示 客户+产品
5. conditional: 带筛选条件/属性约束，如"金额超过10万的采购订单是给哪些企业的"
"""

SYNTH_PROMPT = """你是数据合成专家。给定供应链本体中的实体组合和它们之间的关系路径，生成 {k} 个中文自然语言问题。
这些问题必须满足：用户问出该问题时，一个实体识别系统应当输出目标实体集合 {entities}。

## 目标实体集合（即标准答案标签）
{entities}

## 实体间关系路径（帮助你理解业务语义）
{path_desc}

## 实体的可用属性（问题中可引用这些字段做条件）
{props_desc}

{style_guide}

## 硬性约束
- 问题必须自然、像真实业务人员的提问，禁止直接罗列实体名清单
- implicit 风格的问题不得出现任何目标实体的规范名称
- 每个问题必须语义上确实需要且仅需要目标实体集合（不多不少）；避免引入路径之外的第三个实体
- 输出严格 JSON 数组，每个元素形如 {{"question": "...", "style": "formal|colloquial|synonym|implicit|conditional"}}
- 不要输出任何解释文字，只输出 JSON 数组
"""

NEGATIVE_PROMPT = """你是数据合成专家。为供应链领域的实体识别系统生成 {k} 个「拒识」测试问题。
系统的本体只包含以下 30 个对象类：
{all_entities}

要求生成的问题：表面上像供应链业务提问，但核心询问对象**不在**上述本体中（如物流公司、仓库、司机、运输路线、报关单、汇率等）。
实体识别系统遇到这些问题时，应输出空列表。

输出严格 JSON 数组：[{{"question": "...", "out_of_scope_concept": "该问题涉及的本体外概念"}}]
不要输出任何解释文字。
"""

HARD_NEGATIVE_PROMPT = """你是数据合成专家。供应链本体中「企业」是一个统一对象类，但在不同关系中扮演不同角色：
- 销售订单 →属于企业客户→ 企业（此时企业是客户）
- 采购订单 →属于企业供应商→ 企业（此时企业是供应商）
- 产品 →由企业生产→ 企业（此时企业是生产商）

生成 {k} 个中文问题，问题里用角色化称呼（客户/供应商/厂商/生产商/买家/卖家）指代企业，
实体识别系统应统一归一化输出「企业」而不是角色名。

每个问题搭配一个第二实体，从这里选：{candidates}

输出严格 JSON 数组：[{{"question": "...", "entities": ["企业", "第二实体名"], "role_used": "问题中使用的角色称呼"}}]
不要输出任何解释文字。
"""


def parse_json_array(text: str):
    """容错解析：剥掉 markdown 代码围栏后解析 JSON 数组。"""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1:
        raise ValueError(f"响应中未找到 JSON 数组: {text[:200]}")
    return json.loads(text[start:end + 1])


def describe_path(rec: dict) -> str:
    if not rec["path_edges"]:
        return f"单实体查询：直接查询「{rec['entities'][0]}」自身的属性数据。"
    lines = []
    for e in rec["path_edges"]:
        arrow = "→" if e["direction"] == "forward" else "←(反向)"
        lines.append(f"  {e['from']} —[{e['relation']}]{arrow} {e['to']}")
    return f"{rec['hops']} 跳路径：\n" + "\n".join(lines)


def describe_props(rec: dict, max_per_entity: int = 6) -> str:
    lines = []
    for name, plist in rec["properties"].items():
        fields = ", ".join(f"{p['field']}({p['comment']})" if p["comment"] else p["field"]
                           for p in plist[:max_per_entity])
        lines.append(f"  {name}: {fields}")
    return "\n".join(lines)


def load_done_ids() -> set:
    done = set()
    if OUT_PATH.exists():
        for line in open(OUT_PATH, encoding="utf-8"):
            try:
                done.add(json.loads(line)["pair_id"])
            except (json.JSONDecodeError, KeyError):
                continue
    return done


def call_llm(client, model: str, prompt: str, retries: int = 3) -> str:
    for attempt in range(retries):
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=1.0,
            )
            return resp.choices[0].message.content
        except Exception as exc:  # noqa: BLE001
            if attempt == retries - 1:
                raise
            wait = 2 ** attempt
            print(f"  重试 {attempt + 1}/{retries} ({exc}) 等待 {wait}s")
            time.sleep(wait)
    raise RuntimeError("unreachable")


def synthesize_core(client, model: str, pairs: list, done: set, out_file):
    todo = [r for r in pairs if r["pair_id"] not in done]
    print(f"核心样本: 共 {len(pairs)} 组合, 待处理 {len(todo)}")
    for i, rec in enumerate(todo, 1):
        k = QUESTIONS_PER_SINGLE if rec["kind"] == "single" else QUESTIONS_PER_PAIR
        prompt = SYNTH_PROMPT.format(
            k=k,
            entities=json.dumps(rec["entities"], ensure_ascii=False),
            path_desc=describe_path(rec),
            props_desc=describe_props(rec),
            style_guide=STYLE_GUIDE,
        )
        try:
            items = parse_json_array(call_llm(client, model, prompt))
        except Exception as exc:  # noqa: BLE001
            print(f"  [{i}/{len(todo)}] {rec['pair_id']} 失败: {exc}")
            continue
        n = 0
        for it in items:
            q = (it.get("question") or "").strip()
            if not q:
                continue
            out_file.write(json.dumps({
                "question": q,
                "entities": rec["entities"],
                "pair_id": rec["pair_id"],
                "style": it.get("style", "unknown"),
                "source": "synthetic_core",
            }, ensure_ascii=False) + "\n")
            n += 1
        out_file.flush()
        print(f"  [{i}/{len(todo)}] {rec['pair_id']} +{n}")


def synthesize_negatives(client, model: str, all_entities: list, out_file,
                         n_reject: int = 400, n_hard: int = 400, batch: int = 20):
    # 拒识样本
    done_rounds = n_reject // batch
    print(f"拒识样本: {done_rounds} 批 × {batch}")
    for i in range(done_rounds):
        prompt = NEGATIVE_PROMPT.format(k=batch, all_entities="、".join(all_entities))
        try:
            items = parse_json_array(call_llm(client, model, prompt))
        except Exception as exc:  # noqa: BLE001
            print(f"  批 {i + 1} 失败: {exc}")
            continue
        for it in items:
            q = (it.get("question") or "").strip()
            if not q:
                continue
            out_file.write(json.dumps({
                "question": q,
                "entities": [],
                "pair_id": f"reject::{it.get('out_of_scope_concept', 'unknown')}",
                "style": "reject",
                "source": "synthetic_reject",
            }, ensure_ascii=False) + "\n")
        out_file.flush()
        print(f"  批 {i + 1}/{done_rounds} 完成")

    # 角色混淆 hard negatives
    partner_pool = ["销售订单", "采购订单", "产品", "发货单", "收货单", "销售订单行", "采购订单行"]
    done_rounds = n_hard // batch
    print(f"易混样本: {done_rounds} 批 × {batch}")
    for i in range(done_rounds):
        prompt = HARD_NEGATIVE_PROMPT.format(
            k=batch, candidates="、".join(random.sample(partner_pool, 4)))
        try:
            items = parse_json_array(call_llm(client, model, prompt))
        except Exception as exc:  # noqa: BLE001
            print(f"  批 {i + 1} 失败: {exc}")
            continue
        for it in items:
            q = (it.get("question") or "").strip()
            ents = it.get("entities") or []
            if not q or "企业" not in ents:
                continue
            out_file.write(json.dumps({
                "question": q,
                "entities": sorted(ents),
                "pair_id": f"hard::{'--'.join(sorted(ents))}",
                "style": f"role:{it.get('role_used', '')}",
                "source": "synthetic_hard",
            }, ensure_ascii=False) + "\n")
        out_file.flush()
        print(f"  批 {i + 1}/{done_rounds} 完成")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 个组合（试跑用）")
    ap.add_argument("--kind", choices=["core", "negative", "all"], default="all")
    args = ap.parse_args()

    cfg = get_llm_config()
    client = create_llm_client(cfg)
    model = cfg["model"]
    print(f"LLM: {model} @ {cfg.get('base_url', 'default')}")

    pairs = [json.loads(line) for line in open(PAIRS_PATH, encoding="utf-8")]
    all_entities = sorted({e for r in pairs if r["kind"] == "single" for e in r["entities"]})
    if args.limit:
        pairs = pairs[:args.limit]

    done = load_done_ids()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_PATH, "a", encoding="utf-8") as out_file:
        if args.kind in ("core", "all"):
            synthesize_core(client, model, pairs, done, out_file)
        if args.kind in ("negative", "all"):
            synthesize_negatives(client, model, all_entities, out_file)
    print(f"完成 → {OUT_PATH}")


if __name__ == "__main__":
    main()
