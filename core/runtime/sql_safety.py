"""Conservative SELECT-only validation shared by runtime and evaluation."""
from __future__ import annotations

import re

_LINE_COMMENT = re.compile(r"(--|#)[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_STRING_LITERAL = re.compile(r"'(?:''|\\.|[^'])*'|\"(?:\"\"|\\.|[^\"])*\"", re.S)

FORBIDDEN_KEYWORDS = (
    "insert", "update", "delete", "drop", "alter", "create", "truncate",
    "replace", "grant", "revoke", "call", "load", "handler", "lock",
    "rename", "commit", "rollback", "prepare", "execute", "outfile", "dumpfile",
)


class NotSelectOnly(ValueError):
    """The statement is not a single supported read-only query."""


def assert_select_only(sql: str) -> str:
    """Return a single SELECT/WITH SQL statement or raise before opening a DB connection."""
    raw = str(sql or "").strip()
    if not raw:
        raise NotSelectOnly("SQL 为空")
    stripped = _STRING_LITERAL.sub("''", _LINE_COMMENT.sub(" ", _BLOCK_COMMENT.sub(" ", raw)))
    stripped = stripped.strip().rstrip(";").strip()
    if not stripped:
        raise NotSelectOnly("SQL 去除注释后为空")
    if ";" in stripped:
        raise NotSelectOnly("SQL 含多条语句")
    head = stripped.lstrip("( \t\r\n").lower()
    if not (head.startswith("select") or head.startswith("with")):
        raise NotSelectOnly("SQL 不是 SELECT/WITH 查询")
    words = set(re.findall(r"[a-z_]+", stripped.lower()))
    hit = sorted(words & set(FORBIDDEN_KEYWORDS))
    if hit:
        raise NotSelectOnly(f"SQL 含非查询关键字：{hit}")
    return raw.rstrip(";").strip()
