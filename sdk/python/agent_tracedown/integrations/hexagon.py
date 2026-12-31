"""Inspect a finished Hexagon Connected Runner job without dispatching it again.

    from agent_tracedown.integrations import hexagon
    trace_id = hexagon.trace_run(run_id)

For offline inspection, pass an open SQLiteTimeline's read(run_id) to trace_events.
Only fixed labels leave the adapter. Span times reflect import, not device timing.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from ..tracer import ManualTrace

_RUN_END = {"run.completed", "run.failed", "run.cancelled"}
_ACTION_END = {"succeeded", "failed", "cancelled", "rejected", "abandoned"}
_OPERATIONS = {"check", "repair", "commit", "push", "undo"}
_REASONS = {"timeout", "disconnected", "policy", "test_failed", "no_tests",
            "workspace_changed", "remote_changed", "repair_failed"}


def _pages(client: Any, run_id: str):
    after = "0"
    while True:
        page = client.external_events(run_id, after=after)["events"]
        if not page:
            return
        for event in page:
            yield event
            if event["type"] in _RUN_END:
                return
            after = event["id"]


def trace_run(run_id: str, *, client: Any = None) -> Optional[str]:
    """Read a run on the local control plane or through a caller-supplied client."""
    try:
        if client is None:
            from hexagon import Hexagon

            client = Hexagon.local()
        return trace_events(_pages(client, run_id))
    except Exception:
        # Optional telemetry must not interrupt the application.
        return None


def trace_events(events: Iterable[dict]) -> Optional[str]:
    """Return a new trace ID, or None for a missing, partial or unreadable history."""
    try:
        # Validate before opening spans. A reader may have disconnected mid-action.
        actions = {}
        outcome = None
        for index, event in enumerate(events, 1):
            kind = event["type"]
            if event["id"] != str(index) or outcome or (index == 1) != (kind == "run.started"):
                return None
            if kind in _RUN_END:
                outcome = kind
            if not kind.startswith("runner."):
                continue
            data = event["data"]
            key = data["action_id"]
            if not isinstance(key, str) or not key:
                return None
            operation = data["operation"]
            if operation not in _OPERATIONS:
                operation = "action"
            state = kind.removeprefix("runner.")
            previous = actions.get(key)
            if previous and (previous[0] != operation or previous[1] in _ACTION_END):
                return None
            reason = (data.get("receipt") or {}).get("reason")
            actions[key] = (operation, state, reason if reason in _REASONS else None)

        if not outcome or not actions or any(a[1] not in _ACTION_END for a in actions.values()):
            return None

        trace = ManualTrace("Hexagon")
        for key, (operation, state, reason) in actions.items():
            # The operation is the public verb. Keep the user-defined task name private.
            tool = operation
            trace.start(key, f"execute_tool {tool}", "tool", attrs={"gen_ai.tool.name": tool})
            error = None if state == "succeeded" else f"{tool} {state}"
            if error and reason:
                error += f" ({reason})"
            trace.end(key, error=error)
        return trace.finish(error=None if outcome == "run.completed" else outcome)
    except Exception:
        return None
