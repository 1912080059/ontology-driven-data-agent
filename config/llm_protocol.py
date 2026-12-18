"""OpenAI Chat Completions / Responses protocol bridge.

The rest of the application keeps one stable, Chat-like internal contract while
this adapter translates requests and responses at the provider boundary.  That
lets the agent, memory compressor, evaluators, and record/replay layer switch
protocols together with one configuration flag.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Iterable


def _value(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _responses_tools(tools: list[dict] | None) -> list[dict] | None:
    if not tools:
        return None
    converted: list[dict] = []
    for tool in tools:
        if tool.get("type") != "function" or not isinstance(tool.get("function"), dict):
            converted.append(dict(tool))
            continue
        function = dict(tool["function"])
        function.setdefault("strict", False)
        converted.append({"type": "function", **function})
    return converted


def _responses_input(messages: list[dict]) -> list[dict]:
    items: list[dict] = []
    for message in messages:
        role = message.get("role")
        if role == "tool":
            items.append({
                "type": "function_call_output",
                "call_id": message.get("tool_call_id", ""),
                "output": message.get("content", ""),
            })
            continue

        # Replaying the complete Responses output is required for reasoning
        # models: reasoning and function_call items form one protocol turn.
        response_output = message.get("_responses_output")
        if role == "assistant" and isinstance(response_output, list):
            items.extend(response_output)
            continue

        content = message.get("content")
        if content is not None:
            items.append({"role": role, "content": content})
        for tool_call in message.get("tool_calls") or []:
            function = tool_call.get("function") or {}
            items.append({
                "type": "function_call",
                "call_id": tool_call.get("id") or function.get("name", ""),
                "name": function.get("name", ""),
                "arguments": function.get("arguments", "{}"),
            })
    return items


def _request_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    request = dict(kwargs)
    messages = request.pop("messages", [])
    request["input"] = _responses_input(messages)
    if "max_tokens" in request:
        request["max_output_tokens"] = request.pop("max_tokens")
    tools = _responses_tools(request.get("tools"))
    if tools is None:
        request.pop("tools", None)
        request.pop("tool_choice", None)
    else:
        request["tools"] = tools
    # This project owns and persists conversation state itself.
    request.setdefault("store", False)
    return request


def _text_from_response(response: Any) -> str | None:
    direct = _value(response, "output_text")
    if direct:
        return str(direct)
    parts: list[str] = []
    for item in _value(response, "output", []) or []:
        if _value(item, "type") != "message":
            continue
        for block in _value(item, "content", []) or []:
            if _value(block, "type") in {"output_text", "text"}:
                text = _value(block, "text", "")
                if text:
                    parts.append(str(text))
    return "".join(parts) or None


def _chat_response(response: Any) -> Any:
    raw_output: list[dict] = []
    for item in _value(response, "output", []) or []:
        dump = getattr(item, "model_dump", None)
        raw_output.append(dump(mode="json", exclude_none=True) if callable(dump) else (
            dict(item) if isinstance(item, dict) else {
                key: value for key, value in vars(item).items() if value is not None
            }
        ))
    tool_calls: list[Any] = []
    for item in _value(response, "output", []) or []:
        if _value(item, "type") != "function_call":
            continue
        name = str(_value(item, "name", "") or "")
        call_id = str(_value(item, "call_id", "") or _value(item, "id", "") or name)
        arguments = _value(item, "arguments", "{}")
        tool_calls.append(SimpleNamespace(
            id=call_id,
            type="function",
            function=SimpleNamespace(name=name, arguments=arguments),
        ))
    message = SimpleNamespace(
        role="assistant",
        content=_text_from_response(response),
        tool_calls=tool_calls or None,
        _responses_output=raw_output,
    )
    finish_reason = "tool_calls" if tool_calls else (
        "stop" if _value(response, "status", "completed") == "completed" else str(_value(response, "status", ""))
    )
    return SimpleNamespace(
        id=_value(response, "id"),
        model=_value(response, "model"),
        choices=[SimpleNamespace(message=message, finish_reason=finish_reason)],
        usage=_value(response, "usage"),
        _responses_raw=response,
    )


def _chat_stream(events: Iterable[Any]):
    for event in events:
        event_type = _value(event, "type", "")
        if event_type != "response.output_text.delta":
            continue
        text = str(_value(event, "delta", "") or "")
        if text:
            yield SimpleNamespace(choices=[SimpleNamespace(
                delta=SimpleNamespace(content=text)
            )])


class _ResponsesCompletions:
    def __init__(self, client: Any) -> None:
        self._client = client

    def create(self, **kwargs: Any):
        stream = bool(kwargs.get("stream", False))
        response = self._client.responses.create(**_request_kwargs(kwargs))
        return _chat_stream(response) if stream else _chat_response(response)


class ResponsesProtocolAdapter:
    """Expose the existing Chat-like contract over an SDK Responses client."""

    api_mode = "responses"

    def __init__(self, client: Any) -> None:
        self._client = client
        self.chat = SimpleNamespace(completions=_ResponsesCompletions(client))
        self.embeddings = client.embeddings

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)
