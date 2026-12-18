"""会话持久化存储 —— 基于 Redis。

Key 规则（所有 key 统一设置 TTL）：
  session:messages:{session_id}  →  JSON list（消息历史）
  session:summary:{session_id}   →  string（记忆摘要）
  session:meta:{session_id}      →  JSON dict（title / created_at / message_count）

redis_client 为 None 时不进行 I/O；save 显式返回 memory_only 回执。
"""
from __future__ import annotations

import json
from typing import Any, Literal, TypedDict

from core.observability.logger import setup_logger

logger = setup_logger("session_store")

_PREFIX = "session"
MESSAGE_COUNT_VERSION = 1


class SaveReceipt(TypedDict):
    """saved 仅代表 Redis 接受本次写入，不承诺磁盘持久性或业务恰好一次。"""

    status: Literal["saved", "memory_only", "unconfirmed"]
    reason: str


def visible_session_messages(messages: list[dict]) -> list[dict]:
    """列表计数、保存元信息和详情统一使用的 UI 投影。"""
    visible: list[dict] = []
    for index, message in enumerate(messages):
        if message.get("name") in {"conversation_memory", "tool_evidence_memory", "tool_history_summary", "read_task_context"}:
            continue
        role = message.get("role")
        content = message.get("content")
        if role not in {"user", "assistant"} or not isinstance(content, str):
            continue
        if role == "user":
            if content.startswith("[实时反思教训]"):
                continue
            content = content.split("\n\n[历史经验参考]", 1)[0]
        if not content.strip():
            continue
        visible.append({
            "id": f"session-{index}", "role": role, "content": content,
            "steps": [], "status": "complete",
            **({"queryResults": message["_query_results"]} if message.get("_query_results") else {}),
        })
    return visible


def strip_legacy_experience(messages: list[dict]) -> list[dict]:
    """Remove old per-turn experience suffixes when restoring persisted history."""
    cleaned = []
    for message in messages:
        content = message.get("content")
        if message.get("role") == "user" and not message.get("name") and isinstance(content, str):
            content = content.split("\n\n[历史经验参考]", 1)[0]
            cleaned.append({**message, "content": content})
        else:
            cleaned.append(message)
    return cleaned


