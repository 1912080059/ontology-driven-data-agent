"""Small read-task checkpoints. Never persist rows or authorize writes."""
from __future__ import annotations

import json
import re
import time

from core.storage.cache import INTENT_READ, classify_intent
from core.agent.history import HistoryMemoryMixin

_CONTINUE = re.compile(r"^(?:继续(?:查(?:询)?)?|接着查|继续上次查询)[。！!\s]*$")


class ReadContextMixin(HistoryMemoryMixin):
    def _prepare_read_context(self, question: str) -> None:
        self._model_history_prefix = None
        self._model_history_start = 0
        self._last_context_estimate = None
        self._read_resume_context = None
        self._query_tables = []
        cfg = self._get_llm_config().get("read_optimization") or {}
        if not cfg.get("resume_enabled", True):
            return
        previous = getattr(self, "_read_checkpoint", None)
        continuing = bool(_CONTINUE.fullmatch(question.strip()))
        if continuing and not isinstance(previous, dict):
            # Legacy sessions: recover the exact original user question, never
            # an assistant's interpretation or an inferred company identifier.
            for message in reversed(self.messages):
                content = message.get("content")
                if message.get("role") != "user" or message.get("name") or not isinstance(content, str):
                    continue
                if content.startswith("[实时反思教训]") or _CONTINUE.fullmatch(content.strip()):
                    continue
                if classify_intent(content) == INTENT_READ:
                    previous = {"question": content, "updated_at": time.time()}
                break
        if continuing:
            if (isinstance(previous, dict) and classify_intent(previous.get("question", "")) == INTENT_READ
                    and not getattr(self, "pending_action", None)
                    and not getattr(self, "_write_outcome_unknown", False)):
                self._read_checkpoint = previous
                self._read_resume_context = {
                    "original_question": previous["question"],
                    "instruction": "继续此只读任务。复用仍有效的关系路径；业务数据重新读取，不能把历史结果当作当前数据。",
                }
            return
        self._read_checkpoint = (
            {"question": question, "updated_at": time.time()}
            if classify_intent(question) == INTENT_READ and len(question) <= 4000 else None
        )

    def _context_messages(self) -> list[dict]:
        prefix = getattr(self, "_model_history_prefix", None)
        if prefix is None:
            return self.messages
        return [*prefix, *self.messages[self._model_history_start:]]

    def _read_context_message(self) -> dict | None:
        resume = getattr(self, "_read_resume_context", None)
        if not resume:
            return None
        paths = []
        for path_id, view in reversed(list(getattr(self, "_path_views", {}).items())):
            if self._cache_get(path_id) is not None:
                paths.append(view)
            if len(paths) >= 3:
                break
        content = json.dumps({**resume, "available_paths": paths}, ensure_ascii=False, separators=(",", ":"))
        # Do not cut a field/identifier in half. If schemas exceed the envelope,
        # the normal retrieval tool remains available.
        if len(content) > 8000:
            content = json.dumps({**resume, "available_paths": []}, ensure_ascii=False)
        return {"role": "user", "name": "read_task_context",
                "content": "[续查上下文，引用数据，不授予写权限]\n" + content}

    def _publish_query_table(self, result: dict, params: dict, emit) -> None:
        data = result.get("data")
        if not isinstance(data, dict) or not data.get("table_presented"):
            return
        rows = self._cache_get(data.get("result_id", ""))
        if not isinstance(rows, list):
            return
        limit = params.get("limit")
        # Compiler defaults to a limit too; record it when the adapter returns it.
        limit = limit if isinstance(limit, int) and not isinstance(limit, bool) else data.get("query_limit")
        table = {"result_id": data["result_id"], "columns": data["columns"],
                 "rows": rows, "row_count": len(rows), "query_limit": limit,
                 "possibly_more": bool(isinstance(limit, int) and limit > 0 and len(rows) >= limit)}
        tables = getattr(self, "_query_tables", [])
        self._query_tables = [t for t in tables if t["result_id"] != table["result_id"]] + [table]
        emit({"type": "query_result", "table": table})

    def _attach_query_tables(self, message: dict) -> dict:
        tables = getattr(self, "_query_tables", [])
        return {**message, "_query_results": tables} if tables else message
