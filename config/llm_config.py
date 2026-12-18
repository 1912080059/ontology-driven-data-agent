"""
LLM 配置加载 + 多协议客户端工厂

配置优先级（高→低）：
  1. 环境变量（LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_PROVIDER）
  2. .env 文件（项目根目录）
  3. config/llm.yaml（默认值，不含密钥）

支持 provider:
  openai     — OpenAI 原生及兼容协议 (GLM, Ollama, vLLM, DeepSeek, Qwen, Groq …)
  anthropic  — Anthropic Claude
  azure      — Azure OpenAI
"""
from __future__ import annotations

import json
import os
import pathlib
import re
from typing import Any

import httpx
import yaml

from core.runtime.exceptions import ConfigError

_PROJECT_ROOT = pathlib.Path(__file__).parent.parent
_DOTENV_PATH = _PROJECT_ROOT / ".env"
_LOADED_ENV_KEYS: set[str] = set()


def load_env_file(path: pathlib.Path = _DOTENV_PATH) -> None:
    """加载项目 .env，外部环境变量优先，已由 .env 注入的值允许刷新。"""
    if not path.exists():
        return

    with open(path, encoding="utf-8") as file:
        for line in file:
            text = line.strip()
            if not text or text.startswith("#") or "=" not in text:
                continue
            key, _, value = text.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and (key not in os.environ or key in _LOADED_ENV_KEYS):
                os.environ[key] = value
                _LOADED_ENV_KEYS.add(key)

load_env_file()

_CONFIG_FILE = pathlib.Path(__file__).parent / "llm.yaml"
_cfg_cache: dict | None = None
_cfg_cache_mtime_ns: int | None = None
_ENV_PATTERN = re.compile(r"\$\{([^}:]+)(?::-(.*?))?\}")
_SENSITIVE_KEY_SUFFIXES = (
    "api_key", "apikey", "access_key", "private_key", "token", "secret",
    "password", "passwd", "authorization", "auth_header",
)


def redact_sensitive_data(value: Any, replacement: str = "***REDACTED***") -> Any:
    """复制结构并替换由敏感键名承载的值，供诊断和报告安全输出。"""
    if isinstance(value, dict):
        redacted = {}
        for key, item in value.items():
            normalized_key = str(key).lower().replace("-", "_")
            if any(normalized_key.endswith(suffix) for suffix in _SENSITIVE_KEY_SUFFIXES):
                redacted[key] = replacement
            else:
                redacted[key] = redact_sensitive_data(item, replacement)
        return redacted
    if isinstance(value, list):
        return [redact_sensitive_data(item, replacement) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_sensitive_data(item, replacement) for item in value)
    return value


def _expand_env_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _expand_env_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env_value(item) for item in value]
    if not isinstance(value, str):
        return value

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        default = match.group(2) or ""
        return os.getenv(key, default)

    return _ENV_PATTERN.sub(replace, value)


def get_llm_config() -> dict:
    """
    读取 config/llm.yaml，环境变量覆盖敏感字段。

    环境变量映射：
      LLM_PROVIDER  → provider
      LLM_BASE_URL  → base_url
      LLM_API_KEY   → api_key
      LLM_MODEL     → model
      LLM_API_MODE  → api_mode (chat | responses)
    """
    load_env_file()
    global _cfg_cache, _cfg_cache_mtime_ns
    mtime_ns = _CONFIG_FILE.stat().st_mtime_ns
    if _cfg_cache is None or _cfg_cache_mtime_ns != mtime_ns:
        with open(_CONFIG_FILE, encoding="utf-8") as f:
            _cfg_cache = yaml.safe_load(f) or {}
        _cfg_cache_mtime_ns = mtime_ns

    # 环境变量覆盖（不影响缓存文件内容）
    result = _expand_env_value(dict(_cfg_cache))
    for env_key, cfg_key in [
        ("LLM_PROVIDER", "provider"),
        ("LLM_BASE_URL", "base_url"),
        ("LLM_API_KEY", "api_key"),
        ("LLM_MODEL", "model"),
        ("LLM_API_MODE", "api_mode"),
        ("TOOL_BACKEND", "tool_backend"),
    ]:
        val = os.getenv(env_key, "").strip()
        if val:
            result[cfg_key] = val

    verify_env = os.getenv("LLM_VERIFY_SSL", "").strip().lower()
    if verify_env:
        result["verify_ssl"] = verify_env not in ("false", "0", "no", "off")

    mcp = dict(result.get("mcp") or {})
    mcp_command = os.getenv("MCP_COMMAND", "").strip()
    mcp_server_path = os.getenv("MCP_SERVER_PATH", "").strip()
    mcp_timeout = os.getenv("MCP_TIMEOUT", "").strip()
    if mcp_command:
        mcp["command"] = mcp_command
    if mcp_server_path:
        mcp["args"] = [mcp_server_path]
    if mcp_timeout:
        try:
            mcp["timeout"] = int(mcp_timeout)
        except ValueError:
            pass
    if mcp:
        result["mcp"] = mcp
    return result


