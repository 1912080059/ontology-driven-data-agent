"""FastAPI 服务入口：将 AgentLoop 包装为 SSE 流式接口。

启动方式：
    python api.py

如果直接使用 uvicorn CLI，PowerShell 下不要让 logs/* 被展开成文件路径。
"""

import asyncio
import inspect
import json
import os
import pathlib
import re
import tempfile
import threading
import uuid
from typing import AsyncGenerator, Optional

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from config.llm_config import load_env_file
from core.agent_loop import AgentLoop
from core.runtime.event_buffer import EventBuffer
from core.runtime.exceptions import AgentError
from core.runtime.execution import ExecutionControl, ExecutionStopped
from config.redis_config import create_redis_client, get_redis_config
from core.storage.session_store import (
    MESSAGE_COUNT_VERSION, SessionStore, strip_legacy_experience,
    visible_session_messages as _visible_session_messages,
)

load_env_file()

# ── CORS 白名单 ──────────────────────────────────────────────────────────
_cors_origins_raw = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:5173,http://localhost:8000",
)
CORS_ORIGINS = [o.strip() for o in _cors_origins_raw.split(",") if o.strip()]

# ── API Key ──────────────────────────────────────────────────────────────
AGENT_API_KEY = os.getenv("AGENT_API_KEY", "demo-key")

app = FastAPI(title="本体知识图谱 Agent API", docs_url="/api/docs")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── API Key 认证中间件 ───────────────────────────────────────────────────
@app.middleware("http")
async def api_key_guard(request: Request, call_next):
    path = request.url.path
    # 公开端点（无需认证）
    if path in ("/api/health", "/api/docs", "/openapi.json"):
        return await call_next(request)
    # 静态文件（前端页面）
    if not path.startswith("/api/"):
        return await call_next(request)

    key = request.headers.get("X-API-Key", "")
    if key != AGENT_API_KEY:
        return JSONResponse(
            {"error": "unauthorized", "detail": "请在请求头中提供有效的 X-API-Key"},
            status_code=401,
        )
    return await call_next(request)

# 内存中的会话存储：session_id → AgentLoop
_sessions: dict[str, AgentLoop] = {}#字典，键是session_id，值是AgentLoop实例
_sessions_lock = threading.Lock()#线程锁，保护_sessions字典的并发访问
_session_run_locks: dict[str, threading.Lock] = {}
# 两类锁均按 session 保留到进程退出，删除后重建不得换锁。
_session_init_locks: dict[str, threading.Lock] = {}
_session_leases: dict[str, int] = {}


class _SessionLease:
    """从 chat 建立到 worker 保存结束保护会话；释放幂等。"""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.worker_owned = False
        self.released = False
        with _sessions_lock:
            _session_leases[session_id] = _session_leases.get(session_id, 0) + 1

    def release(self) -> None:
        with _sessions_lock:
            if self.released:
                return
            self.released = True
            remaining = _session_leases[self.session_id] - 1
            if remaining:
                _session_leases[self.session_id] = remaining
            else:
                del _session_leases[self.session_id]


class _SessionStreamingResponse(StreamingResponse):
    """即使发送响应头失败、生成器未启动，也归还尚未交给 worker 的 lease。"""

    def __init__(self, *args, session_lease: _SessionLease, **kwargs):
        super().__init__(*args, **kwargs)
        self.session_lease = session_lease

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            if not self.session_lease.worker_owned:
                self.session_lease.release()

# 仅保存活跃请求；由 worker 在真正退出时清理，而不是在 SSE 断连时清理。
# 单进程 registry，与现有内存 session 的部署边界一致。
_request_controls: dict[str, ExecutionControl] = {}
_request_controls_lock = threading.Lock()


def _remove_request_control(request_id: str, control: ExecutionControl) -> None:
    with _request_controls_lock:
        if _request_controls.get(request_id) is control:
            del _request_controls[request_id]


def _get_session_run_lock(session_id: str) -> threading.Lock:
    with _sessions_lock:
        return _session_run_locks.setdefault(session_id, threading.Lock())


