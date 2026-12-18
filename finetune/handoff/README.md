# 微调交接包（给 AI 助手的完整执行指南）

> 你（AI 助手）在一台 **RTX 5080 16GB (Blackwell)** 的机器上，Python 训练环境已配置完毕。
> 本目录只有 5 个 md 文件，**没有任何代码和数据文件**——你的第一个任务就是从这些 md 里把它们重构出来，然后执行 QLoRA 微调并汇报评测结果。

## 第 0 步：重构文件（必须最先做）

按序号阅读本目录的 4 个文档，把其中每个代码块的内容**原样逐字**写入其标注的目标路径（UTF-8 编码，不得增删改任何字符）。目标路径相对于**项目根目录**（自选一个工作目录作为根即可，所有脚本用相对结构定位）：

| 文档 | 重构出的文件 |
|---|---|
| `01_ontology.md` | `ontology_backend/SupplyChain（供应链）.json`（注意文件名含中文括号） |
| `02_data_pipeline.md` | `finetune/data_pipeline/enumerate_pairs.py`、`template_expand.py`、`build_dataset.py` |
| `03_handwritten_data.md` | `finetune/data/raw_samples.jsonl`（148 行）、`finetune/data/raw_samples_batch02.jsonl`（156 行）——**手写数据，不可再生，严禁增删改行** |
| `04_training_scripts.md` | `finetune/requirements.txt`、`finetune/train_qlora.py`、`finetune/evaluate.py` |

然后在项目根目录依次运行数据管线（纯标准库，无需装依赖；全程 seed=42 确定性可复现）：

```bash
python finetune/data_pipeline/enumerate_pairs.py
python finetune/data_pipeline/template_expand.py
python finetune/data_pipeline/build_dataset.py
```

**逐项核对输出与下面的黄金标准完全一致**，任何一个数字不符都说明重构出错（多半是代码块没有逐字复制），必须回头排查，不得带病进入训练：

```text
enumerate_pairs.py:
  对象类: 30
  双实体组合: 435 其中连通 433, 不连通 2
  单实体组合: 30
  合法组合总数: 463
  跳数分布: {1: 36, 2: 79, 3: 107, 4: 91, 5: 63, 6: 28, 7: 18, 8: 11}

template_expand.py:
  模板扩充完成: 2718 条

build_dataset.py:
  输入文件: ['raw_samples.jsonl', 'raw_samples_batch02.jsonl', 'raw_samples_template.jsonl']
  train         2548 条  (template 2291 / claude_direct 257)
  val            173 条  (template 149 / claude_direct 24)
  test_seen      175 条  (template 158 / claude_direct 17)
  test_unseen    126 条  (template 120 / claude_direct 6)
  清洗: raw=3022 bad=0 dup=0 kept=3022
```

## 第 1 步：确认/安装依赖

```bash
# Blackwell(sm_120) 必须 cu128 版 torch
pip install torch --index-url https://download.pytorch.org/whl/cu128
pip install -r finetune/requirements.txt
# 验证: 应输出 (12, 0)
python -c "import torch; print(torch.__version__, torch.cuda.get_device_capability())"
```

## 第 2~4 步：微调三步（严格按顺序）

```bash
# ② 未微调基座对照评测 —— before/after 基线，绝对不能跳过
python finetune/evaluate.py --adapter none --split both

# ③ 训练（首次自动下载 Qwen/Qwen2.5-7B-Instruct 约 15GB；预计显存峰值 ~9GB，20~30 分钟）
python finetune/train_qlora.py

# ④ 微调后评测
python finetune/evaluate.py --split both
```

每步记下关键数字，最后汇总 before/after 对比表：

| 指标 | 基座(②) | 微调后(④) |
|---|---|---|
| test_seen EM | | |
| test_unseen EM | | |
| json_valid | | |
| reject EM (拒识) | | |
| hard EM (角色归一化) | | |
| 误拒率 | | |

## 任务背景（30 秒了解）

「本体知识图谱智能查询 Agent」查询链路：`用户问题 → [LLM 识别本体实体] → semantic_retrieval(BFS 确定性寻路) → generate_sql → execute_sql`。唯一依赖 LLM 语义理解的是第一步，本次微调训练 7B 小模型专做「问题 → 本体对象类最小集合(严格 JSON 数组)」，替换在线 API：降本 + 提速 + 数据不出域。

- 词表封闭：30 个对象类；标签空间封闭：463 个合法组合
- 拒识：核心概念不在本体内 → 输出 `[]`
- 角色归一化："客户/供应商/厂商" → 规范名"企业"
- 系统提示词已固化在数据里，勿改

## 结果判读与应对

- **成功标准**：test_seen EM ≥ 0.95，test_unseen EM ≥ 0.85，json_valid ≈ 1.0
- 不达标时看 `finetune/output/eval_errors_*.jsonl` 做 error analysis，按症状定向补数据（不要盲目加量）：
  - test_unseen 明显低于 test_seen → 问法多样性不足，补模板句式或手写问法
  - reject EM 低（把"仓库/物流/工资"识别成了实体）→ 补拒识样本
  - hard EM 低（"供应商"没归一化到"企业"）→ 补角色易混样本
  - json_valid < 0.98 → 检查生成截断（max_new_tokens）或训练是否收敛
- 补数据：在 `finetune/data/` 新建 `raw_samples_batch03.jsonl`（格式同 batch02），重跑 `build_dataset.py` 再训练

## 可能遇到的坑

- **bitsandbytes 报 no kernel / CUDA error**：Blackwell 需要 torch≥2.7+cu128 且 bitsandbytes≥0.45.4
- **OOM**（理论上不会，峰值 ~9G）：`train_qlora.py` 里 `per_device_train_batch_size` 降到 4、`gradient_accumulation_steps` 升到 4
- **trl API 报错**：版本与 0.12.2 不符，`pip install trl==0.12.2 transformers==4.46.3 peft==0.13.2` 对齐
- **HuggingFace 下载慢/失败**：`export HF_ENDPOINT=https://hf-mirror.com` 后重试

## 训练成功后的后续（可顺带完成）

1. 写 `finetune/merge_and_export.py`：LoRA 合并回基座 → 保存 fp16 完整模型
2. 转 GGUF（llama.cpp 的 `convert_hf_to_gguf.py`）+ q4_k_m 量化 → 注册进 Ollama
3. 最终目标：Agent 实体识别层改调本地 Ollama 模型（这步回开发机做）
