"""
后端本体接口地址配置。

读取环境变量 BACKEND_BASE_URL，提供统一的后端接口基地址。
各 Skill 的 BASE_URL 统一从此获取，避免硬编码。
"""
import os

from config.llm_config import load_env_file

load_env_file()

_DEFAULT_BASE_URL = "http://127.0.0.1:8000/ontology"


def get_backend_base_url() -> str:
    load_env_file()
    return os.getenv("BACKEND_BASE_URL", _DEFAULT_BASE_URL).rstrip("/")


def build_url(path: str) -> str:
    """拼接完整的后端接口 URL，如 build_url('/registerAction') → 'http://.../registerAction'"""
    return f"{get_backend_base_url()}{path}"


def get_backend_headers() -> dict[str, str]:
    """本体后端也受服务端密钥保护；内部 skill 显式携带凭据。"""
    load_env_file()
    key = os.getenv("ONTOLOGY_API_KEY") or os.getenv("AGENT_API_KEY", "demo-key")
    return {"X-API-Key": key}
