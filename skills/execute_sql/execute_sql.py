import requests

from config.backend_config import build_url, get_backend_headers
from core.runtime.sql_safety import assert_select_only

class ExecuteSqlSkill:
    """SQL语句执行查询技能"""
    BASE_URL = build_url("/execute-sql")

    @classmethod
    def run(cls, sql: str):
        """
        执行SQL并返回业务结果
        :param sql: 合法SQL查询语句
        :return: 图谱查询结构化结果
        """
        sql = assert_select_only(sql)
        payload = {"sql": sql}
        resp = requests.post(cls.BASE_URL, json=payload, headers=get_backend_headers(), timeout=15)
        resp.raise_for_status()
        return resp.json()


if __name__ == "__main__":
    sql = "MATCH (u:用户)-[:下单]->(o:订单) RETURN o.order_id"
    res = ExecuteSqlSkill.run(sql)
    print(res)
