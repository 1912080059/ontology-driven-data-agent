import requests

from config.backend_config import build_url, get_backend_headers

class SemanticRetrievalSkill:
    """实体语义链路检索技能"""
    BASE_URL = build_url("/semantic-retrieval")

    @classmethod
    def run(cls, entities: list):
        """
        执行语义检索
        :param entities: 实体名称列表
        :return: 实体关联链路图谱数据
        """
        payload = {
            "entities": entities
        }
        resp = requests.post(cls.BASE_URL, json=payload, headers=get_backend_headers(), timeout=15)
        resp.raise_for_status()
        return resp.json()


if __name__ == "__main__":
    # 本地测试
    res = SemanticRetrievalSkill.run(["用户", "订单"])
    print(res)
