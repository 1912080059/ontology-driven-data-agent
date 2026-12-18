# -*- coding: utf-8 -*-
"""检索与 SQL 生成链路的启发式规则开关。

仅供评测对照组（`no_heuristics`）使用：默认全开，行为与引入开关前完全一致。
开关随调用入参传递，进程内不留全局状态，不写本体文件与配置文件。
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any


@dataclass(frozen=True)
class Heuristics:
    """三项可关闭的启发式规则。"""

    # 企业角色剪枝：ENTERPRISE_RELATION_ROLES，禁止一次穿越企业时角色跳变
    role_pruning: bool = True
    # 路径必经关系约束：PRODUCT_ATTRIBUTION_REQUIRED_RELATIONS
    required_relations: bool = True
    # 销售订单末跳补丁：产品→订单→客户企业的角色物化
    sales_order_tail_patch: bool = True
    # 企业角色物化：目标含"企业"时，在路径两端补出尚未覆盖的企业角色（生产/供应/客户/承运/服务）
    materialize_roles: bool = True

    @classmethod
    def all_on(cls) -> "Heuristics":
        return cls()

    @classmethod
    def all_off(cls) -> "Heuristics":
        return cls(role_pruning=False, required_relations=False,
                   sales_order_tail_patch=False, materialize_roles=False)

    @classmethod
    def coerce(cls, value: Any) -> "Heuristics":
        """把 None / dict / bool / Heuristics 统一成 Heuristics；未知键直接报错。"""
        if value is None:
            return cls.all_on()
        if isinstance(value, cls):
            return value
        if isinstance(value, bool):
            return cls.all_on() if value else cls.all_off()
        if isinstance(value, dict):
            known = {f.name for f in fields(cls)}
            unknown = sorted(set(value) - known)
            if unknown:
                raise ValueError(f"未知的启发式开关：{unknown}，可选：{sorted(known)}")
            return cls(**{k: bool(v) for k, v in value.items()})
        raise TypeError(f"无法解析的启发式开关：{value!r}")

    def to_dict(self) -> dict[str, bool]:
        return {f.name: getattr(self, f.name) for f in fields(self)}