def _agent_error_status(error: AgentError) -> int:
    if error.code.startswith("CONFIG_"):
        return 400
    if error.code in {"LLM_AUTH", "LLM_BAD_REQUEST"}:
        return 400
    if error.code in {"LLM_RATE_LIMIT", "LLM_TIMEOUT", "LLM_MODEL_UNAVAILABLE", "LLM_ALL_FALLBACKS_FAILED"}:
        return 503
    if error.code == "BUDGET_EXCEEDED":
        return 429
    return 500


class ChatRequest(BaseModel):#数据模型：定义前端的发送的数据格式
    message: str
    session_id: Optional[str] = None
    confirm_token: Optional[str] = None  # 确认门控（harden-write-path）
    timeout_seconds: float = Field(default=120, gt=0, le=300)
    max_tool_calls: int = Field(default=24, ge=1, le=64)


async def _event_generator(#让Agent在后台线程运行，把中间过程（思考和调用工具）实时推送给前端
#async def异步函数，不会阻塞其他请求       
    agent: AgentLoop, message: str, session_id: str, request_id: str,
    confirm_token: str = "",
    execution_control: Optional[ExecutionControl] = None,
    session_lease: Optional[_SessionLease] = None,
) -> AsyncGenerator[str, None]:#异步生成器，每次生成一个字符串
    """SSE + 合作式取消；不能中断 in-flight I/O，锁必须保留到 worker 真正退出。"""
    loop = asyncio.get_running_loop()#获取当前事件循环
    control = execution_control if execution_control is not None else ExecutionControl(request_id=request_id)
    q = EventBuffer(loop, on_stop=control.cancel)
    disconnected = threading.Event()
    worker_started = False
    lease = session_lease if session_lease is not None else _SessionLease(session_id)

    def schedule(event: Optional[dict]) -> None:
        if disconnected.is_set():
            return
        if event is None:
            q.finish()
        else:
            q.put(event)

    def emit(event: dict) -> None:#事件回调函数，将事件放入队列
        """Agent 调用这个函数来发送事件"""
        if disconnected.is_set() or event.get("type") in {"session", "done", "session_persistence"}:
            return
        enriched = dict(event)
        enriched.setdefault("request_id", request_id)
        enriched.setdefault("session_id", session_id)
        schedule(enriched)

    def worker() -> None:
        '''在后台线程中运行 Agent 的工作函数'''
        run_lock = None
        acquired = False
        run_started = False
        status = "success"
        try:
            control.checkpoint("queued")
            run_lock = _get_session_run_lock(session_id)
            acquired = run_lock.acquire(blocking=False)
            if not acquired:
                emit({"type": "queued", "message": "当前会话已有请求执行中，已排队"})
                while not acquired:
                    control.checkpoint("queued")
                    acquired = run_lock.acquire(timeout=0.05)
            # 包含等待锁耗时；取消与锁获取竞争时也不能开始执行或保存会话。
            control.checkpoint("before_run")
            parameter = inspect.signature(agent.run).parameters.get("execution_control")
            supports_control = parameter is not None and parameter.kind in {
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            }
            kwargs = {
                "event_callback": emit,
                "request_id": request_id,
                "session_id": session_id,
                "confirm_token": confirm_token,
            }
            if supports_control:
                kwargs["execution_control"] = control
                # 不向旧 FakeAgent 的基线事件序列注入 execution_status。
                control.set_event_callback(emit)
            control.mark_running()
            control.checkpoint("before_run")
            run_started = True
            answer = agent.run(message, **kwargs)
            if control.snapshot().get("status") is None:
                control.checkpoint("after_run")
            emit({"type": "answer", "text": answer,
                  "status": getattr(agent, "last_run_status", "ok")})
        except ExecutionStopped as exc:
            status = exc.status
            emit(exc.to_event())
        except AgentError as exc:
            status = "error"
            emit(exc.to_event())
        except Exception as exc:  # noqa: BLE001
            status = "error"
            emit({"type": "error", "code": "UNKNOWN", "message": str(exc), "detail": {}})
        finally:
            persistence = None
            save_called = False
            try:
                if run_started:
                    # 仍持锁保存，避免下一请求修改 agent 历史；排队取消不访问 agent。
                    meta = {
                        **_session_meta.get(session_id, {}),
                        **agent.runtime_meta(),
                        "message_count": len(_visible_session_messages(agent.messages)),
                        "message_count_version": MESSAGE_COUNT_VERSION,
                    }
                    messages, summary = agent.messages, agent.memory._summary
                    save_called = True
                    receipt = _session_store.save(session_id, messages, summary, meta)
                    # 旧 Store/FakeStore 的 None 不是 Redis 接受证明。
                    persistence = (
                        {"status": receipt["status"], "reason": receipt.get("reason", "unspecified")}
                        if isinstance(receipt, dict) and receipt.get("status") in (
                            "saved", "memory_only", "unconfirmed",
                        ) else {"status": "unconfirmed", "reason": "missing_save_receipt"}
                    )
            except Exception:  # noqa: BLE001
                # 保存状态独立于业务结果，不覆盖答案、termination 或已完成 status。
                persistence = {
                    "status": "unconfirmed" if save_called else "memory_only",
                    "reason": "save_exception" if save_called else "save_not_dispatched",
                }
            finally:
                try:
                    if persistence is not None:
                        schedule({
                            "type": "session_persistence", "request_id": request_id,
                            "session_id": session_id, **persistence, "retryable": False,
                        })
                finally:
                    try:
                        if acquired and run_lock is not None:
                            run_lock.release()
                    finally:
                        try:
                            control.finish(status=status)
                        finally:
                            lease.release()
                            _remove_request_control(request_id, control)
                            schedule(None)

    with _request_controls_lock:
        _request_controls[request_id] = control
    try:
        lease.worker_owned = True
        threading.Thread(target=worker, daemon=True).start()
        worker_started = True

        # 第一帧始终是 session，即使 worker 已排入其他事件。
        yield f"data: {json.dumps({'type': 'session', 'session_id': session_id, 'request_id': request_id}, ensure_ascii=False)}\n\n"

        while True:
            event = await q.get()
            if event is None:
                break
            yield f"data: {event}\n\n"

        # 背压 sentinel 只结束传输，不代表 worker 已退出或写操作已回滚。
        if q.failed:
            return
        yield f"data: {json.dumps({'type': 'done', 'request_id': request_id, 'session_id': session_id}, ensure_ascii=False)}\n\n"
    finally:
        # Starlette 在客户端断连时取消流消费；aclose/CancelledError 也走这里。
        disconnected.set()
        q.close()
        try:
            control.cancel("client_disconnected")
        finally:
            if not worker_started:
                lease.release()
                _remove_request_control(request_id, control)