# ── 计划缓存配置（add-plan-cache）：缺省值与 llm.yaml 合并 ─────────────
_PLAN_CACHE_DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "scope": "session",
    "threshold": 0.6,
    "min_confidence": 0.6,
    "ttl_seconds": 1800,
    "max_size": 200,
}


def get_plan_cache_config() -> dict[str, Any]:
    """返回计划缓存配置（llm.yaml 的 plan_cache 段与内置缺省值合并）。"""
    section = get_llm_config().get("plan_cache") or {}
    return {**_PLAN_CACHE_DEFAULTS, **section}



# ── Anthropic 适配器：将 Anthropic API 包装成 OpenAI-like 接口 ──────────

class _FakeFunction:
    def __init__(self, name: str, args: str) -> None:
        self.name = name
        self.arguments = args


class _FakeToolCall:
    def __init__(self, name: str, args: str, call_id: str = "") -> None:
        self.id = call_id or name
        self.type = "function"
        self.function = _FakeFunction(name, args)


class _FakeMessage:
    def __init__(self, content: str | None, tool_calls: list | None) -> None:
        self.content = content
        self.tool_calls = tool_calls or None


class _AnthropicCompletions:
    def __init__(self, parent: "_AnthropicAdapter") -> None:
        self._p = parent

    def create(self, model: str, messages: list, tools: list | None = None,
               tool_choice: str = "auto", **kwargs: Any):
        return self._p._call(model, messages, tools)


class _AnthropicChat:
    def __init__(self, parent: "_AnthropicAdapter") -> None:
        self.completions = _AnthropicCompletions(parent)


class _AnthropicAdapter:
    """将 Anthropic API 包装成 OpenAI client-like 接口。"""

    def __init__(self, api_key: str, base_url: str | None = None,
                 timeout: int = 60) -> None:
        try:
            from anthropic import Anthropic
        except ImportError:
            raise ImportError(
                "使用 Anthropic provider 需要先安装：pip install anthropic"
            )
        kw: dict[str, Any] = {"api_key": api_key, "timeout": timeout}
        if base_url:
            kw["base_url"] = base_url
        self._client = Anthropic(**kw)
        self.chat = _AnthropicChat(self)

    def _call(self, model: str, messages: list, tools: list | None):
        # ── 提取 system 消息 & 转换 messages ──
        system_text = ""
        conv: list = []
        for m in messages:
            role = m["role"]
            if role == "system":
                system_text = m.get("content") or ""
            elif role == "tool":
                conv.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": m.get("tool_call_id", ""),
                        "content": m.get("content", ""),
                    }],
                })
            elif role == "assistant" and m.get("tool_calls"):
                blocks: list = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for tc in m["tool_calls"]:
                    args = tc["function"]["arguments"]
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except Exception:
                            args = {}
                    blocks.append({
                        "type": "tool_use",
                        "id": tc.get("id", tc["function"]["name"]),
                        "name": tc["function"]["name"],
                        "input": args,
                    })
                conv.append({"role": "assistant", "content": blocks})
            else:
                conv.append(m)

        # ── 转换 tools ──
        ant_tools: list = []
        if tools:
            for t in tools:
                fn = t["function"]
                ant_tools.append({
                    "name": fn["name"],
                    "description": fn.get("description", ""),
                    "input_schema": fn.get(
                        "parameters", {"type": "object", "properties": {}}
                    ),
                })

        call_kw: dict[str, Any] = {
            "model": model, "messages": conv, "max_tokens": 4096,
        }
        if system_text:
            call_kw["system"] = system_text
        if ant_tools:
            call_kw["tools"] = ant_tools

        resp = self._client.messages.create(**call_kw)

        # ── 解析响应 → OpenAI-like ──
        text: str | None = None
        tcs: list = []
        for block in resp.content:
            if block.type == "text":
                text = block.text
            elif block.type == "tool_use":
                tcs.append(_FakeToolCall(
                    block.name,
                    json.dumps(block.input, ensure_ascii=False),
                    block.id,
                ))

        msg = _FakeMessage(text, tcs if tcs else None)
        return type("Resp", (), {
            "choices": [type("Choice", (), {"message": msg})()]
        })()


