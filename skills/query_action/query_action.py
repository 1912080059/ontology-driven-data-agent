import requests

from config.backend_config import build_url, get_backend_headers


class QueryActionSkill:
    """查询动作规则技能：根据本次查询涉及的实体，检索可能触发的业务规则（Action）"""

    BASE_URL = build_url("/queryAction")

    @classmethod
    def run(cls, entities: list, action_type: str = "") -> dict:
        """
        :param entities: 本次查询链路涉及的本体实体名称列表，如 ["用户", "订单"]
        :param action_type: 动作类型 add/update/delete/read
        :return: 包含 message 和 data 的规则列表
        """
        payload = {"entities": entities}
        if action_type:
            payload["action_type"] = action_type
        resp = requests.post(cls.BASE_URL, json=payload, headers=get_backend_headers(), timeout=15)
        resp.raise_for_status()
        return resp.json()


if __name__ == "__main__":
    res = QueryActionSkill.run(["用户", "订单"])
    print(res)
