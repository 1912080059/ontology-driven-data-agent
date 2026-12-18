# -*- coding: utf-8 -*-
"""按接口路径注入故障（5xx / 超时延迟），用于故障注入实验。

用法：
  1. 环境变量预设：FAULT_INJECT="/execute-sql:500,/queryAction:timeout"
  2. 运行时动态配置：
     POST /_fault  {"rules": {"/execute-sql": "500", "/semantic-retrieval": "timeout:20"}}
     POST /_fault  {"rules": {}}          # 清空
     GET  /_fault                          # 查看当前规则

规则格式：
  "500" / "502" / "503"   → 返回对应状态码
  "timeout" / "timeout:N" → 延迟 N 秒后正常处理（默认 30，用于触发调用方 timeout=15）
"""
import asyncio
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

_rules: dict[str, str] = {}


def _parse_env_rules() -> None:
    raw = os.getenv("FAULT_INJECT", "").strip()
    if not raw:
        return
    for item in raw.split(","):
        if ":" not in item:
            continue
        path, _, rule = item.strip().partition(":")
        if path:
            _rules[path] = rule


def install_fault_injection(app: FastAPI) -> None:
    _parse_env_rules()

    @app.get("/_fault")
    def get_rules():
        return {"rules": dict(_rules)}

    @app.post("/_fault")
    async def set_rules(payload: dict):
        rules = payload.get("rules")
        if not isinstance(rules, dict):
            return JSONResponse(status_code=400, content={"error": "rules 必须是 dict"})
        _rules.clear()
        _rules.update({str(k): str(v) for k, v in rules.items()})
        return {"rules": dict(_rules)}

    @app.middleware("http")
    async def fault_middleware(request: Request, call_next):
        rule = _rules.get(request.url.path)
        if rule:
            if rule.startswith("timeout"):
                _, _, seconds = rule.partition(":")
                delay = float(seconds) if seconds else 30.0
                await asyncio.sleep(delay)
            elif rule.isdigit():
                return JSONResponse(
                    status_code=int(rule),
                    content={"error": f"fault injection: {rule}", "path": request.url.path},
                )
        return await call_next(request)
