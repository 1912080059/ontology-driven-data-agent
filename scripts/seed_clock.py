# -*- coding: utf-8 -*-
"""灌数脚本的确定性时钟与随机种子。

评测需要可复现的数据快照，而 `date.today()` / `datetime.now()` 会让同一份脚本
在不同天重跑产出不同的日期列，指纹随之漂移。所有灌数脚本统一从这里取时间锚点。

环境变量：
  ONTOLOGY_SEED_DATE  锚点日期（YYYY-MM-DD），默认 2026-09-01；
                      设为 ``today`` 可回到跟随当天的旧行为（非可复现）
  ONTOLOGY_SEED       随机种子整数，默认 20260901
"""
import os
import random
from datetime import date, datetime, time

DEFAULT_SEED_DATE = "2026-09-01"
DEFAULT_SEED = 20260901

# 锚点时刻固定为当日 09:00:00，避免 datetime 列携带运行时刻
ANCHOR_TIME = time(9, 0, 0)


def resolve_seed() -> int:
    raw = (os.getenv("ONTOLOGY_SEED") or "").strip()
    if not raw:
        return DEFAULT_SEED
    return int(raw)


def resolve_anchor_date() -> date:
    raw = (os.getenv("ONTOLOGY_SEED_DATE") or DEFAULT_SEED_DATE).strip()
    if raw.lower() == "today":
        return date.today()
    return date.fromisoformat(raw)


def resolve_anchor_datetime() -> datetime:
    return datetime.combine(resolve_anchor_date(), ANCHOR_TIME)


def apply_seed() -> int:
    """播种全局随机源并返回所用种子，供脚本打印到日志。"""
    seed = resolve_seed()
    random.seed(seed)
    return seed


def describe() -> dict:
    """当前种子配置，供指纹文件记录。"""
    return {
        "seed": resolve_seed(),
        "anchor_date": resolve_anchor_date().isoformat(),
        "anchor_datetime": resolve_anchor_datetime().isoformat(),
    }
