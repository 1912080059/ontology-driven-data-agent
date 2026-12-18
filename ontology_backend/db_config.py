# -*- coding: utf-8 -*-
"""本体后端 MySQL 连接配置：全部来自环境变量，禁止硬编码密码。

环境变量：
  ONTOLOGY_DB_HOST     默认 127.0.0.1
  ONTOLOGY_DB_PORT     默认 3306
  ONTOLOGY_DB_USER     默认 root
  ONTOLOGY_DB_PASSWORD 必填（无默认值）
  ONTOLOGY_DB_NAME     默认 yuyi
"""
import os
import pathlib

_ENV_LOADED = False


def _load_root_env() -> None:
    """尝试加载项目根目录的 .env（仅填充未设置的变量），失败静默。"""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    # db_config.py 位于 ontology_backend/ 下，项目根 .env 在上一级（parents[1]）
    env_path = pathlib.Path(__file__).resolve().parents[1] / ".env"
    if not env_path.is_file():
        return
    try:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


def get_db_config() -> dict:
    _load_root_env()
    password = os.getenv("ONTOLOGY_DB_PASSWORD", "")
    if not password:
        raise RuntimeError(
            "缺少环境变量 ONTOLOGY_DB_PASSWORD：请在 .env 或系统环境中配置 MySQL 密码，"
            "不要将密码写入源码。"
        )
    return {
        "host": os.getenv("ONTOLOGY_DB_HOST", "127.0.0.1"),
        "port": int(os.getenv("ONTOLOGY_DB_PORT", "3306")),
        "user": os.getenv("ONTOLOGY_DB_USER", "root"),
        "password": password,
        "database": os.getenv("ONTOLOGY_DB_NAME", "yuyi"),
    }
