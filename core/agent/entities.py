"""
本体实体定义加载 —— 从 agent_loop 抽出。

动态从实时 API 获取实体列表，失败时降级到本地 JSON，带 TTL 缓存。
"""
from __future__ import annotations

import json
import pathlib
import time
from typing import Any

from config.llm_config import get_llm_config
from core.observability.logger import setup_logger
from skills.list_entities.list_entities import ListEntitiesSkill

logger = setup_logger("agent")

_PROJECT_ROOT = pathlib.Path(__file__).parents[2]
_ENTITIES_FILE = _PROJECT_ROOT / "config" / "entities.json"
_ENTITIES_FALLBACK_FILES = [
    _PROJECT_ROOT / "config" / "entities.json",
    _PROJECT_ROOT / "entities.json",  # 兼容旧位置
]

# 实体定义缓存，避免重复读取文件
_ENTITIES_CACHE: str | None = None
_ENTITIES_CACHE_EXPIRES_AT = 0.0
_ENTITIES_CACHE_TTL_SECONDS = 300


def _extract_entity_names(payload: Any) -> list[str]:
    """兼容多种 objectTypes 返回结构，提取实体名称。"""
    if isinstance(payload, dict):
        candidates = (
            payload.get("object_types")
            or payload.get("objectTypes")
            or payload.get("data")
            or payload.get("items")
            or payload.get("result")
            or []
        )
    else:
        candidates = payload

    if isinstance(candidates, dict):
        candidates = candidates.get("object_types") or candidates.get("data") or candidates.get("items") or []
    if not isinstance(candidates, list):
        return []

    names: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        if isinstance(item, dict):
            name = item.get("name") or item.get("label") or item.get("type") or item.get("object_type")
        else:
            name = item
        name = str(name or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def _format_entities_section(names: list[str], source: str) -> str:
    lines = [
        f"## 本体实体定义（来源：{source}）",
        "将用户自然语言中的业务术语映射到以下本体实体名称：\n",
    ]
    lines.extend(f"- **{name}**" for name in names)
    return "\n".join(lines)


def _load_entities_from_api() -> str | None:
    cfg = get_llm_config()
    ontology_cfg = cfg.get("ontology") if isinstance(cfg.get("ontology"), dict) else {}
    url = str(ontology_cfg.get("object_types_url") or ontology_cfg.get("objectTypesUrl") or ListEntitiesSkill.BASE_URL)
    timeout = int(ontology_cfg.get("timeout", 5))
    result = ListEntitiesSkill.run({"url": url, "timeout": timeout})
    names = _extract_entity_names(result.get("data"))
    if not names:
        raise ValueError("/objectTypes 未返回可识别的实体名称")
    return _format_entities_section(names, f"实时 API {url}")


def _load_entities_from_file() -> str:
    for path in _ENTITIES_FALLBACK_FILES:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            continue

        graph_name = data.get("name", path.name) if isinstance(data, dict) else path.name
        names = _extract_entity_names(data)
        if names:
            return _format_entities_section(names, f"本地文件 {graph_name}")

    paths = "、".join(str(path) for path in _ENTITIES_FALLBACK_FILES)
    return f"## 本体实体定义\n（实时 API 不可用，且本地降级文件未找到或为空：{paths}）"


def _load_entities_section() -> str:
    """动态获取本体实体列表，API 不可用时降级到本地 JSON。"""
    global _ENTITIES_CACHE, _ENTITIES_CACHE_EXPIRES_AT

    now = time.time()
    if _ENTITIES_CACHE is not None and now < _ENTITIES_CACHE_EXPIRES_AT:
        return _ENTITIES_CACHE

    try:
        _ENTITIES_CACHE = _load_entities_from_api()
        logger.info("[实体列表] 已从实时 API 获取")
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[实体列表] API 获取失败，降级到本地 JSON: {exc}")
        _ENTITIES_CACHE = _load_entities_from_file()

    _ENTITIES_CACHE_EXPIRES_AT = now + _ENTITIES_CACHE_TTL_SECONDS
    return _ENTITIES_CACHE