# ── 工厂函数 ─────────────────────────────────────────────────────────────

def create_llm_client(config: dict | None = None):
    """根据 config/llm.yaml 的 provider 字段创建对应 LLM 客户端。

    LLM_MODE=record|replay 时经 wrap_llm_client 包装以支持录制回放。
    """
    from core.observability.llm_recorder import wrap_llm_client
    cfg = config or get_llm_config()
    provider = str(cfg.get("provider", "openai")).lower()
    api_mode = str(cfg.get("api_mode", "chat")).strip().lower()
    if api_mode not in {"chat", "responses"}:
        raise ConfigError(
            f"不支持的 LLM API mode: {api_mode!r}",
            key="api_mode",
            code="CONFIG_API_MODE",
            detail={"allowed": ["chat", "responses"]},
        )
    timeout = int(cfg.get("timeout", 60))
    verify_ssl = bool(cfg.get("verify_ssl", True))
    http_client = None
    if not verify_ssl:
        http_client = httpx.Client(verify=False)

    if provider in ("openai", "openai_compatible"):
        from openai import OpenAI
        client = OpenAI(
            base_url=cfg.get("base_url"),
            api_key=cfg.get("api_key", "sk-placeholder"),
            http_client=http_client,
            timeout=timeout,
        )
        if api_mode == "responses":
            from config.llm_protocol import ResponsesProtocolAdapter
            client = ResponsesProtocolAdapter(client)
        return wrap_llm_client(client)

    if api_mode == "responses":
        raise ConfigError(
            f"provider={provider!r} 尚未接入 Responses 协议",
            key="api_mode",
            code="CONFIG_API_MODE_PROVIDER",
            detail={"provider": provider, "api_mode": api_mode},
        )

    if provider == "anthropic":
        return wrap_llm_client(_AnthropicAdapter(
            api_key=cfg.get("api_key", ""),
            base_url=cfg.get("base_url") or None,
            timeout=timeout,
        ))

    if provider == "azure":
        from openai import AzureOpenAI
        if not cfg.get("azure_endpoint"):
            raise ConfigError(
                "Azure provider 需要配置 azure_endpoint",
                key="azure_endpoint",
                code="CONFIG_MISSING",
            )
        return wrap_llm_client(AzureOpenAI(
            azure_endpoint=cfg["azure_endpoint"],
            api_key=cfg.get("api_key", ""),
            api_version=cfg.get("azure_api_version", "2024-02-01"),
            http_client=http_client,
            timeout=timeout,
        ))

    raise ConfigError(
        f"不支持的 LLM provider: {provider!r}",
        key="provider",
        code="CONFIG_PROVIDER",
        detail={"allowed": ["openai", "openai_compatible", "anthropic", "azure"]},
    )
