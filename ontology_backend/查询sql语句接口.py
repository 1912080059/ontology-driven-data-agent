from fastapi import APIRouter, Body
import pymysql
from typing import Dict, Any

from db_config import get_db_config
from core.runtime.sql_safety import assert_select_only

# 初始化路由
router = APIRouter()


# ===================== 执行 SQL 查询 =====================
def execute_sql(sql: str) -> Dict[str, Any]:
    try:
        # 最终数据库边界必须自行保证只读，不能依赖工具 schema 或提示词。
        sql = assert_select_only(sql)
        # 连接 MySQL
        conn = pymysql.connect(charset="utf8mb4", **get_db_config())
        cursor = conn.cursor(pymysql.cursors.DictCursor)  # 返回字典格式（字段名:值）

        # 执行查询
        cursor.execute(sql)
        data = cursor.fetchall()

        # 关闭连接
        cursor.close()
        conn.close()

        return {
            "success": True,
            "sql": sql,
            "count": len(data),
            "data": data
        }

    except Exception as e:
        return {
            "success": False,
            "sql": sql,
            "error": str(e)
        }


# ===================== 对外接口：只接收 SQL，执行并返回 =====================
@router.post("/execute-sql")
def run_sql(sql: str = Body(..., embed=True)):
    return execute_sql(sql)
