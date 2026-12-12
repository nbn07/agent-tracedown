"""Judge settings: gate threshold (TDN_JUDGE_WEAK), mode (TDN_JUDGE_MODE: gate, alone, rerank) and the per-call log (TDN_JUDGE_LOG)."""
import json

import pytest

import agent_tracedown as tdn
from tracedown_server.rca import analyze
from tracedown_server.rca import judge as J


@pytest.fixture()
def mem():
    m = tdn.MemoryExporter()
    tdn.init(project="demo", exporter=m)
    return m


def _failed_refund_run(mem):
    """Fails with no direct evidence: the agent refunds the wrong order."""
    with tdn.run("SupportBot", input="Refund my order #2 please") as run:
        orders = tdn.tool_call("get_orders", {"user": "u1"}, lambda user: {"orders": ["#1", "#2"]})
        tdn.llm_call(lambda p, **_: {"text": "refunding #1"}, prompt=orders, model="m")
        tdn.tool_call("refund_order", {"order_id": "#1"}, lambda order_id: {"ok": True})
        run.output("Your refund is on its way.")
        run.fail("customer: wrong order refunded")
    return run.trace_id


ANSWER = '{"step": %d, "category": "%s", "confidence": 0.9, "explanation": "x"}'


def _rules_best(mem, tid):
    return analyze(mem.trace(tid), mem.blobs, judge=None)["findings"][0]["score"]


def test_gate_threshold_from_env(mem, monkeypatch):
    tid = _failed_refund_run(mem)
    best = _rules_best(mem, tid)
    calls = []
    def judge(p):  # count root-cause prompts only (the fault verdict has its own question)
        if p.startswith("You are debugging"):
            calls.append(p)
        return ANSWER % (1, "bad_llm_output")
    monkeypatch.setenv("TDN_JUDGE_WEAK", "0")       # never ask
    analyze(mem.trace(tid), mem.blobs, judge=judge)
    assert calls == []
    monkeypatch.setenv("TDN_JUDGE_WEAK", "1.01")    # always ask
    analyze(mem.trace(tid), mem.blobs, judge=judge)
    assert len(calls) == 1
    monkeypatch.setenv("TDN_JUDGE_WEAK", str(best))  # asks only below the threshold
    analyze(mem.trace(tid), mem.blobs, judge=judge)
    assert len(calls) == 1


def test_gate_prompt_is_unchanged_so_saved_answers_stay_valid(mem, monkeypatch):
    monkeypatch.delenv("TDN_JUDGE_MODE", raising=False)
    tid = _failed_refund_run(mem)
    prompts = []
    analyze(mem.trace(tid), mem.blobs, judge=lambda p: prompts.append(p) or "{}")
    prompts = [p for p in prompts if p.startswith("You are debugging")]
    assert prompts and "Automatic checks flagged (may be wrong):" in prompts[0]


def test_judge_alone_sees_no_candidates_and_its_answer_comes_first(mem, monkeypatch):
    monkeypatch.setenv("TDN_JUDGE_MODE", "alone")
    tid = _failed_refund_run(mem)
    prompts = []
    rep = analyze(mem.trace(tid), mem.blobs, judge=lambda p: prompts.append(p) or ANSWER % (1, "other"))
    assert "Automatic checks" not in prompts[0]
    assert rep["root_cause"]["detector"] == "llm_judge" and rep["root_cause"]["step"] == 1


def test_rerank_picks_one_of_the_rules_top_three(mem, monkeypatch):
    tid = _failed_refund_run(mem)
    rules = analyze(mem.trace(tid), mem.blobs, judge=None)["findings"]
    steps = []
    for f in rules:
        if f["step"] not in steps:
            steps.append(f["step"])
    monkeypatch.setenv("TDN_JUDGE_MODE", "rerank")
    pick = steps[-1] if len(steps) < 3 else steps[2]
    prompts = []
    rep = analyze(mem.trace(tid), mem.blobs, judge=lambda p: prompts.append(p) or ANSWER % (pick, "wrong_tool"))
    assert "candidate steps" in prompts[0]
    assert rep["root_cause"]["step"] == pick and rep["root_cause"]["detector"] != "llm_judge"
    # an answer outside the three is rejected: the rules' verdict stands
    rep2 = analyze(mem.trace(tid), mem.blobs, judge=lambda p: ANSWER % (99, "wrong_tool"))
    assert rep2["root_cause"]["step"] == rules[0]["step"]


def test_bad_mode_is_an_error(monkeypatch):
    monkeypatch.setenv("TDN_JUDGE_MODE", "sometimes")
    with pytest.raises(ValueError):
        J.mode()


def test_call_log_records_tokens(tmp_path, monkeypatch):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("TDN_JUDGE_LOG", str(log))
    monkeypatch.setattr(J, "_post", lambda url, h, body, timeout=60: {
        "id": "msg_1", "model": "claude-x", "usage": {"input_tokens": 10, "output_tokens": 3},
        "content": [{"type": "text", "text": "{}"}]})
    J.anthropic_judge("claude-x", api_key="k")("hello")
    rec = json.loads(log.read_text())
    assert rec["request_id"] == "msg_1" and rec["input_tokens"] == 10 and rec["output_tokens"] == 3
    assert len(rec["prompt_sha256"]) == 64


def test_bad_settings_do_not_break_rules_only_runs(mem, monkeypatch):
    tid = _failed_refund_run(mem)
    monkeypatch.setenv("TDN_JUDGE_MODE", "nonsense")
    monkeypatch.setenv("TDN_JUDGE_WEAK", "abc")
    assert analyze(mem.trace(tid), mem.blobs, judge=None)["findings"]  # no judge: settings never read
    with pytest.raises(ValueError, match="TDN_JUDGE_WEAK"):
        J.weak()
