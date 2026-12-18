# 实体识别小模型微调（QLoRA）

查询链路中唯一依赖 LLM 语义理解的环节是「问题 → 本体实体集合」。本目录用 QLoRA 微调一个 7B 小模型专门做这一步，目标是以本地小模型替换在线大模型调用。

## 任务定义

- **输入**：用户自然语言问题
- **输出**：查询所需的本体对象类最小集合（严格 JSON 数组）
- **词表**：30 个对象类；标签空间：463 个合法组合（见 `data/pairs.jsonl`）
- **拒识**：问题核心概念不在本体内 → 输出 `[]`
- **角色归一化**：问题里的客户 / 供应商 / 厂商 → 都映射到规范名「企业」

## 目录内容

| 路径 | 说明 |
|---|---|
| `data/train.jsonl` | 训练集 2548 条（chat messages 格式） |
| `data/val.jsonl` | 验证集 173 条 |
| `data/test_seen.jsonl` | 测试集 175 条（见过组合 × 新问法，主指标） |
| `data/test_unseen.jsonl` | 测试集 126 条（留出组合，考察组合泛化） |
| `data/pairs.jsonl` | 463 个合法标签组合 + 路径语义 |
| `data_pipeline/` | 数据管线：`enumerate_pairs.py` → `template_expand.py` → `build_dataset.py`（清洗 / 去重 / 防泄漏切分） |
| `train_qlora.py` | Qwen2.5-7B-Instruct + QLoRA：4bit NF4 + bf16，LoRA r=16 全线性层，有效 batch 16，lr 1e-4 cosine，3 epoch |
| `evaluate.py` | EM / JSON 合法率 / 分组指标 / 误拒率 |

## 使用

```bash
pip install -r finetune/requirements.txt   # trl 0.12.2 / peft 0.13.2 / transformers 4.46.3

# ① 基座对照
python finetune/evaluate.py --adapter none --split both

# ② 训练（首次运行会自动下载 Qwen/Qwen2.5-7B-Instruct，约 15GB）
python finetune/train_qlora.py

# ③ 微调后评测
python finetune/evaluate.py --split both
```

显存参考：RTX 5080 16GB 峰值约 9GB，训练约 20–30 分钟；Blackwell（sm_120）需要 torch ≥ 2.7 + cu128 且 bitsandbytes ≥ 0.45.4。

## 指标目标

| 指标 | 目标 |
|---|---|
| `test_seen` EM | ≥ 0.95 |
| `test_unseen` EM | ≥ 0.85 |
| `json_valid` | ≈ 1.0 |
| 拒识 EM / 角色归一化 EM / 误拒率 | 见评测输出 |

评测误差样本写入 `finetune/output/eval_errors_*.jsonl`，用于定向补数据（问法多样性 / 拒识 / 角色易混 / JSON 合法性）。