@app.post("/api/requests/{request_id}/cancel", status_code=202)
def cancel_request(request_id: str):
    with _request_controls_lock:
        control = _request_controls.get(request_id)
    if control is None:
        raise HTTPException(status_code=404, detail="请求不存在或已结束")
    accepted = control.cancel("user_cancelled")
    return {"request_id": request_id, "accepted": accepted, "execution": control.snapshot()}


@app.post("/api/chat")
def chat(req: ChatRequest):
    request_id = f"req_{uuid.uuid4().hex[:12]}"
    session_id = req.session_id or str(uuid.uuid4())
    # 必须在等初始化锁和启动 worker 之前登记，排队请求也禁止删除。
    lease = _SessionLease(session_id)
    with _sessions_lock:
        init_lock = _session_init_locks.setdefault(session_id, threading.Lock())
    try:
        # 等待和所有慢 I/O 均不持全局锁；不同 session 可并行初始化。
        with init_lock:
            with _sessions_lock:
                agent = _sessions.get(session_id)
            if agent is None:
                from datetime import datetime
                agent = AgentLoop()
                meta: dict | None = None
                # 尝试从 Redis 恢复历史会话（服务重启后可续接上下文）
                if _session_store.available:
                    stored = _session_store.load(session_id)
                    if stored and stored.get("messages"):
                        # 保留最新系统提示词，恢复消息历史和记忆摘要
                        agent.messages = agent.messages[:1] + strip_legacy_experience(stored["messages"][1:])
                        agent.memory._summary = stored.get("summary", "")
                        meta = stored.get("meta")
                        agent.load_runtime_meta(meta or {})
                if meta is None:
                    meta = {
                        "title": req.message[:30],
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                    }
                with _sessions_lock:
                    _sessions[session_id] = agent
                    _session_meta[session_id] = meta
            # 每次对话刷新 TTL，活跃会话不过期。
            _session_store.refresh_ttl(session_id)

        return _SessionStreamingResponse(
            _event_generator(agent, req.message, session_id, request_id,
                             confirm_token=req.confirm_token or "",
                             execution_control=ExecutionControl(
                                 request_id=request_id,
                                 timeout_seconds=req.timeout_seconds,
                                 max_tool_calls=req.max_tool_calls,
                             ), session_lease=lease),
            session_lease=lease,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Request-ID": request_id},
        )
    except BaseException as exc:
        lease.release()
        if isinstance(exc, AgentError):
            return JSONResponse(exc.to_event(), status_code=_agent_error_status(exc))
        if isinstance(exc, Exception):
            return JSONResponse(
                {"type": "error", "code": "UNKNOWN", "message": str(exc), "detail": {}},
                status_code=500,
            )
        raise


