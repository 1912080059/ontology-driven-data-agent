from __future__ import annotations

from types import SimpleNamespace

from config.llm_protocol import ResponsesProtocolAdapter
from core.observability.trace import extract_usage


class FakeResponses:
    def __init__(self, response) -> None:
        self.response = response
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class FakeClient:
    def __init__(self, response) -> None:
        self.responses = FakeResponses(response)
        self.embeddings = SimpleNamespace()


def test_responses_adapter_maps_tools_history_and_result() -> None:
    raw_response = SimpleNamespace(
        id="resp-1",
        model="test-model",
        status="completed",
        output=[
            SimpleNamespace(type="reasoning", id="reason-1", content=[]),
            SimpleNamespace(
                type="function_call", id="fc-2", call_id="call-2", name="query_data",
                arguments='{"sql":"SELECT 1"}',
            )
        ],
        output_text="",
        usage=SimpleNamespace(input_tokens=12, output_tokens=4, total_tokens=16),
    )
    client = FakeClient(raw_response)
    adapter = ResponsesProtocolAdapter(client)

    response = adapter.chat.completions.create(
        model="test-model",
        messages=[
            {"role": "system", "content": "system"},
            {"role": "user", "content": "question"},
            {"role": "assistant", "content": None, "tool_calls": [{
                "id": "call-1", "type": "function",
                "function": {"name": "lookup", "arguments": "{}"},
            }]},
            {"role": "tool", "tool_call_id": "call-1", "content": "result"},
        ],
        tools=[{"type": "function", "function": {
            "name": "query_data", "description": "query",
            "parameters": {"type": "object", "properties": {}},
        }}],
        tool_choice="auto",
        max_tokens=123,
    )

    request = client.responses.calls[0]
    assert request["store"] is False
    assert request["max_output_tokens"] == 123
    assert request["tools"][0]["name"] == "query_data"
    assert request["tools"][0]["strict"] is False
    assert any(item.get("type") == "function_call" for item in request["input"])
    assert any(item.get("type") == "function_call_output" for item in request["input"])
    tool_call = response.choices[0].message.tool_calls[0]
    assert tool_call.id == "call-2"
    assert tool_call.function.name == "query_data"
    assert response.choices[0].finish_reason == "tool_calls"
    assert response.choices[0].message._responses_output[0]["type"] == "reasoning"
    assert extract_usage(response) == {
        "prompt_tokens": 12,
        "completion_tokens": 4,
        "total_tokens": 16,
        "cache_hit_tokens": 0,
        "cache_miss_tokens": 0,
        "available": True,
    }


def test_responses_adapter_maps_text_stream() -> None:
    events = iter([
        SimpleNamespace(type="response.created"),
        SimpleNamespace(type="response.output_text.delta", delta="你"),
        SimpleNamespace(type="response.output_text.delta", delta="好"),
        SimpleNamespace(type="response.completed"),
    ])
    client = FakeClient(events)
    adapter = ResponsesProtocolAdapter(client)

    stream = adapter.chat.completions.create(
        model="test-model",
        messages=[{"role": "user", "content": "hi"}],
        stream=True,
    )

    assert [chunk.choices[0].delta.content for chunk in stream] == ["你", "好"]
    assert client.responses.calls[0]["stream"] is True


def test_responses_adapter_maps_text_response() -> None:
    raw_response = SimpleNamespace(
        id="resp-2", model="test-model", status="completed", output=[],
        output_text="完成", usage=None,
    )
    client = FakeClient(raw_response)

    response = ResponsesProtocolAdapter(client).chat.completions.create(
        model="test-model", messages=[{"role": "user", "content": "hi"}],
    )

    assert response.choices[0].message.content == "完成"
    assert response.choices[0].message.tool_calls is None
    assert response.choices[0].finish_reason == "stop"


def test_responses_adapter_replays_complete_reasoning_turn() -> None:
    raw_response = SimpleNamespace(
        id="resp-3", model="test-model", status="completed", output=[],
        output_text="done", usage=None,
    )
    client = FakeClient(raw_response)
    prior_output = [
        {"type": "reasoning", "id": "reason-1", "content": []},
        {"type": "function_call", "id": "fc-1", "call_id": "call-1",
         "name": "lookup", "arguments": "{}", "status": "completed"},
    ]

    ResponsesProtocolAdapter(client).chat.completions.create(
        model="test-model",
        messages=[
            {"role": "assistant", "content": None, "tool_calls": [],
             "_responses_output": prior_output},
            {"role": "tool", "tool_call_id": "call-1", "content": "ok"},
        ],
    )

    assert client.responses.calls[0]["input"][:2] == prior_output
    assert client.responses.calls[0]["input"][2] == {
        "type": "function_call_output", "call_id": "call-1", "output": "ok",
    }
