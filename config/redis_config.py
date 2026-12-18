"""Redis 连接工厂。

读取 config/redis.yaml，创建 redis.Redis 实例。
连接失败时记录警告并返回 None，调用方可优雅降级为纯内存模式。
"""
from __future__ import annotations

import os
import pathlib
from typing import Any

import yaml

from config.llm_config import load_env_file

load_env_file()

_CONFIG_FILE = pathlib.Path(__file__).parent / "redis.yaml"

_DEFAULT: dict[str, Any] = {
    "enabled": True,
    "host": "localhost",
    "port": 6379,
    "db": 0,
    "password": None,
    "socket_connect_timeout": 2,
    "decode_responses": True,
    "session_ttl": 86400,
}


def get_redis_config() -> dict[str, Any]:
    """读取 redis.yaml，并用 .env/环境变量覆盖。"""
    load_env_file()
    try:
        with open(_CONFIG_FILE, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except FileNotFoundError:
        cfg = {}
    result = {**_DEFAULT, **cfg}

    env_map = {
        "REDIS_ENABLED": "enabled",
        "REDIS_HOST": "host",
        "REDIS_PORT": "port",
        "REDIS_DB": "db",
        "REDIS_PASSWORD": "password",
        "REDIS_SOCKET_CONNECT_TIMEOUT": "socket_connect_timeout",
        "REDIS_SESSION_TTL": "session_ttl",
    }
    for env_key, cfg_key in env_map.items():
        value = os.getenv(env_key, "").strip()
        if value == "":
            continue
        if cfg_key == "enabled":
            result[cfg_key] = value.lower() in ("1", "true", "yes", "on")
        elif cfg_key in ("port", "db", "session_ttl"):
            result[cfg_key] = int(value)
        elif cfg_key == "socket_connect_timeout":
            result[cfg_key] = float(value)
        else:
            result[cfg_key] = value

    return result


def create_redis_client():
    """
    创建 Redis 客户端并验证连接。

    - enabled=false：直接返回 None
    - 连接超时/拒绝：记录 WARNING 并返回 None（不抛异常）
    """
    cfg = get_redis_config()
    if not cfg.get("enabled", True):
        return None

    try:
        import redis  # type: ignore
    except ImportError:
        from core.observability.logger import setup_logger
        setup_logger("redis").warning(
            "[Redis] Python redis 包未安装，使用纯内存模式。安装: pip install redis"
        )
        return None

    try:
        client = redis.Redis(
            host=cfg["host"],
            port=int(cfg["port"]),
            db=int(cfg["db"]),
            password=cfg.get("password") or None,
            socket_connect_timeout=cfg.get("socket_connect_timeout", 2),
            decode_responses=bool(cfg.get("decode_responses", True)),
            protocol=2,  # 强制 RESP2，兼容 Redis < 6.0（避免 HELLO 3 命令报错）
        )
        client.ping()  # 验证连接是否可用
        return client
    except Exception as exc:
        # 延迟导入避免循环依赖
        from core.observability.logger import setup_logger
        setup_logger("redis").warning(
            f"[Redis] 连接失败，使用纯内存模式: {exc}"
        )
        return None