from config.llm_config import get_llm_config

# ── 配置文件路径 ─────────────────────────────────────────────────────
_CONFIG_DIR = pathlib.Path(__file__).parent / "config"
_LLM_YAML = _CONFIG_DIR / "llm.yaml"
_ENTITIES_FILE = pathlib.Path(__file__).parent / "ontology_backend" / "SupplyChain（供应链）.json"

# ── 会话摘要 ─────────────────────────────────────────────────────────
_session_meta: dict[str, dict] = {}  # session_id → {title, created_at}

# ── Redis 持久化层（无 Redis 时优雅降级为纯内存）────────────────────────
_redis_cfg = get_redis_config()
_session_store = SessionStore(
    redis_client=create_redis_client(),
    ttl=_redis_cfg.get("session_ttl", 86400),
)


def _session_detail(session_id: str) -> dict | None:
    """Return a UI-safe session payload without creating or running an AgentLoop."""
    with _sessions_lock:
        agent = _sessions.get(session_id)
        meta = dict(_session_meta.get(session_id, {}))
    if agent is not None:
        visible = _visible_session_messages(agent.messages)
        return {
            "session_id": session_id,
            "title": meta.get("title", "新对话"),
            "created_at": meta.get("created_at", ""),
            "message_count": len(visible),
            "messages": visible,
            "graph_data": None,
            "source": "memory",
            "persistence": "redis" if _session_store.available else "memory",
        }
    if not _session_store.available:
        return None
    stored = _session_store.load(session_id)
    if not stored:
        return None
    meta = stored.get("meta") or {}
    messages = stored.get("messages") or []
    visible = _visible_session_messages(messages)
    return {
        "session_id": session_id,
        "title": meta.get("title", "新对话"),
        "created_at": meta.get("created_at", ""),
        "message_count": len(visible),
        "messages": visible,
        "graph_data": None,
        "source": "redis",
        "persistence": "redis",
    }


@app.get("/api/session/{session_id}")
def get_session(session_id: str):
    detail = _session_detail(session_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="会话不存在或已不可恢复")
    return detail


@app.delete("/api/session/{session_id}")
def delete_session(session_id: str):
    with _sessions_lock:
        if _session_leases.get(session_id, 0):
            raise HTTPException(status_code=409, detail="会话正在初始化、执行或排队，暂不能删除")
        init_lock = _session_init_locks.setdefault(session_id, threading.Lock())
        # 全局锁内只尝试不等待，避免与持 init_lock 的 chat 形成反向锁等待。
        if not init_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="会话正在删除，请稍后重试")
    try:
        existed = _session_detail(session_id) is not None
        _session_store.delete(session_id)  # 与同 session 的初始化互斥，不持全局锁。
        with _sessions_lock:
            _sessions.pop(session_id, None)
            _session_meta.pop(session_id, None)
        # 不删除 run/init 锁；此后建立的 chat 等待本次删除完成再初始化。
    finally:
        init_lock.release()
    return {"ok": True, "deleted": existed, "message": "已删除会话" if existed else "会话已不存在"}


