"""取数工具：把 SQL 编译与执行合并为一次工具调用。

拆成 generate_sql + execute_sql 两步时，LLM 每次取数都要多消耗一轮
请求（多背一次全量上下文），而中间那条 SQL 文本对模型并无决策价值。
"""
from skills.execute_sql.execute_sql import ExecuteSqlSkill
from skills.generate_sql.generate_sql import GenerateSqlSkill
from core.runtime.sql_safety import assert_select_only


class QueryDataSkill:
    """按语义路径编译只读 SQL 并直接执行，返回业务数据。"""

    @classmethod
    def run(cls, req_data: dict):
        req_data = req_data or {}
        # 计划缓存短路时 SQL 已定，跳过编译直接执行
        cached_sql = str(req_data.get("sql") or "").strip()
        if cached_sql:
            return cls._execute(assert_select_only(cached_sql), None)

        compiled = GenerateSqlSkill.run(req_data)

        if not isinstance(compiled, dict):
            raise ValueError(f"SQL 编译返回异常结构：{compiled!r}")
        if compiled.get("code") not in (None, 200):
            raise ValueError(
                f"SQL 编译失败：{compiled.get('error') or compiled}"
            )
        sql = str(compiled.get("sql") or "").strip()
        if not sql:
            raise ValueError(f"SQL 编译未返回语句：{compiled}")

        return cls._execute(assert_select_only(sql), compiled.get("pushdown"))

    @staticmethod
    def _execute(sql: str, pushdown):
        result = ExecuteSqlSkill.run(sql)
        if isinstance(result, dict):
            enriched = {**result, "sql": sql}
            if pushdown:
                enriched["pushdown"] = pushdown
            return enriched
        return {"data": result, "sql": sql}
