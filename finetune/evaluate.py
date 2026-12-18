# -*- coding: utf-8 -*-
"""评测微调后的实体解析模型。

指标:
  1. exact_match  — 预测实体集合与标签完全一致(排序后比较), 主指标
  2. json_valid   — 输出可被解析为 JSON 数组的比例
  3. 按 kind 分组 — pair(组合) / single(单实体) / reject(拒识) / hard(角色易混)
  4. 误拒率      — 非拒识样本被预测为 [] 的比例

运行:
  python finetune/evaluate.py --split test_seen
  python finetune/evaluate.py --split test_unseen
  python finetune/evaluate.py --split both --adapter finetune/output/qwen2.5-7b-entity-lora/final

错误样本写入 finetune/output/eval_errors_{split}.jsonl 供 error analysis。
"""
import argparse
import json
import pathlib
from collections import defaultdict

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "finetune" / "data"
OUT_DIR = ROOT / "finetune" / "output"

MODEL_NAME = "Qwen/Qwen2.5-7B-Instruct"
DEFAULT_ADAPTER = OUT_DIR / "qwen2.5-7b-entity-lora" / "final"
BATCH_SIZE = 16
MAX_NEW_TOKENS = 48


def load_model(adapter_path: str | None):
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_NAME,
        quantization_config=bnb_config,
        torch_dtype=torch.bfloat16,
        device_map={"": 0},
        attn_implementation="sdpa",
    )
    if adapter_path:
        model = PeftModel.from_pretrained(model, adapter_path)
    model.eval()
    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    tokenizer.padding_side = "left"  # 批量生成必须左 padding
    return model, tokenizer


def parse_prediction(text: str):
    """从模型输出提取 JSON 数组; 解析失败返回 None。"""
    text = text.strip()
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1 or end < start:
        return None
    try:
        arr = json.loads(text[start:end + 1])
        if isinstance(arr, list) and all(isinstance(x, str) for x in arr):
            return sorted(arr)
    except json.JSONDecodeError:
        return None
    return None


@torch.no_grad()
def predict_batch(model, tokenizer, prompts: list[str]) -> list[str]:
    inputs = tokenizer(prompts, return_tensors="pt", padding=True).to(model.device)
    out = model.generate(
        **inputs,
        max_new_tokens=MAX_NEW_TOKENS,
        do_sample=False,
        pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
    )
    gen = out[:, inputs["input_ids"].shape[1]:]
    return tokenizer.batch_decode(gen, skip_special_tokens=True)


def evaluate_split(model, tokenizer, split: str):
    rows = [json.loads(l) for l in open(DATA_DIR / f"{split}.jsonl", encoding="utf-8")]
    prompts = [
        tokenizer.apply_chat_template(
            r["messages"][:2],  # system + user
            tokenize=False, add_generation_prompt=True,
        )
        for r in rows
    ]

    preds = []
    for i in range(0, len(prompts), BATCH_SIZE):
        preds.extend(predict_batch(model, tokenizer, prompts[i:i + BATCH_SIZE]))
        print(f"  {split}: {min(i + BATCH_SIZE, len(prompts))}/{len(prompts)}", end="\r")
    print()

    # ---- 统计 ----
    n = len(rows)
    stats = defaultdict(lambda: {"total": 0, "em": 0})
    n_valid = n_em = n_false_reject = n_nonreject = 0
    errors = []

    for row, raw in zip(rows, preds):
        gold = sorted(json.loads(row["messages"][2]["content"]))
        pred = parse_prediction(raw)
        kind = row["pair_id"].split("::")[0]
        em = pred is not None and pred == gold

        n_valid += pred is not None
        n_em += em
        stats[kind]["total"] += 1
        stats[kind]["em"] += em
        if gold:  # 非拒识样本
            n_nonreject += 1
            n_false_reject += pred == []
        if not em:
            errors.append({"question": row["messages"][1]["content"],
                           "gold": gold, "pred": pred, "raw": raw.strip(),
                           "kind": kind, "pair_id": row["pair_id"],
                           "style": row.get("style"), "source": row.get("source")})

    print(f"\n===== {split} (n={n}) =====")
    print(f"exact_match : {n_em / n:.4f}  ({n_em}/{n})")
    print(f"json_valid  : {n_valid / n:.4f}")
    if n_nonreject:
        print(f"误拒率      : {n_false_reject / n_nonreject:.4f}")
    for kind in sorted(stats):
        s = stats[kind]
        print(f"  {kind:<8} EM={s['em'] / s['total']:.4f}  ({s['em']}/{s['total']})")

    err_path = OUT_DIR / f"eval_errors_{split}.jsonl"
    err_path.parent.mkdir(parents=True, exist_ok=True)
    with open(err_path, "w", encoding="utf-8") as f:
        for e in errors:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(f"错误样本 {len(errors)} 条 → {err_path.name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="both", choices=["test_seen", "test_unseen", "both"])
    ap.add_argument("--adapter", default=str(DEFAULT_ADAPTER),
                    help="LoRA adapter 路径; 传 'none' 评测未微调基座(对照组)")
    args = ap.parse_args()

    adapter = None if args.adapter == "none" else args.adapter
    print(f"加载模型 {MODEL_NAME} + adapter={adapter}")
    model, tokenizer = load_model(adapter)

    splits = ["test_seen", "test_unseen"] if args.split == "both" else [args.split]
    for s in splits:
        evaluate_split(model, tokenizer, s)


if __name__ == "__main__":
    main()