@app.get("/api/sessions")
def list_sessions():
    """返回所有会话（内存 + Redis 合并，去重，内存实时数据优先）"""
    # Redis 全量列表（包含服务重启前的历史会话）
    redis_map: dict[str, dict] = {
        s["session_id"]: s for s in _session_store.list_all()
    }
    with _sessions_lock:
        sessions = dict(_sessions)
        metadata = {sid: dict(_session_meta.get(sid, {})) for sid in sessions}
    all_ids = set(redis_map) | set(sessions)
    items = []
    for sid in all_ids:
        if sid in sessions:
            meta = metadata[sid]
            items.append({
                "session_id": sid,
                "title": meta.get("title", "新对话"),
                "created_at": meta.get("created_at", ""),
                "message_count": len(_visible_session_messages(sessions[sid].messages)),
                "source": "memory",
                "persistence": "redis" if _session_store.available else "memory",
            })
        elif sid in redis_map:
            rs = redis_map[sid]
            items.append({
                "session_id": sid,
                "title": rs.get("title", "新对话"),
                "created_at": rs.get("created_at", ""),
                "message_count": rs.get("message_count", 0),
                "source": "redis",
                "persistence": "redis",
            })
    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return {"sessions": items, "persistence": "redis" if _session_store.available else "memory"}


# ── LLM 配置管理 API ─────────────────────────────────────────────────

class LLMConfigUpdate(BaseModel):
    provider: str = "openai"
    api_mode: str = "responses"
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout: int = 60
    verify_ssl: bool = True


_EDITABLE_LLM_FIELDS = ("provider", "api_mode", "base_url", "api_key", "model", "timeout", "verify_ssl")
_ALLOWED_LLM_PROVIDERS = {"openai", "anthropic", "azure"}
_ALLOWED_LLM_API_MODES = {"chat", "responses"}


def _mask_api_key(value: object) -> str:
    key = str(value or "")
    return key[:4] + "****" + key[-4:] if len(key) > 8 else ""


