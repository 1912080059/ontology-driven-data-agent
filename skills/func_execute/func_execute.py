import requests

from config.backend_config import build_url, get_backend_headers


class FuncExecuteSkill:
    """业务通知触发技能：将 LLM 判断符合 query_action 规则的动作通知 POST 到业务接口"""

    BASE_URL = build_url("/executeAction")

    @classmethod
    def run(cls, params: dict) -> dict:
        """
        :param params: {"action_id": "行动的id",  "行动类名称", "FuncParams": {...}}
        :return: 业务接口返回结果
        """
        payload = {
            "action_id": params.get("action_id", ""),
            "FuncParams": params.get("FuncParams") or {},
        }
        # 选填透传（harden-write-path）：前置校验与请求标识
        if params.get("precondition"):
            payload["precondition"] = params["precondition"]
        if params.get("request_id"):
            payload["request_id"] = params["request_id"]
        resp = requests.post(cls.BASE_URL, json=payload, headers=get_backend_headers(), timeout=15)
        # 不用 raise_for_status，让 LLM 读到完整响应以便调整策略
        try:
            body = resp.json()
        except Exception:
            body = {"raw_text": resp.text[:500]}
        if not resp.ok:
            return {
                "success": False,
                "http_status": resp.status_code,
                "error": f"{resp.status_code} {resp.reason}",
                "response_body": body,
            }
        return body


if __name__ == "__main__":
    res = FuncExecuteSkill.run({"action_id": "insertDataBase",  "FuncParams": {"table": "用户表", "data": {"user_id": 123, "name": "张三"}}})
    print(res)
