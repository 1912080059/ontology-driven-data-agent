# -*- coding: utf-8 -*-
"""LLM 录制回放层。

通过环境变量 LLM_MODE 控制：
  live   （默认）直接透传真实 LLM 调用
  record 透传调用，并把（请求指纹 → 响应、延迟）持久化到 JSONL
  replay 不调真实 API，按指纹查找录制响应，并模拟录制时的延迟返回

相关环境变量：
  LLM_RECORDING_PATH 录制文件路径，默认 eval/recordings/llm_recordings.jsonl
  LLM_REPLAY_MISS    replay 未命中策略：error（默认，抛异常）| live（降级真实调用）

覆盖两类调用：chat.completions.create（含流式）与 embeddings.create。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from core.observability.logger import setup_logger

logger = setup_logger("llm_recorder")

_DEFAULT_PATH = Path(__file__).resolve().parents[2] / "eval" / "recordings" / "llm_recordings.jsonl"
_write_lock = threading.Lock()
_replay_cache: dict[str, dict] | None = None
_replay_cache_path: str | None = None


def get_llm_mode() -> str:
    mode = os.getenv("LLM_MODE", "live").strip().lower()
    return mode if mode in ("live", "record", "replay") else "live"


def _recording_path() -> Path:
    raw = os.getenv("LLM_RECORDING_PATH", "").strip()
    return Path(raw) if raw else _DEFAULT_PATH


def _fingerprint(payload: dict) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_replay_cache() -> dict[str, dict]:
    global _replay_cache, _replay_cache_path
    path = _recording_path()
    if _replay_cache is not None and _replay_cache_path == str(path):
        return _replay_cache
    cache: dict[str, dict] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    cache[rec["fingerprint"]] = rec
                except (json.JSONDecodeError, KeyError):
                    continue
    _replay_cache = cache
    _replay_cache_path = str(path)
    logger.info("[llm_replay] 已加载录制 %d 条：%s", len(cache), path)
    return cache


def _write_record(record: dict) -> None:
    path = _recording_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _write_lock:
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def _serialize_response(response: Any) -> dict:
    """将 LLM 响应对象序列化为可 JSON 化的 dict。"""
    if isinstance(response, dict):
        return response
    dump = getattr(response, "model_dump", None)
    if callable(dump):
        try:
            return dump(mode="json")
        except TypeError:
            return dump()
    # 兜底：手工提取（兼容 _AnthropicAdapter 的伪响应对象）
    result: dict = {"choices": []}
    for choice in getattr(response, "choices", []) or []:
        msg = getattr(choice, "message", None)
        tool_calls = []
        for tc in getattr(msg, "tool_calls", None) or []:
            fn = getattr(tc, "function", None)
            tool_calls.append({
                "id": getattr(tc, "id", ""),
                "type": "function",
                "function": {
                    "name": getattr(fn, "name", ""),
                    "arguments": getattr(fn, "arguments", ""),
                },
            })
        message_data = {
                "role": "assistant",
                "content": getattr(msg, "content", None),
                "tool_calls": tool_calls or None,
        }
        responses_output = getattr(msg, "_responses_output", None)
        if isinstance(responses_output, list):
            message_data["_responses_output"] = responses_output
        result["choices"].append({
            "message": message_data,
            "finish_reason": getattr(choice, "finish_reason", None),
        })
    usage = getattr(response, "usage", None)
    if usage is not None:
        result["usage"] = {
            "prompt_tokens": getattr(usage, "prompt_tokens", 0),
            "completion_tokens": getattr(usage, "completion_tokens", 0),
            "total_tokens": getattr(usage, "total_tokens", 0),
        }
    return result


def _to_ns(value: Any) -> Any:
    """dict/list 递归转 SimpleNamespace，恢复属性访问（tc.function.name 等）。"""
    if isinstance(value, dict):
        return SimpleNamespace(**{k: _to_ns(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_to_ns(item) for item in value]
    return value


class _RecordingStream:
    """record 模式下包装流式响应：透传 chunk 的同时累积内容，结束时落盘。"""

    def __init__(self, inner_iter, fingerprint: str, request_meta: dict, started: float):
        self._inner = inner_iter
        self._fingerprint = fingerprint
        self._meta = request_meta
        self._started = started
        self._content = ""

    def __iter__(self):
        for chunk in self._inner:
            choices = getattr(chunk, "choices", None) or []
            if choices:
                delta = getattr(choices[0], "delta", None)
                text = getattr(delta, "content", None) if delta is not None else None
                if text:
                    self._content += text
            yield chunk
        _write_record({
            "fingerprint": self._fingerprint,
            "kind": "chat_stream",
            "request": self._meta,
            "content": self._content,
            "duration_ms": int((time.time() - self._started) * 1000),
        })


class RecordingClient:
    """代理 LLM 客户端：按 LLM_MODE 对 chat/embeddings 调用做录制或回放。"""

    def __init__(self, inner: Any):
        self._inner = inner
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._chat_create))
        self.embeddings = SimpleNamespace(create=self._embeddings_create)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    # ── chat ──────────────────────────────────────────────────────────
    def _chat_create(self, **kwargs):
        mode = get_llm_mode()
        stream = bool(kwargs.get("stream", False))
        meta = {
            "kind": "chat_stream" if stream else "chat",
            "model": kwargs.get("model"),
            "messages": kwargs.get("messages"),
            "tools": kwargs.get("tools"),
            "tool_choice": kwargs.get("tool_choice"),
            "stream": stream,
        }
        fp = _fingerprint(meta)

        if mode == "replay":
            rec = _load_replay_cache().get(fp)
            if rec is None:
                miss = os.getenv("LLM_REPLAY_MISS", "error").strip().lower()
                logger.warning("[llm_replay] 未命中指纹 %s (model=%s, stream=%s, miss=%s)",
                               fp[:12], meta["model"], stream, miss)
                if miss == "live":
                    return self._inner.chat.completions.create(**kwargs)
                raise RuntimeError(f"LLM replay 未命中录制：fingerprint={fp[:12]} model={meta['model']}")
            time.sleep(max(0, rec.get("duration_ms", 0)) / 1000.0)
            if rec.get("kind") == "chat_stream":
                # 返回非迭代对象，_call_llm_stream 会走非流式提取分支
                return _to_ns({"choices": [{"message": {"content": rec.get("content", "")}}]})
            return _to_ns(rec["response"])

        started = time.time()
        response = self._inner.chat.completions.create(**kwargs)
        if mode == "record":
            if stream and hasattr(response, "__iter__"):
                return _RecordingStream(response, fp, meta, started)
            _write_record({
                "fingerprint": fp,
                "kind": "chat",
                "request": meta,
                "response": _serialize_response(response),
                "duration_ms": int((time.time() - started) * 1000),
            })
        return response

    # ── embeddings ────────────────────────────────────────────────────
    def _embeddings_create(self, **kwargs):
        mode = get_llm_mode()
        meta = {"kind": "embedding", "model": kwargs.get("model"), "input": kwargs.get("input")}
        fp = _fingerprint(meta)

        if mode == "replay":
            rec = _load_replay_cache().get(fp)
            if rec is None:
                miss = os.getenv("LLM_REPLAY_MISS", "error").strip().lower()
                logger.warning("[llm_replay] embedding 未命中指纹 %s (miss=%s)", fp[:12], miss)
                if miss == "live":
                    return self._inner.embeddings.create(**kwargs)
                raise RuntimeError(f"LLM replay 未命中 embedding 录制：fingerprint={fp[:12]}")
            time.sleep(max(0, rec.get("duration_ms", 0)) / 1000.0)
            return _to_ns(rec["response"])

        started = time.time()
        response = self._inner.embeddings.create(**kwargs)
        if mode == "record":
            _write_record({
                "fingerprint": fp,
                "kind": "embedding",
                "request": meta,
                "response": _serialize_response(response),
                "duration_ms": int((time.time() - started) * 1000),
            })
        return response


def wrap_llm_client(client: Any) -> Any:
    """在 record/replay 模式下包装客户端；live 模式原样返回。"""
    if get_llm_mode() == "live":
        return client
    if isinstance(client, RecordingClient):
        return client
    return RecordingClient(client)