def _read_llm_settings() -> dict:
    try:
        with _LLM_YAML.open(encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        config = {}
    settings = {field: config.get(field, LLMConfigUpdate.model_fields[field].default)
                for field in _EDITABLE_LLM_FIELDS}
    settings["api_key"] = _mask_api_key(settings["api_key"])
    return settings


def _validate_llm_update(update: dict) -> None:
    provider = update.get("provider")
    if provider is not None and provider not in _ALLOWED_LLM_PROVIDERS:
        raise HTTPException(status_code=422, detail="不支持的 Provider")
    api_mode = update.get("api_mode")
    if api_mode is not None and api_mode not in _ALLOWED_LLM_API_MODES:
        raise HTTPException(status_code=422, detail="不支持的 API 模式")
    if api_mode == "responses" and provider not in {None, "openai"}:
        raise HTTPException(status_code=422, detail="Responses 当前仅支持 OpenAI / 兼容协议")
    base_url = update.get("base_url")
    if base_url and not re.match(r"^https?://[^\s]+$", base_url):
        raise HTTPException(status_code=422, detail="Base URL 必须是 http 或 https 地址")
    model = update.get("model")
    if model is not None and not str(model).strip() and model != "":
        raise HTTPException(status_code=422, detail="Model 不能只包含空白字符")
    timeout = update.get("timeout")
    if timeout is not None and not 1 <= int(timeout) <= 600:
        raise HTTPException(status_code=422, detail="超时必须在 1 到 600 秒之间")


def _yaml_scalar(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _patch_llm_config_text(text: str, updates: dict) -> str:
    """Patch known top-level keys while preserving all unrelated YAML and comments."""
    patched = text
    for field, value in updates.items():
        if field not in _EDITABLE_LLM_FIELDS:
            continue
        pattern = re.compile(rf"^(?P<prefix>{re.escape(field)}\s*:\s*)(?P<value>[^#\n]*)(?P<comment>\s*(?:#.*)?)$", re.MULTILINE)
        if not pattern.search(patched):
            raise HTTPException(status_code=500, detail=f"配置文件缺少字段：{field}")
        patched = pattern.sub(
            lambda match: f"{match.group('prefix')}{_yaml_scalar(value)}{match.group('comment')}",
            patched,
            count=1,
        )
    return patched


def _write_text_atomically(path: pathlib.Path, text: str) -> None:
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise HTTPException(status_code=500, detail="配置文件写入失败") from exc


@app.get("/api/config/llm")
def get_config_llm():
    """读取设置页允许展示的 LLM 配置，API Key 始终脱敏。"""
    return _read_llm_settings()


@app.put("/api/config/llm")
def update_config_llm(body: LLMConfigUpdate):
    """安全更新允许编辑的 LLM 字段，保留 YAML 其他内容和注释。"""
    import config.llm_config as llm_mod

    try:
        original = _LLM_YAML.read_text(encoding="utf-8")
    except OSError as exc:
        raise HTTPException(status_code=500, detail="无法读取配置文件") from exc
    update = {key: value for key, value in body.model_dump(exclude_unset=True).items()
              if key in _EDITABLE_LLM_FIELDS}
    if not update:
        raise HTTPException(status_code=422, detail="未提供可更新的配置字段")
    if not update.get("api_key") or "****" in str(update.get("api_key", "")):
        update.pop("api_key", None)
    _validate_llm_update(update)
    _write_text_atomically(_LLM_YAML, _patch_llm_config_text(original, update))

    # 清除缓存，下次创建新 AgentLoop 时使用新配置
    llm_mod._cfg_cache = None
    return {"ok": True, "config": _read_llm_settings()}


# ── 本体文件管理 API ─────────────────────────────────────────────────

@app.get("/api/config/ontology")
def get_ontology_info():
    """返回本体文件名和摘要信息"""
    try:
        with open(_ENTITIES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return {
            "filename": _ENTITIES_FILE.name,
            "name": data.get("name", ""),
            "object_types_count": len(data.get("object_types", [])),
            "object_types": [o.get("name", "") for o in data.get("object_types", [])],
        }
    except (OSError, json.JSONDecodeError):
        return {"filename": _ENTITIES_FILE.name, "error": "本体文件不可读取或格式无效"}


@app.get("/api/redis/status")
def redis_status():
    """返回 Redis 连接状态和当前配置（不含密码）"""
    cfg = get_redis_config()
    return {
        "available": _session_store.available,
        "enabled": cfg.get("enabled", True),
        "host": cfg.get("host", "localhost"),
        "port": cfg.get("port", 6379),
        "db": cfg.get("db", 0),
        "session_ttl": cfg.get("session_ttl", 86400),
    }


@app.get("/api/health")
def health():
    cache_stats = [agent.cache_stats() for agent in _sessions.values()]
    semantic_cache = {
        "enabled": any(item.get("enabled") for item in cache_stats),
        "size": sum(int(item.get("size", 0) or 0) for item in cache_stats),
        "sessions": sum(int(item.get("sessions", 0) or 0) for item in cache_stats),
        "hits": sum(int(item.get("hits", 0) or 0) for item in cache_stats),
        "misses": sum(int(item.get("misses", 0) or 0) for item in cache_stats),
    }
    total = semantic_cache["hits"] + semantic_cache["misses"]
    semantic_cache["hit_rate"] = f"{(semantic_cache['hits'] / total):.1%}" if total else "0.0%"
    return {
        "status": "ok",
        "sessions": len(_sessions),
        "redis": "configured" if _session_store.available else "unavailable",
        "semantic_cache": semantic_cache,
    }


# ── 合并本体数据后端：单端口启动，skill 接口挂在 /ontology 下 ──
try:
    from ontology_backend.app import app as _ontology_app
    app.mount("/ontology", _ontology_app)
except Exception:  # noqa: BLE001
    import logging
    logging.getLogger("api").warning("[启动] 本体后端挂载失败，需单独启动", exc_info=True)

# 生产环境：挂载 Vite 打包后的静态文件
_frontend_dist = pathlib.Path(__file__).parent / "frontend" / "dist"
if _frontend_dist.exists():
    app.mount("/", StaticFiles(directory=str(_frontend_dist), html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    service_host = os.getenv("AGENT_SERVICE_HOST", "0.0.0.0")
    service_port = int(os.getenv("AGENT_SERVICE_PORT", "8000"))
    reload_enabled = os.getenv("AGENT_SERVICE_RELOAD", "true").strip().lower() in (
        "true", "1", "yes", "on",
    )
    uvicorn.run(
        "api:app",
        host=service_host,
        port=service_port,
        reload=reload_enabled,
        reload_excludes=["logs/*", "logs/**/*"],
    )
