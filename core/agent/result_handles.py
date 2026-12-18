"""工具结果句柄的缓存、摘要与参数展开。"""
from __future__ import annotations

import time


class ResultHandleMixin:
    """管理 valid_paths 与 SQL 结果的短句柄。"""

    def _next_handle(self, prefix: str) -> str:
        self._handle_seq += 1
        return f"{prefix}{self._handle_seq}"

    def _handle_cfg(self) -> dict:
        try:
            cfg = self._get_llm_config().get("handle_passing") or {}
        except Exception:  # noqa: BLE001
            cfg = {}
        return {
            "enabled": str(cfg.get("enabled", True)).lower() != "false",
            "ttl_seconds": int(cfg.get("ttl_seconds", 1800) or 1800),
            "summary_mode": str(cfg.get("summary_mode", "slim") or "slim"),
        }

    def _cache_put(self, handle_id: str, value: object) -> None:
        expiry = self.__dict__.setdefault("_handle_expiry", {})
        now = time.time()
        for key in list(self._result_cache):
            if expiry.get(key, 0) <= now:
                self._result_cache.pop(key, None)
                expiry.pop(key, None)
        while len(self._result_cache) >= 128:
            key = next(iter(self._result_cache))
            self._result_cache.pop(key, None)
            expiry.pop(key, None)
        self._result_cache[handle_id] = value
        expiry[handle_id] = time.time() + self._handle_cfg()["ttl_seconds"]

    def _cache_get(self, handle_id: str):
        expiry = self.__dict__.setdefault("_handle_expiry", {})
        expires_at = expiry.get(handle_id)
        if expires_at is not None and time.time() > expires_at:
            self._result_cache.pop(handle_id, None)
            expiry.pop(handle_id, None)
            return None
        return self._result_cache.get(handle_id)

    @staticmethod
    def _slim_property(prop):
        if not isinstance(prop, dict):
            return prop
        slim = {"field": prop.get("field")}
        comment = prop.get("comment")
        if comment:
            slim["comment"] = comment
        property_type = prop.get("type")
        if property_type and str(property_type).lower() != "string":
            slim["type"] = property_type
        return slim

    def _register_semantic_paths(self, result: dict) -> dict:
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            return result
        payload = data.get("data") if isinstance(data.get("data"), dict) else data
        paths = payload.get("valid_paths") if isinstance(payload, dict) else None
        if not paths:
            return result
        self._last_valid_paths = paths
        cfg = self._handle_cfg()
        if not cfg["enabled"]:
            return result
        path_id = self._next_handle("P")
        self._cache_put(path_id, paths)

        entity_names: list[str] = []
        seen_entities: set[str] = set()
        field_index: dict[str, dict[str, str]] = {}
        for path in paths:
            if not isinstance(path, dict):
                continue
            occurrences: dict[str, int] = {}
            totals: dict[str, int] = {}
            for node in path.get("nodes", []) or []:
                if isinstance(node, dict):
                    name = str(node.get("name") or "").strip()
                    if name:
                        totals[name] = totals.get(name, 0) + 1
            for node in path.get("nodes", []) or []:
                if not isinstance(node, dict):
                    continue
                name = str(node.get("name") or "").strip()
                if name and name not in seen_entities:
                    seen_entities.add(name)
                    entity_names.append(name)
                if not name:
                    continue
                occurrences[name] = occurrences.get(name, 0) + 1
                ref = f"{name}{occurrences[name]}" if totals.get(name, 0) > 1 else name
                fields = field_index.setdefault(ref, {})
                for prop in node.get("properties", []) or []:
                    if not isinstance(prop, dict):
                        continue
                    field = str(prop.get("field") or "").strip()
                    comment = str(prop.get("comment") or "").strip()
                    if field and field not in fields:
                        fields[field] = comment

        note = (
            f"调用 query_data 时只需传 path_id=\"{path_id}\""
            "（服务端会自动展开为完整 valid_paths），不要复制 valid_paths 原文；"
            "field_index 中的键是可用字段名（值为中文注释），"
            "output/where 只能使用键本身，不要把注释拼进字段名；"
            f"如需查看某节点的完整属性明细，调用 inspect_paths 传 path_id=\"{path_id}\""
        )
        old_note = payload.get("note") or ""
        slim_payload = {
            **payload,
            "valid_paths": [],
            "path_id": path_id,
            "path_count": len(paths),
            "entities": entity_names,
            "field_index": field_index,
            "note": f"{old_note}；{note}" if old_note else note,
        }
        slim_data = {**data, "data": slim_payload} if payload is not data else slim_payload
        views = self.__dict__.setdefault("_path_views", {})
        views[path_id] = {k: slim_payload[k] for k in ("path_id", "entities", "field_index")}
        for key in list(views):
            if self._cache_get(key) is None:
                views.pop(key, None)
        return {**result, "data": slim_data}

    def _register_sql_result(self, result: dict) -> dict:
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            return result
        rows = data.get("data")
        if not isinstance(rows, list) or not rows:
            return result
        if not self._handle_cfg()["enabled"]:
            return result
        result_id = self._next_handle("R")
        self._cache_put(result_id, rows)

        try:
            preview_rows = int(
                (self._get_llm_config().get("context_compaction") or {}).get(
                    "tool_result_preview_rows", 20
                )
            )
        except Exception:  # noqa: BLE001
            preview_rows = 20

        total = len(rows)
        if total > preview_rows:
            view_rows = rows[:preview_rows]
            note = (
                f"以上仅为前 {preview_rows} 行预览，真实总行数 total_count={total}；"
                f"全量数据在服务端，如需去重/过滤/聚合请调用 handle_data 并传 "
                f"result_id=\"{result_id}\"，不要自行抄写数据行"
            )
        else:
            view_rows = rows
            note = (
                f"如需 handle_data 处理，直接传 result_id=\"{result_id}\""
                "（服务端持有全量数据），不要抄写数据行"
            )
        view = {
            **data,
            "data": view_rows,
            "total_count": total,
            "result_id": result_id,
            "note": note,
        }
        if getattr(self, "_present_query_results", False):
            # Full rows remain in the result cache and UI event, never in the
            # model's repeated context. Preserve source fields in the samples.
            columns = list(dict.fromkeys(key for row in rows if isinstance(row, dict) for key in row))
            view = {
                "data": view_rows, "columns": columns, "total_count": total,
                "result_id": result_id, "table_presented": True,
                "query_limit": (data.get("pushdown") or {}).get("limit", data.get("limit")),
                "note": f"本次返回 {total} 行已交给前端表格，以上仅为样例。"
                        "不要抄表或为补齐样例另查分页；本次返回数量不等于数据库匹配总数。"
                        "只有用户要求更多/全部且达到查询上限时才继续数据库分页。"
                        f"统计需使用完整结果 result_id={result_id}，禁止用样例推算。",
            }
        return {**result, "data": view}

    def _expand_handles(self, func_name: str, params: dict) -> tuple[dict, str | None]:
        if func_name == "query_data":
            path_id = str(params.get("path_id") or "")
            if path_id:
                params = dict(params)
                cached = self._cache_get(path_id)
                if cached:
                    params["valid_paths"] = cached
                elif not params.get("valid_paths"):
                    return params, (
                        f'path_id="{path_id}" 在服务端缓存中不存在或已过期。'
                        "请重新调用 semantic_retrieval 获取新的 path_id 后再取数，"
                        "不要凭记忆手写 valid_paths。"
                    )
        elif func_name == "handle_data":
            result_id = str(params.get("result_id") or "")
            if result_id:
                params = dict(params)
                cached = self._cache_get(result_id)
                if cached is not None:
                    params["list"] = cached
                else:
                    return params, (
                        f'result_id="{result_id}" 在服务端缓存中不存在或已过期。'
                        "请重新调用 query_data 取回数据并使用新的 result_id，"
                        "不要用自行抄写的 list 绕过失效句柄。"
                    )
        return params, None

    def _run_inspect_paths(self, params: dict) -> dict:
        path_id = str(params.get("path_id") or "")
        cached = self._cache_get(path_id) if path_id else None
        if not cached:
            return {
                "success": False,
                "error_code": "HANDLE_MISS",
                "duration_ms": 0,
                "error": (
                    f'path_id="{path_id}" 在服务端缓存中不存在或已过期。'
                    "请重新调用 semantic_retrieval 获取新的 path_id。"
                ),
            }
        node_filter = str(params.get("node") or "").strip()
        paths = cached
        if node_filter:
            nodes = []
            for path in paths if isinstance(paths, list) else []:
                for node in (path.get("nodes") or []) if isinstance(path, dict) else []:
                    if isinstance(node, dict) and node.get("name") == node_filter:
                        nodes.append(node)
            if not nodes:
                return {
                    "success": False,
                    "duration_ms": 0,
                    "error": f'路径 {path_id} 中不存在名为 "{node_filter}" 的节点。',
                }
            return {
                "success": True,
                "duration_ms": 0,
                "data": {"path_id": path_id, "node": node_filter, "nodes": nodes},
            }
        return {
            "success": True,
            "duration_ms": 0,
            "data": {"path_id": path_id, "valid_paths": paths},
        }
