import requests

from config.backend_config import build_url, get_backend_headers


class AddActionSkill:
    """注册新的业务动作规则。"""

    BASE_URL = build_url("/registerAction")

    @classmethod
    def run(cls, params: dict) -> dict:
        payload: dict = {
            "name": params.get("name", ""),
            "action_type": params.get("action_type", ""),
            "object_type_id": params.get("object_type_id", ""),
        }
        if params.get("parameters"):
            payload["parameters"] = params["parameters"]
        if params.get("submissionCriteria"):
            payload["submissionCriteria"] = params["submissionCriteria"]

        resp = requests.post(cls.BASE_URL, json=payload, headers=get_backend_headers(), timeout=15)
        if not resp.ok:
            return {
                "success": False,
                "error": f"{resp.status_code} {resp.reason}: {resp.text[:500]}",
            }
        return resp.json()
