# 微调任务简报：实体解析小模型（给 AI 助手的执行指南）

> 你（AI 助手）正在一台 **RTX 5080 16GB (Blackwell)** 的机器上，Python 训练环境**已配置完毕**。
> 你的任务：按下面的三步执行 QLoRA 微调并汇报评测结果。所有数据和脚本已就绪，**不需要重新生成数据、不需要改超参**，直接执行即可。

## 1. 背景（30 秒了解）

这是一个「本体知识图谱智能查询 Agent」项目。Agent 的查询链路为：

```
用户问题 → [LLM 识别本体实体] → semantic_retrieval(BFS 确定性寻路) → generate_sql → execute_sql
```

整条链路中唯一依赖 LLM 语义理解的环节是第一步「问题 → 本体实体集合」。本次微调训练一个 7B 小模型专门做这一步，替换在线大模型 API，实现降本 + 提速 + 数据不出域。

**任务定义**：输入用户自然语言问题，输出查询所需的本体对象类最小集合（严格 JSON 数组）。

- 词表封闭：30 个对象类（企业、产品、销售订单、生产工单……）
- 标签空间封闭：463 个合法组合（见 `finetune/data/pairs.jsonl`）
- 拒识：问题核心概念不在本体内 → 输出 `[]`
- 角色归一化：问题里说"客户/供应商/厂商"→ 都要映射到规范名"企业"

系统提示词（已固化在数据里，勿改）：
> 你是供应链本体实体识别器。给定用户问题，输出查询所需的本体对象类最小集合（只含起点和终点实体，不含中间实体），严格 JSON 数组格式。若问题核心概念不在本体内，输出 []。

## 2. 现状：什么已经完成

| 产物 | 位置 | 说明 |
|---|---|---|
| 训练集 | `finetune/data/train.jsonl` | 2548 条，chat messages 格式 |
| 验证集 | `finetune/data/val.jsonl` | 173 条 |
| 测试集(见过组合×新问法) | `finetune/data/test_seen.jsonl` | 175 条，主指标 |
| 测试集(留出组合) | `finetune/data/test_unseen.jsonl` | 126 条，考察组合泛化 |
| 标签空间 | `finetune/data/pairs.jsonl` | 463 合法组合+路径语义 |
| 训练脚本 | `finetune/train_qlora.py` | Qwen2.5-7B + QLoRA，已按 16G 显存调好 |
| 评测脚本 | `finetune/evaluate.py` | EM/JSON合法率/分组指标/误拒率 |
| 依赖锁定 | `finetune/requirements.txt` | trl==0.12.2 等（脚本按此版本 API 编写）|

数据构成：手写高质量样本 304 条（口语/隐式/条件问法 + 55 拒识 + 39 角色易混）+ 模板扩充 2718 条（463 组合全覆盖）。数据已校验：0 非法标签、0 重复。

训练配置（已在脚本里，仅供了解）：4bit NF4 + bf16、LoRA r=16 全线性层(~40M 参数)、有效 batch 16、lr 1e-4 cosine、3 epoch(~480 步)、completion-only loss（只对 assistant 部分算损失）。预计显存峰值 ~9GB，训练 20~30 分钟。

## 3. 你要执行的三步（严格按顺序）

在项目根目录（`finetune/` 的上一级）依次执行：

```bash
# ① 先跑未微调基座的对照评测 —— 这组数字是 before/after 对比的基线，绝对不能跳过
python finetune/evaluate.py --adapter none --split both

# ② 训练（首次运行会自动从 HuggingFace 下载 Qwen/Qwen2.5-7B-Instruct，约 15GB）
python finetune/train_qlora.py

# ③ 微调后评测
python finetune/evaluate.py --split both
```

每步完成后把关键数字记下来，最后汇总成一张 before/after 对比表：

| 指标 | 基座(①) | 微调后(③) |
|---|---|---|
| test_seen EM | | |
| test_unseen EM | | |
| json_valid | | |
| reject EM (拒识) | | |
| hard EM (角色归一化) | | |
| 误拒率 | | |

## 4. 结果判读与应对

- **成功标准**：test_seen EM ≥ 0.95，test_unseen EM ≥ 0.85，json_valid ≈ 1.0
- 指标不达标时看 `finetune/output/eval_errors_*.jsonl` 做 error analysis，按症状定向补数据（不要盲目加量）：
  - test_unseen 明显低于 test_seen → 问法多样性不足，补模板句式或手写问法
  - reject EM 低（把"仓库/物流/工资"识别成了实体）→ 补拒识样本
  - hard EM 低（"供应商"没归一化到"企业"）→ 补角色易混样本
  - json_valid < 0.98 → 检查生成截断（max_new_tokens）或训练是否收敛
- 补数据方法：在 `finetune/data/` 下新建 `raw_samples_batch03.jsonl`（格式同 batch02），然后重跑 `python finetune/data_pipeline/build_dataset.py` 再训练

## 5. 可能遇到的坑

- **bitsandbytes 报 no kernel / CUDA error**：Blackwell(sm_120) 需要 torch≥2.7+cu128 且 bitsandbytes≥0.45.4。验证：`python -c "import torch; print(torch.__version__, torch.cuda.get_device_capability())"` 应输出 `(12, 0)`
- **OOM**（理论上不会，峰值 ~9G）：把 `train_qlora.py` 里 `per_device_train_batch_size` 降到 4、`gradient_accumulation_steps` 升到 4
- **trl API 报错**（参数不存在之类）：环境里 trl 版本与 0.12.2 不符，`pip install trl==0.12.2 transformers==4.46.3 peft==0.13.2` 对齐
- **HuggingFace 下载慢/失败**：`export HF_ENDPOINT=https://hf-mirror.com` 后重试

## 6. 训练成功后的后续（本次会话可顺带完成）

1. 写 `finetune/merge_and_export.py`：LoRA 合并回基座 → 保存 fp16 完整模型
2. 转 GGUF（llama.cpp 的 `convert_hf_to_gguf.py`）+ q4_k_m 量化 → 注册进 Ollama
3. 最终目标：Agent 的实体识别层改调本地 Ollama 模型（这步回到开发机做）

---
*数据管线可复现：`enumerate_pairs.py`（枚举标签空间）→ `template_expand.py`（模板扩充）→ 手写批次 → `build_dataset.py`（清洗/去重/防泄漏切分）。切分保证同一问题绝不跨集合，且 20 个组合完全留出作 test_unseen。*
