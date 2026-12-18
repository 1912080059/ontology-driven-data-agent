"""
数据处理技能（纯 Python，不调用任何 HTTP 接口）
支持：asc/desc 排序、filter 过滤、dedup 去重、paginate 分页、
      sum/max/min/avg 聚合、group 分组、range 区间分段、add/subtract 加减运算
"""
from __future__ import annotations


class HandleDataSkill:
    """对 query_data 返回的数据列表进行纯内存数据处理"""

    @classmethod
    def run(cls, params: dict) -> dict:
        handle_type = str(params.get("handle_type", "")).strip().lower()
        attributes = params.get("attributes", [])
        if isinstance(attributes, str):
            attributes = [a.strip() for a in attributes.split(",")]
        data_list = params.get("list", [])

        handlers = {
            "asc":      lambda: cls._sort(data_list, attributes, ascending=True),
            "desc":     lambda: cls._sort(data_list, attributes, ascending=False),
            "filter":   lambda: cls._filter(data_list, attributes, params),
            "dedup":    lambda: cls._dedup(data_list, attributes),
            "paginate": lambda: cls._paginate(data_list, params),
            "sum":      lambda: cls._aggregate(data_list, attributes, "sum"),
            "max":      lambda: cls._aggregate(data_list, attributes, "max"),
            "min":      lambda: cls._aggregate(data_list, attributes, "min"),
            "avg":      lambda: cls._aggregate(data_list, attributes, "avg"),
            "group":    lambda: cls._group(data_list, attributes),
            "range":    lambda: cls._range_segment(data_list, attributes, params),
            "add":      lambda: cls._arithmetic(data_list, attributes, "add"),
            "subtract": lambda: cls._arithmetic(data_list, attributes, "subtract"),
        }

        if handle_type not in handlers:
            return {
                "success": False,
                "error": f"不支持的 handle_type：'{handle_type}'",
                "supported": list(handlers.keys()),
            }

        try:
            result = handlers[handle_type]()
            count = len(result) if isinstance(result, list) else None
            return {"success": True, "handle_type": handle_type, "count": count, "data": result}
        except Exception as exc:
            return {"success": False, "handle_type": handle_type, "error": str(exc)}

    # ------------------------------------------------------------------ #
    #  排序                                                                 #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _sort(data: list, attributes: list, ascending: bool) -> list:
        if not attributes or not data:
            return data
        key = attributes[0]
        return sorted(data, key=lambda row: (row.get(key) is None, row.get(key, 0)),
                      reverse=not ascending)

    # ------------------------------------------------------------------ #
    #  过滤                                                                 #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _filter(data: list, attributes: list, params: dict) -> list:
        """
        过滤数据。
        params.condition = {"op": ">/</>=/<=/ ==/!=", "value": <数值或字符串>}
        """
        if not attributes or not data:
            return data
        key = attributes[0]
        condition = params.get("condition", {})
        op = condition.get("op", "==")
        value = condition.get("value")
        if value is None:
            return data

        op_map = {
            ">":  lambda x, v: x > v,
            "<":  lambda x, v: x < v,
            ">=": lambda x, v: x >= v,
            "<=": lambda x, v: x <= v,
            "==": lambda x, v: x == v,
            "!=": lambda x, v: x != v,
        }
        cmp = op_map.get(op)
        if cmp is None:
            return data
        return [row for row in data if cmp(row.get(key, 0), value)]

    # ------------------------------------------------------------------ #
    #  去重                                                                 #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _dedup(data: list, attributes: list) -> list:
        if not attributes or not data:
            return data
        seen: set = set()
        result = []
        for row in data:
            key = tuple(row.get(a) for a in attributes)
            if key not in seen:
                seen.add(key)
                result.append(row)
        return result

    # ------------------------------------------------------------------ #
    #  分页                                                                 #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _paginate(data: list, params: dict) -> dict:
        page = int(params.get("page", 1))
        page_size = int(params.get("page_size", 10))
        total = len(data)
        start = (page - 1) * page_size
        end = start + page_size
        return {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size,
            "items": data[start:end],
        }

    # ------------------------------------------------------------------ #
    #  聚合（sum / max / min / avg）                                        #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _aggregate(data: list, attributes: list, agg: str) -> dict:
        if not attributes or not data:
            return {}
        result: dict = {}
        for key in attributes:
            nums = [row[key] for row in data
                    if key in row and isinstance(row[key], (int, float))]
            if not nums:
                result[key] = None
                continue
            if agg == "sum":
                result[key] = sum(nums)
            elif agg == "max":
                result[key] = max(nums)
            elif agg == "min":
                result[key] = min(nums)
            elif agg == "avg":
                result[key] = round(sum(nums) / len(nums), 4)
        return result

    # ------------------------------------------------------------------ #
    #  分组                                                                 #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _group(data: list, attributes: list) -> dict:
        if not attributes or not data:
            return {}
        key = attributes[0]
        groups: dict = {}
        for row in data:
            label = str(row.get(key, "unknown"))
            groups.setdefault(label, []).append(row)
        return groups

    # ------------------------------------------------------------------ #
    #  区间分段                                                             #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _range_segment(data: list, attributes: list, params: dict) -> dict:
        """
        params.ranges = [[lo1, hi1], [lo2, hi2], ...]  每段为左闭右开区间 [lo, hi)
        """
        if not attributes or not data:
            return {}
        key = attributes[0]
        ranges = params.get("ranges", [])
        if not ranges:
            return {"error": "缺少 ranges 参数，格式示例：[[0,1000],[1000,5000]]"}
        result: dict = {}
        for seg in ranges:
            lo, hi = seg[0], seg[1]
            label = f"[{lo}, {hi})"
            result[label] = [row for row in data
                             if lo <= (row.get(key) or 0) < hi]
        return result

    # ------------------------------------------------------------------ #
    #  加减运算                                                             #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _arithmetic(data: list, attributes: list, op: str) -> list:
        """
        对 attributes[0] 和 attributes[1] 做加/减，结果写入新字段。
        """
        if len(attributes) < 2 or not data:
            return data
        fa, fb = attributes[0], attributes[1]
        result_key = f"{fa}_{'plus' if op == 'add' else 'minus'}_{fb}"
        result = []
        for row in data:
            new_row = dict(row)
            a = row.get(fa) or 0
            b = row.get(fb) or 0
            new_row[result_key] = (a + b) if op == "add" else (a - b)
            result.append(new_row)
        return result
