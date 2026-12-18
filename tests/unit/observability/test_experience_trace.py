from core.observability.trace import TraceContext


class MemoryWriter:
    def write(self, event):
        pass


def test_summary_contains_per_turn_cost_and_tool_steps():
    trace = TraceContext("r", "s", "question", "model", writer=MemoryWriter())
    trace.record_llm(1, "model", 12, ["list_entities"],
                     {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25}, "tool_calls")
    trace.record_tool(1, "list_entities", {}, True, 7)
    summary = trace.build_summary("success")
    assert summary["llm_turns"][0]["total_tokens"] == 25
    assert summary["tool_steps"][0]["tool"] == "list_entities"
