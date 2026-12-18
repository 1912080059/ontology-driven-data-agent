from typing import Any

import requests

from config.backend_config import build_url, get_backend_headers


class ListEntitiesSkill:
    """动态获取本体实体列表。"""

    BASE_URL = build_url("/objectTypes")

    @classmethod
    def run(cls, params: dict | None = None) -> dict:
        params = params or {}
        url = str(params.get("url") or cls.BASE_URL)
        resp = requests.get(url, headers=get_backend_headers(), timeout=int(params.get("timeout", 5)))
        resp.raise_for_status()
        data: Any = resp.json()
        return {"source": "api", "url": url, "data": data}
