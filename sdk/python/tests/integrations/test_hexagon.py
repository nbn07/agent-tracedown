"""Real SDK timeline, synthetic device events. No server or model keys required."""
import json

import pytest

import agent_tracedown as tdn
from agent_tracedown.integrations import hexagon


@pytest.fixture
def mem():
    exporter = tdn.MemoryExporter()
    tdn.init(project="tests", exporter=exporter)
    return exporter


def event(index, kind, action="private-id", op="check", reason="exit"):
    return {"id": str(index), "type": kind, "data": {
        "action_id": action, "operation": op, "runner_id": "private-runner",
        "task": "private-task", "receipt": {"reason": reason, "output": "private-output"},
    }}


def test_reopen_timeline_and_locate_failed_check(tmp_path, mem):
    sdk = pytest.importorskip("hexagon")
    path = tmp_path / "view.db"
    with sdk.SQLiteTimeline(path) as view:
        view.append("job", event(1, "run.started"))
        view.append("job", event(2, "runner.queued"))
        view.append("job", event(3, "runner.running"))
        assert hexagon.trace_events(view.read("job")) is None
        assert not mem.spans

    with sdk.SQLiteTimeline(path) as view:
        view.append("job", event(4, "runner.failed", reason="test_failed"))
        view.append("job", event(5, "run.failed"))
        trace_id = hexagon.trace_events(view.read("job"))
    assert trace_id and len(mem.spans) == 2
    tool, = [s for s in mem.spans if s["kind"] == "tool"]
    assert tool["attributes"]["gen_ai.tool.name"] == "check"
    assert "test_failed" in tool["status"]["message"]
    assert "private" not in json.dumps([mem.spans, mem.blobs])
    engine = pytest.importorskip("tracedown_server.rca.engine")
    cause = engine.analyze(mem.spans, mem.blobs)["root_cause"]
    assert cause["span_id"] == tool["span_id"]
    assert cause["category"] == "tool_failure"


def test_repair_across_pages_keeps_both_outcomes(mem):
    class Reader:
        def external_events(self, run_id, after):
            assert run_id == "job"
            return {"events": {
                "0": [event(1, "run.started"), event(2, "runner.failed", reason="private-info")],
                "2": [event(3, "runner.queued", "second", "repair"),
                      event(4, "runner.succeeded", "second", "repair"), event(5, "run.completed")],
            }[after]}

    assert hexagon.trace_run("job", client=Reader())
    spans = sorted(mem.spans, key=lambda s: s["attributes"]["tdn.step"])
    assert [s["status"]["code"] for s in spans] == ["OK", "ERROR", "OK"]
    assert "private" not in json.dumps(mem.spans)


@pytest.mark.parametrize("events", [
    [], [event(1, "runner.succeeded"), event(2, "run.completed")],
    [event(1, "run.started"), event(3, "run.failed")],
    [event(1, "run.started"), event(2, "runner.uncertain"), event(3, "run.completed")],
    [event(1, "run.started"), event(2, "runner.failed"), event(3, "runner.succeeded"),
     event(4, "run.completed")],
])
def test_incomplete_or_inconsistent_history_never_exports_success(events, mem):
    assert hexagon.trace_events(events) is None
    assert not mem.spans


def test_read_failure_does_not_escape_telemetry(mem):
    class Offline:
        def external_events(self, run_id, after):
            raise OSError("offline")

    assert hexagon.trace_run("job", client=Offline()) is None
    assert not mem.spans
