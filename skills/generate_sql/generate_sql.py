import requests

from config.backend_config import build_url, get_backend_headers


class GenerateSqlSkill:
    """推理引擎生成SQL语句技能"""
    BASE_URL = build_url("/generate-sql")

    @staticmethod
    def _extract_pushdown_options(req_data: dict) -> dict:
        order_by = req_data.get("order_by") or req_data.get("sort_by") or []
        if isinstance(order_by, dict):
            order_by = [order_by]
        if isinstance(order_by, str):
            order_by = [{"field": order_by, "direction": req_data.get("direction", "asc")}]

        limit = req_data.get("limit")
        if limit is None:
            limit = req_data.get("top_n") or req_data.get("top_k")

        page = req_data.get("page")
        page_size = req_data.get("page_size")
        offset = req_data.get("offset")

        if page is not None and page_size is not None:
            try:
                page_int = int(page)
                page_size_int = int(page_size)
                offset = max(0, (page_int - 1) * page_size_int)
                limit = page_size_int
            except (TypeError, ValueError):
                pass

        try:
            limit = int(limit) if limit is not None else None
        except (TypeError, ValueError):
            limit = None

        try:
            offset = int(offset) if offset is not None else None
        except (TypeError, ValueError):
            offset = None

        normalized_order_by = []
        for item in order_by:
            if isinstance(item, dict):
                field = str(item.get("field") or item.get("name") or "").strip()
                direction = str(item.get("direction") or item.get("order") or "asc").strip().lower()
            else:
                field = str(item).strip()
                direction = str(req_data.get("direction", "asc")).strip().lower()

            if not field:
                continue
            normalized_order_by.append({"field": field, "direction": "desc" if direction == "desc" else "asc"})

        return {
            "order_by": normalized_order_by,
            "limit": limit,
            "offset": offset,
        }

    @staticmethod
    def _sql_field_name(field: str) -> str:
        field = field.strip()
        if "." in field:
            field = field.split(".")[-1]
        return field

    @classmethod
    def _apply_sql_pushdown(cls, sql: str, options: dict) -> str:
        text = (sql or "").strip()
        if not text:
            return sql

        if text.endswith(";"):
            text = text[:-1].rstrip()

        upper = text.upper()
        order_by = options.get("order_by") or []
        limit = options.get("limit")
        offset = options.get("offset")

        clauses = []
        if order_by and "ORDER BY" not in upper:
            clause_parts = []
            for item in order_by:
                field = cls._sql_field_name(item["field"])
                direction = "DESC" if item["direction"] == "desc" else "ASC"
                clause_parts.append(f"{field} {direction}")
            clauses.append("ORDER BY " + ", ".join(clause_parts))

        if limit is not None and "LIMIT" not in upper:
            if offset is not None and offset >= 0:
                clauses.append(f"LIMIT {offset}, {limit}")
            else:
                clauses.append(f"LIMIT {limit}")

        if not clauses:
            return text

        return f"{text} {' '.join(clauses)}"

    @staticmethod
    def _normalize_where(where: list) -> list:
        """缺失 operator 时默认 '='；不支持的显式运算符必须拒绝，不能改义。"""
        # 与 registry._WHERE_ITEM_SCHEMA 保持一致（契约测试约束支持集）。
        valid_ops = {"=", ">", "<", "like"}
        normalized = []
        for item in (where or []):
            if not isinstance(item, dict):
                continue
            op = str(item.get("operator", "=")).strip().lower()
            if op not in valid_ops:
                raise ValueError(
                    f"不支持的 where operator：{item.get('operator')!r}；"
                    "仅支持 =、>、<、like，不会自动替换运算符。"
                )
            normalized.append({**item, "operator": op})
        return normalized

    @classmethod
    def run(cls, req_data: dict):
        """
        生成图查询SQL
        :param req_data: 完整任务结构化参数
        :return: 标准可执行SQL语句
        """
        req_data = dict(req_data or {})
        pushdown_options = cls._extract_pushdown_options(req_data)
        valid_paths = req_data.get("valid_paths", [])
        if not valid_paths:
            raise ValueError(
                "valid_paths 为空（若传了 path_id，说明句柄已失效）。"
                "请重新调用 semantic_retrieval 获取新的 path_id，再传入此工具。"
            )
        # 严格按接口文档发送所有必填字段，缺失时补默认值，不能用 if key in req_data 过滤
        payload = {
            "request_type": req_data.get("request_type", "read_all"),
            "valid_paths": valid_paths,
            "where": cls._normalize_where(req_data.get("where", [])),
            "output": req_data.get("output", []),
            "group_by": req_data.get("group_by", []) or [],
            "aggregations": req_data.get("aggregations", []) or [],
            "include_synthetic": bool(req_data.get("include_synthetic", False)),
        }
        resp = requests.post(cls.BASE_URL, json=payload, headers=get_backend_headers(), timeout=15)
        if not resp.ok:
            raise ValueError(f"{resp.status_code} {resp.reason}: {resp.text}")
        result = resp.json()
        if isinstance(result, dict) and result.get("sql"):
            result["sql"] = cls._apply_sql_pushdown(result["sql"], pushdown_options)
            if pushdown_options.get("order_by") or pushdown_options.get("limit") is not None:
                result["pushdown"] = pushdown_options
        return result


if __name__ == "__main__":
    # 测试入参模板（使用真实接口格式）
    test_param = {
        "valid_paths": [
            {
                "nodes": [
                    {"name": "用户", "properties": [{"field": "user_id", "comment": "用户ID"}]},
                    {"name": "订单", "properties": [{"field": "pay_amount", "comment": "支付金额"}, {"field": "order_id", "comment": "订单ID"}]}
                ],
                "edges": ["下单"],
                "hops": 1,
                "path": "用户 → 下单 → 订单"
            }
        ],
        "where": [{"用户.user_id": "1002"}],
        "output": ["订单.pay_amount", "订单.order_id"]
    }
    res = GenerateSqlSkill.run(test_param)
    print(res)
