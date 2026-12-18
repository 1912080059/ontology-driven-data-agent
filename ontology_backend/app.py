"""
统一服务入口：合并所有接口到单一端口
路由：
  POST /execute-sql         - 执行SQL查询
  POST /queryAction         - 根据对象类查询行动类
  POST /generate-sql        - 生成SQL语句
  POST /semantic-retrieval  - 语义检索链路
  POST /executeAction       - 执行action
"""

import sys
import os

# 将当前目录加入模块搜索路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config.llm_config import load_env_file
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

load_env_file()

# 导入各模块的路由
from 查询sql语句接口 import router as sql_router
from 根据对象类查询行动类接口 import router as action_query_router
from 生成sql import router as gen_sql_router
from 语义检索链路接口 import router as semantic_router
from 执行action import router as execute_action_router
from 注册action import router as register_action_router
from fault_injection import install_fault_injection

# ===================== 统一 FastAPI 实例 =====================
app = FastAPI(title="本体Agent统一服务", version="2.0")
ONTOLOGY_API_KEY = os.getenv("ONTOLOGY_API_KEY") or os.getenv("AGENT_API_KEY", "demo-key")


@app.middleware("http")
async def ontology_api_key_guard(request: Request, call_next):
    """本体接口包含真实写能力，独立启动或挂载时都必须认证。"""
    if request.headers.get("X-API-Key", "") != ONTOLOGY_API_KEY:
        return JSONResponse(
            {"error": "unauthorized", "detail": "本体接口需要有效的 X-API-Key"},
            status_code=401,
        )
    return await call_next(request)

# 故障注入（默认无规则，零影响；实验时经 FAULT_INJECT 或 /_fault 启用）
install_fault_injection(app)

# 注册所有路由
app.include_router(sql_router)
app.include_router(action_query_router)
app.include_router(gen_sql_router)
app.include_router(semantic_router)
app.include_router(execute_action_router)
app.include_router(register_action_router)

# ===================== 启动 =====================
if __name__ == "__main__":
    import uvicorn
    host = os.getenv("ONTOLOGY_SERVICE_HOST", "127.0.0.1")
    port = int(os.getenv("ONTOLOGY_SERVICE_PORT", "8080"))
    uvicorn.run(app, host=host, port=port)
