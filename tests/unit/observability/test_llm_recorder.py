from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from core.observability import llm_recorder


class FakeCompletions:
    def __init__(self, response=None) -> None:
        self.response = response
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class FakeEmbeddings(FakeCompletions):
    pass


class FakeClient:
    def __init__(self, chat_response=None, embedding_response=None) -> None:
        self.completions = FakeCompletions(chat_response)
        self.embedding_calls = FakeEmbeddings(embedding_response)
        self.chat = SimpleNamespace(completions=self.completions)
        self.embeddings = SimpleNamespace(create=self.embedding_calls.create)


@pytest.fixture(autouse=True)
def reset_replay_cache(monkeypatch, tmp_path):
    recording = tmp_path / "recordings.jsonl"
    monkeypatch.setenv("LLM_MODE", "replay")
    monkeypatch.setenv("LLM_RECORDING_PATH", str(recording))
    monkeypatch.delenv("LLM_REPLAY_MISS", raising=False)
    monkeypatch.setattr(llm_recorder, "_replay_cache", None)
    monkeypatch.setattr(llm_recorder, "_replay_cache_path", None)
    monkeypatch.setattr(llm_recorder.time, "sleep", lambda seconds: None)
    return recording


def write_record(path, record: dict) -> None:
    path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")


def test_replay_chat_hit_restores_attribute_access(reset_replay_cache) -> None:
    kwargs = {
        "model": "test-model",
        "messages": [{"role": "user", "content": "查询企业"}],
        "stream": False,
    }
    meta = {
        "kind": "chat",
        "model": "test-model",
        "messages": kwargs["messages"],
        "tools": None,
        "tool_choice": None,
        "stream": False,
    }
    write_record(
        reset_replay_cache,
        {
            "fingerprint": llm_recorder._fingerprint(meta),
            "kind": "chat",
            "response": {
                "choices": [
                    {"message": {"role": "assistant", "content": "企业信息"}}
                ]
            },
            "duration_ms": 10,
        },
    )
    inner = FakeClient()

    response = llm_recorder.RecordingClient(inner).chat.completions.create(**kwargs)

    assert response.choices[0].message.content == "企业信息"
    assert inner.completions.calls == []


def test_replay_miss_errors_without_calling_live_service(reset_replay_cache) -> None:
    inner = FakeClient()

    with pytest.raises(RuntimeError, match="LLM replay 未命中录制"):
        llm_recorder.RecordingClient(inner).chat.completions.create(
            model="test-model",
            messages=[{"role": "user", "content": "missing"}],
        )

    assert inner.completions.calls == []


def test_replay_miss_can_explicitly_fall_back_to_live(
    monkeypatch, reset_replay_cache
) -> None:
    live_response = SimpleNamespace(choices=[])
    inner = FakeClient(chat_response=live_response)
    monkeypatch.setenv("LLM_REPLAY_MISS", "live")

    response = llm_recorder.RecordingClient(inner).chat.completions.create(
        model="test-model",
        messages=[{"role": "user", "content": "missing"}],
    )

    assert response is live_response
    assert len(inner.completions.calls) == 1


def test_stream_replay_restores_accumulated_content(reset_replay_cache) -> None:
    kwargs = {
        "model": "test-model",
        "messages": [{"role": "user", "content": "查询企业"}],
        "stream": True,
    }
    meta = {
        "kind": "chat_stream",
        "model": "test-model",
        "messages": kwargs["messages"],
        "tools": None,
        "tool_choice": None,
        "stream": True,
    }
    write_record(
        reset_replay_cache,
        {
            "fingerprint": llm_recorder._fingerprint(meta),
            "kind": "chat_stream",
            "content": "流式企业信息",
            "duration_ms": 5,
        },
    )
    inner = FakeClient()

    response = llm_recorder.RecordingClient(inner).chat.completions.create(**kwargs)

    assert response.choices[0].message.content == "流式企业信息"
    assert inner.completions.calls == []


def test_serialize_preserves_responses_output_items() -> None:
    message = SimpleNamespace(
        content=None,
        tool_calls=[],
        _responses_output=[
            {"type": "reasoning", "id": "reason-1", "content": []},
            {"type": "function_call", "id": "fc-1", "call_id": "call-1",
             "name": "lookup", "arguments": "{}"},
        ],
    )
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="tool_calls")],
        usage=None,
    )

    serialized = llm_recorder._serialize_response(response)

    assert serialized["choices"][0]["message"]["_responses_output"][0]["type"] == "reasoning"
