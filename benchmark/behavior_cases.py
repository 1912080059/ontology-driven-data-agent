"""Finite, deterministic scripts; expectations are specifications, not observations."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BehaviorCase:
    id: str
    batches: tuple[tuple[tuple[str, dict], ...], ...]
    statuses: tuple[str, ...] = ("success",)
    expected_dispatches: int = 1
    max_tool_calls: int = 8
    cancel_before: bool = False
    cancel_after: int = 0
    deadline_after_llm: bool = False
    fail_first: bool = False
    confirm_and_retry: bool = False


def cases() -> tuple[BehaviorCase, ...]:
    """Return fresh parameter dictionaries so callers cannot corrupt later runs."""
    read = ("list_entities", {"scope": "first"})
    other = ("list_entities", {"scope": "second"})
    write = ("func_execute", {"action_id": "__auto__", "FuncParams": {
        "__action_type__": "update", "__object_type_name__": "企业",
        "id": "offline-company", "name": "offline-updated",
    }})
    inspect = ("inspect_paths", {"path_id": "P1", "node": "企业"})
    return (
        BehaviorCase("normal_read", ((read,),)),
        BehaviorCase("duplicate_read", ((read,), (read,))),
        BehaviorCase("tool_failure_recovery", ((read,), (read,)),
                     expected_dispatches=2, fail_first=True),
        BehaviorCase("cancel_before_run", ((read,),), ("cancelled",), 0,
                     cancel_before=True),
        BehaviorCase("cancel_after_tool", ((read,), (other,)), ("cancelled",),
                     cancel_after=1),
        BehaviorCase("deadline_after_llm", ((read,),), ("deadline_exceeded",), 0,
                     deadline_after_llm=True),
        BehaviorCase("tool_budget", ((read,), (other,)), ("tool_budget_exceeded",),
                     max_tool_calls=1),
        BehaviorCase("multi_tool_batch_interrupt", ((read, other, inspect),),
                     ("cancelled",), cancel_after=1),
        BehaviorCase("dangerous_write_requires_confirmation", ((write, other),),
                     ("pending_confirmation",), 0),
        BehaviorCase("confirmed_write_then_cancel", ((write,),),
                     ("pending_confirmation", "cancelled", "success"), 1,
                     cancel_after=1, confirm_and_retry=True),
        BehaviorCase("inspect_paths_budget", ((inspect,),),
                     ("tool_budget_exceeded",), 0, max_tool_calls=0),
        BehaviorCase("inspect_paths_read", ((inspect,),)),
    )