class SessionStore:
    """Redis 会话持久化层。redis_client=None 时退化为纯内存空操作。"""

    def __init__(self, redis_client: Any | None = None, ttl: int = 86400) -> None:
        self._r = redis_client
        self._ttl = ttl

    @property
    def available(self) -> bool:
        """仅表示已配置客户端，不是实时连通性检测。"""
        return self._r is not None

    # ── 写入 ────────────────────────────────────────────────────────────

    def save(
        self,
        session_id: str,
        messages: list[dict],
        summary: str,
        meta: dict,
    ) -> SaveReceipt:
        """写入三条 key 并返回回执；execute 后失败无法排除已写入，绝不重放业务。"""
        if self._r is None:
            return {"status": "memory_only", "reason": "redis_disabled"}
        dispatched = False
        try:
            metadata = {
                **meta,
                "message_count": len(visible_session_messages(messages)),
                "message_count_version": MESSAGE_COUNT_VERSION,
            }
            raw_messages = json.dumps(messages, ensure_ascii=False)
            raw_meta = json.dumps(metadata, ensure_ascii=False)
            pipe = self._r.pipeline()
            pipe.set(
                f"{_PREFIX}:messages:{session_id}",
                raw_messages,
                ex=self._ttl,
            )
            pipe.set(
                f"{_PREFIX}:summary:{session_id}",
                summary,
                ex=self._ttl,
            )
            pipe.set(
                f"{_PREFIX}:meta:{session_id}",
                raw_meta,
                ex=self._ttl,
            )
            dispatched = True
            results = pipe.execute()
            if not isinstance(results, (list, tuple)) or len(results) != 3 or not all(
                result is True for result in results
            ):
                return {"status": "unconfirmed", "reason": "invalid_redis_receipt"}
            logger.info(
                f"[SessionStore] 保存 {session_id[:8]}… "
                f"({len(messages)} 条消息, TTL={self._ttl}s)"
            )
            return {"status": "saved", "reason": "redis_accepted"}
        except Exception as exc:
            logger.warning(f"[SessionStore] 保存失败 {session_id[:8]}…: {exc}")
            return {
                "status": "unconfirmed" if dispatched else "memory_only",
                "reason": "redis_receipt_unconfirmed" if dispatched else "save_not_dispatched",
            }

    # ── 读取 ────────────────────────────────────────────────────────────

    def load(self, session_id: str) -> dict | None:
        """
        从 Redis 恢复会话。

        返回 {"messages": [...], "summary": "...", "meta": {...}}，
        不存在时返回 None。
        """
        if not self._r:
            return None
        try:
            pipe = self._r.pipeline()
            pipe.get(f"{_PREFIX}:messages:{session_id}")
            pipe.get(f"{_PREFIX}:summary:{session_id}")
            pipe.get(f"{_PREFIX}:meta:{session_id}")
            raw_msgs, raw_summary, raw_meta = pipe.execute()

            if raw_msgs is None:
                return None

            messages = json.loads(raw_msgs)
            summary = raw_summary or ""
            meta = json.loads(raw_meta) if raw_meta else {}

            logger.info(
                f"[SessionStore] 恢复 {session_id[:8]}… ({len(messages)} 条消息)"
            )
            return {"messages": messages, "summary": summary, "meta": meta}
        except Exception as exc:
            logger.warning(f"[SessionStore] 读取失败 {session_id[:8]}…: {exc}")
            return None

    # ── 删除 ────────────────────────────────────────────────────────────

    def delete(self, session_id: str) -> None:
        """同时删除三条 key。"""
        if not self._r:
            return
        try:
            self._r.delete(
                f"{_PREFIX}:messages:{session_id}",
                f"{_PREFIX}:summary:{session_id}",
                f"{_PREFIX}:meta:{session_id}",
            )
            logger.info(f"[SessionStore] 删除 {session_id[:8]}…")
        except Exception as exc:
            logger.warning(f"[SessionStore] 删除失败 {session_id[:8]}…: {exc}")

    # ── 枚举 ────────────────────────────────────────────────────────────

    def list_all(self) -> list[dict]:
        """
        用 SCAN 枚举 Redis 中全部会话元信息。
        返回 [{"session_id": ..., "title": ..., "created_at": ..., "message_count": ...}, ...]
        """
        if not self._r:
            return []
        try:
            results = []
            cursor = 0
            while True:
                cursor, keys = self._r.scan(
                    cursor, match=f"{_PREFIX}:meta:*", count=100
                )
                for key in keys:
                    raw = self._r.get(key)
                    if raw:
                        meta = json.loads(raw)
                        # 旧 count 包含内部消息，不能作为可见数量使用。
                        # 不为列表逐条加载消息/回填全库；详情读取时实时投影，下次保存升级。
                        if meta.get("message_count_version") != MESSAGE_COUNT_VERSION:
                            meta["message_count"] = None
                        sid = key.split(f"{_PREFIX}:meta:", 1)[-1]
                        results.append({"session_id": sid, **meta})
                if cursor == 0:
                    break
            return results
        except Exception as exc:
            logger.warning(f"[SessionStore] 枚举失败: {exc}")
            return []

    # ── 刷新 TTL ────────────────────────────────────────────────────────

    def refresh_ttl(self, session_id: str) -> None:
        """每次对话时续期 TTL，保持活跃会话不过期。"""
        if not self._r:
            return
        try:
            pipe = self._r.pipeline()
            for key in (
                f"{_PREFIX}:messages:{session_id}",
                f"{_PREFIX}:summary:{session_id}",
                f"{_PREFIX}:meta:{session_id}",
            ):
                pipe.expire(key, self._ttl)
            pipe.execute()
        except Exception as exc:
            logger.warning(f"[SessionStore] TTL 刷新失败 {session_id[:8]}…: {exc}")
