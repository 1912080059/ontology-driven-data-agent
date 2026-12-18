# -*- coding: utf-8 -*-
"""QLoRA 微调 Qwen2.5-7B-Instruct —— 实体解析小模型。

任务: 用户问题 → 本体对象类最小集合(JSON 数组), 替换 Agent 中 semantic_retrieval 的 LLM 实体识别层。

硬件: RTX 5080 16GB (Blackwell sm_120)
  - 必须 torch>=2.7 + cu128, bitsandbytes>=0.45.4, 否则不认 Blackwell
  - 4bit NF4 权重约 4.5GB + LoRA/优化器/激活, 峰值约 9GB, 16G 充裕

WSL2 环境安装:
  pip install torch --index-url https://download.pytorch.org/whl/cu128
  pip install -r finetune/requirements.txt

运行:
  python finetune/train_qlora.py
"""
import pathlib

import torch
from datasets import load_dataset
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
from trl import DataCollatorForCompletionOnlyLM, SFTConfig, SFTTrainer

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "finetune" / "data"
OUTPUT_DIR = ROOT / "finetune" / "output" / "qwen2.5-7b-entity-lora"

MODEL_NAME = "Qwen/Qwen2.5-7B-Instruct"

# Qwen chat 模板中 assistant 回复的起始标记 —— completion-only loss 的分界线
RESPONSE_TEMPLATE = "<|im_start|>assistant\n"


def main():
    # ---- 4bit 量化加载 (QLoRA) ----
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
    model.config.use_cache = False  # 与 gradient checkpointing 冲突

    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    tokenizer.padding_side = "right"

    # ---- LoRA: 全线性层, r=16 → 约 40M 可训练参数 ----
    peft_config = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
    )

    # ---- 数据: messages 格式, SFTTrainer 自动套 chat template ----
    dataset = load_dataset("json", data_files={
        "train": str(DATA_DIR / "train.jsonl"),
        "val": str(DATA_DIR / "val.jsonl"),
    })

    args = SFTConfig(
        output_dir=str(OUTPUT_DIR),
        num_train_epochs=3,
        per_device_train_batch_size=8,
        gradient_accumulation_steps=2,      # 有效 batch 16
        learning_rate=1e-4,
        lr_scheduler_type="cosine",
        warmup_ratio=0.03,
        max_seq_length=256,                 # 问题+答案都很短
        packing=False,                      # completion-only loss 不能 packing
        bf16=True,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        optim="paged_adamw_8bit",
        logging_steps=10,
        eval_strategy="epoch",
        save_strategy="epoch",
        save_total_limit=2,
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        report_to="none",
        seed=42,
    )

    # 只对 assistant 部分算 loss, prompt 部分 mask 掉
    collator = DataCollatorForCompletionOnlyLM(RESPONSE_TEMPLATE, tokenizer=tokenizer)

    trainer = SFTTrainer(
        model=model,
        args=args,
        train_dataset=dataset["train"],
        eval_dataset=dataset["val"],
        peft_config=peft_config,
        data_collator=collator,
        processing_class=tokenizer,
    )

    n_trainable = sum(p.numel() for p in trainer.model.parameters() if p.requires_grad)
    print(f"可训练参数: {n_trainable / 1e6:.1f}M")

    trainer.train()
    trainer.save_model(str(OUTPUT_DIR / "final"))
    tokenizer.save_pretrained(str(OUTPUT_DIR / "final"))
    print(f"LoRA adapter 已保存到 {OUTPUT_DIR / 'final'}")


if __name__ == "__main__":
    main()
