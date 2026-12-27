import asyncio
import json

import pytest

import agent_tracedown as tdn
from agent_tracedown.redaction import default_redactor, redact_text


@pytest.fixture()
def mem():
    exporter = tdn.MemoryExporter()
    tdn.init(project="test", exporter=exporter)
    return exporter


def _root(spans):
    return next(s for s in spans if s["parent_span_id"] is None)


def test_run_captures_steps_tree_and_otel_attributes(mem):
    with tdn.run("Bot", input="hi") as run:
        with tdn.agent("Planner"):
            tdn.llm_call(lambda p, **_: {"text": "ok", "usage": {"input_tokens": 5, "output_tokens": 1}},
                         prompt="hi", model="m1", context_limit=10)
            tdn.tool_call("echo", {"x": 1}, lambda x: x)
        run.output("done")
    spans = mem.trace(run.trace_id)
    assert [s["attributes"]["tdn.step"] for s in spans] == [1, 2, 3, 0]  # root span is exported last
    root = _root(spans)
    assert root["attributes"]["tdn.run.outcome"] == "success"
    assert root["attributes"]["gen_ai.operation.name"] == "invoke_agent"
    llm = next(s for s in spans if s["kind"] == "llm")
    assert llm["attributes"]["gen_ai.operation.name"] == "chat"
    assert llm["attributes"]["gen_ai.usage.input_tokens"] == 5
    assert llm["attributes"]["tdn.llm.context_utilization"] == 0.5
    assert llm["attributes"]["tdn.agent.name"] == "Planner"
    planner = next(s for s in spans if s["name"] == "invoke_agent Planner")
    assert llm["parent_span_id"] == planner["span_id"]
    assert json.loads(mem.blobs[root["output_digest"]]) == "done"


def test_tool_schema_validation_marks_error_and_raises(mem):
    schema = {"required": ["start"], "properties": {"start": {"type": "string", "format": "date-time"}}}
    with pytest.raises(tdn.ToolError):
        with tdn.run("Bot"):
            tdn.tool_call("cal", {"start": "Friday"}, lambda start: None, schema=schema)
    spans = mem.spans
    tool = next(s for s in spans if s["kind"] == "tool")
    assert tool["status"]["code"] == "ERROR"
    assert tool["attributes"]["tdn.tool.args_valid"] is False
    assert "ISO-8601" in tool["status"]["message"]
    assert _root(spans)["attributes"]["tdn.run.outcome"] == "failure"


def test_calls_outside_a_run_are_untraced_but_work(mem):
    assert tdn.tool_call("t", {"a": 2}, lambda a: a * 2) == 4
    assert mem.spans == []


def test_identical_payloads_are_stored_once(mem):
    with tdn.run("Bot"):
        for _ in range(3):
            tdn.llm_call(lambda p, **_: "same", prompt="same prompt", model="m")
    assert len(mem.blobs) == 2  # prompt + output, deduplicated by digest


def test_redaction_and_capture_off():
    exporter = tdn.MemoryExporter()
    tdn.init(exporter=exporter, redact=default_redactor)
    with tdn.run("Bot", input="mail me at ana@example.com, key sk-abcdefghijklmnopqrstu"):
        pass
    text = " ".join(exporter.blobs.values())
    assert "ana@example.com" not in text and "[EMAIL]" in text and "[API_KEY]" in text

    exporter2 = tdn.MemoryExporter()
    tdn.init(exporter=exporter2, capture_content=False)
    with tdn.run("Bot", input="secret"):
        pass
    assert exporter2.blobs == {} and exporter2.spans[0]["input_digest"].startswith("sha256:")


def test_redaction_covers_jwt_ip_and_iban():
    jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3AA"
    assert redact_text(f"tok {jwt}") == "tok [JWT]"
    # Near misses: a lone header segment and a two-segment string are not JWTs.
    assert redact_text("eyJhbGciOiJIUzI1NiJ9") == "eyJhbGciOiJIUzI1NiJ9"
    assert redact_text("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0") == "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0"

    assert redact_text("from 192.168.1.10 and 10.0.0.255") == "from [IP] and [IP]"
    # Near misses: an out-of-range octet and a three-part string are not IPv4.
    assert redact_text("300.1.2.3") == "300.1.2.3"
    assert redact_text("1.2.3") == "1.2.3"
    # Chosen rule (see redaction.py): a dotted quad with all octets in 0-255 is
    # treated as an IP even when it could be a version number.
    assert redact_text("1.2.3.4") == "[IP]"

    assert redact_text("iban GB29 NWBK 6016 1331 9268 19") == "iban [IBAN]"
    assert redact_text("iban DE89370400440532013000") == "iban [IBAN]"
    # Near misses: too short to be an IBAN.
    assert redact_text("GB29 NWBK") == "GB29 NWBK"
    assert redact_text("DE89 3704") == "DE89 3704"


def _agent(llm_fn):
    with tdn.run("Bot", input="q") as run:
        a = tdn.llm_call(llm_fn, prompt="q", model="m")
        b = tdn.tool_call("lookup", {"key": a}, lambda key: {"value": key.upper()})
        run.output(b["value"])
        return run.trace_id


def test_exact_replay_serves_every_step_from_the_recording(mem):
    tid = _agent(lambda p, **_: "alpha")
    bundle = {"spans": mem.trace(tid), "blobs": dict(mem.blobs)}
    calls = []
    with tdn.replay(bundle, mode="exact"):
        new = _agent(lambda p, **_: calls.append(1) or "SHOULD NOT RUN")
    root = _root(mem.trace(new))
    assert calls == []
    assert root["attributes"]["tdn.replay.of"] == tid
    assert root["attributes"]["tdn.replay.recorded_steps"] == [1, 2]
    assert json.loads(mem.blobs[root["output_digest"]]) == "ALPHA"


def test_swap_replay_runs_llm_live_and_tools_diverge_when_inputs_change(mem):
    tid = _agent(lambda p, **_: "alpha")
    bundle = {"spans": mem.trace(tid), "blobs": dict(mem.blobs)}
    with tdn.replay(bundle, mode="swap", overrides={"model": "m2", "llm_fn": lambda p, **_: "beta"}):
        new = _agent(lambda p, **_: "alpha")
    spans = mem.trace(new)
    root = _root(spans)
    assert root["attributes"]["tdn.replay.live_steps"] == [1, 2]
    assert root["attributes"]["tdn.replay.first_divergence"] == 2
    assert next(s for s in spans if s["kind"] == "llm")["attributes"]["gen_ai.request.model"] == "m2"
    assert json.loads(mem.blobs[root["output_digest"]]) == "BETA"


def test_exact_replay_detects_changed_agent_code(mem):
    tid = _agent(lambda p, **_: "alpha")
    bundle = {"spans": mem.trace(tid), "blobs": dict(mem.blobs)}

    def changed():
        with tdn.run("Bot", input="q"):
            tdn.llm_call(lambda p, **_: "x", prompt="a different prompt", model="m")

    with tdn.replay(bundle, mode="exact"), pytest.raises(tdn.ReplayDivergence):
        changed()


def test_otlp_export_shape(mem):
    with tdn.run("Bot") as run:
        tdn.tool_call("t", {}, lambda: 1)
    body = tdn.to_otlp_json(mem.trace(run.trace_id))
    spans = body["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert {s["name"] for s in spans} == {"invoke_agent Bot", "execute_tool t"}
    tool = next(s for s in spans if s["name"] == "execute_tool t")
    keys = {a["key"] for a in tool["attributes"]}
    assert {"gen_ai.operation.name", "gen_ai.tool.name", "tdn.kind"} <= keys


def test_openai_plugin_wraps_client(mem):
    class Completions:
        def create(self, **kw):
            return {"text": f"echo {kw['messages'][0]['content']}", "usage": {"input_tokens": 3, "output_tokens": 2}}

    class Chat:
        completions = Completions()

    class Client:
        chat = Chat()

    client = tdn.plugins.instrument("openai", Client())
    with tdn.run("Bot"):
        out = client.chat.completions.create(model="gpt-x", messages=[{"role": "user", "content": "hi"}])
    assert out["text"] == "echo hi"
    llm = next(s for s in mem.spans if s["kind"] == "llm")
    assert llm["attributes"]["gen_ai.provider.name"] == "openai"
    assert llm["attributes"]["gen_ai.request.model"] == "gpt-x"


def test_google_genai_plugin_wraps_client(mem):
    class Response:
        text = "hello there"
        candidates = []
        function_calls = None

        class usage_metadata:
            prompt_token_count = 4
            candidates_token_count = 3

    class Models:
        def generate_content(self, **kw):
            assert kw["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}]
            return Response()

    class Client:
        models = Models()

    client = tdn.plugins.instrument("google-genai", Client())
    with tdn.run("Bot"):
        out = client.models.generate_content(
            model="gemini-x", contents=[{"role": "user", "parts": [{"text": "hi"}]}])
    assert out["text"] == "hello there"
    llm = next(s for s in mem.spans if s["kind"] == "llm")
    assert llm["attributes"]["gen_ai.provider.name"] == "gcp.gemini"
    assert llm["attributes"]["gen_ai.request.model"] == "gemini-x"
    assert llm["attributes"]["gen_ai.usage.input_tokens"] == 4
    assert llm["attributes"]["gen_ai.usage.output_tokens"] == 3


def test_google_genai_plugin_maps_candidate_and_function_call(mem):
    class FinishReason:
        name = "STOP"

    class Candidate:
        finish_reason = FinishReason()

    class FunctionCall:
        name = "get_weather"
        args = {"city": "Paris"}

    class Response:
        text = None
        candidates = [Candidate()]
        function_calls = [FunctionCall()]
        usage_metadata = None

    class Models:
        def generate_content(self, **kw):
            return Response()

    class Client:
        models = Models()

    client = tdn.plugins.instrument("google-genai", Client())
    with tdn.run("Bot"):
        out = client.models.generate_content(model="gemini-x", contents="weather?")
    assert out["finish_reason"] == "STOP"
    assert out["tool_calls"] == [{"name": "get_weather", "arguments": {"city": "Paris"}}]
    assert out["usage"] is None


def test_google_genai_plugin_records_system_instruction_and_temperature(mem):
    seen = {}

    class Response:
        text = "ok"
        candidates = []
        function_calls = None
        usage_metadata = None

    class Models:
        def generate_content(self, **kw):
            seen.update(kw)
            return Response()

    class Client:
        models = Models()

    client = tdn.plugins.instrument("google-genai", Client())
    config = {"temperature": 0.2, "system_instruction": "Be terse."}
    with tdn.run("Bot"):
        client.models.generate_content(model="gemini-x", contents="hi", config=config)
    assert seen["config"] == config
    llm = next(s for s in mem.spans if s["kind"] == "llm")
    assert llm["attributes"]["gen_ai.request.temperature"] == 0.2
    prompt = json.loads(mem.blobs[llm["input_digest"]])
    assert prompt == {"contents": "hi", "system_instruction": "Be terse."}


def test_declare_tools_keeps_side_effects_flag():
    """A tool declared read-only must stay read-only for root-cause analysis."""
    mem = tdn.MemoryExporter()
    tdn.init(project="t", exporter=mem)
    t = tdn.ManualTrace("Browser")
    t.declare_tools([{"name": "web_browse", "side_effects": False}, {"name": "book_flight"}])
    t.finish()
    root = next(s for s in mem.spans if s["parent_span_id"] is None)
    tools = {x["name"]: x for x in root["attributes"]["tdn.tools.available"]}
    assert tools["web_browse"]["side_effects"] is False and "side_effects" not in tools["book_flight"]


def test_exact_replay_of_a_failed_tool_raises_the_recorded_error(mem):
    calls = []

    def flaky(**kw):
        calls.append(kw)
        raise ConnectionError("calendar API timed out")

    def agent():
        with tdn.run("Bot") as run:
            try:
                tdn.tool_call("book", {"x": 1}, flaky)
            except Exception as exc:  # the agent handles the error and tells the user
                run.output(f"sorry: {exc}")
            return run.trace_id

    tid = agent()
    bundle = {"spans": mem.trace(tid), "blobs": dict(mem.blobs)}
    with tdn.replay(bundle, mode="exact"):
        nid = agent()
    assert len(calls) == 1, "the tool did not run again"
    root = lambda t: next(s for s in mem.trace(t) if s["parent_span_id"] is None)
    assert root(nid)["output_digest"] == root(tid)["output_digest"]



def test_traced_run_records_sync_call_and_preserves_metadata(mem):
    @tdn.traced_run("EchoBot", environment="test")
    def answer(question):
        """Return the question unchanged."""
        return question

    assert answer.__name__ == "answer"
    assert answer.__doc__ == "Return the question unchanged."
    assert answer("hello") == "hello"
    root = _root(mem.spans)
    assert json.loads(mem.blobs[root["input_digest"]]) == "hello"
    assert json.loads(mem.blobs[root["output_digest"]]) == "hello"
    assert root["attributes"]["tdn.environment"] == "test"


def test_traced_run_marks_sync_exception_failed_and_reraises(mem):
    @tdn.traced_run("FailingBot")
    def fail(question):
        raise ValueError("bad input")

    with pytest.raises(ValueError, match="bad input"):
        fail("invalid")
    root = _root(mem.spans)
    assert root["attributes"]["tdn.run.outcome"] == "failure"
    assert root["status"]["code"] == "ERROR"
    assert json.loads(mem.blobs[root["input_digest"]]) == "invalid"


def test_traced_run_records_async_call(mem):
    @tdn.traced_run("AsyncBot")
    async def answer(question):
        """Answer asynchronously."""
        return question.upper()

    result = asyncio.run(answer("hello"))
    assert result == "HELLO"
    assert answer.__name__ == "answer"
    assert answer.__doc__ == "Answer asynchronously."
    root = _root(mem.spans)
    assert json.loads(mem.blobs[root["input_digest"]]) == "hello"
    assert json.loads(mem.blobs[root["output_digest"]]) == "HELLO"


def test_traced_run_skips_self(mem):
    class Bot:
        @tdn.traced_run("Bot")
        def answer(self, question):
            return question.upper()

    bot = Bot()
    assert bot.answer("hello") == "HELLO"
    assert Bot.answer(self=bot, question="again") == "AGAIN"
    assert [json.loads(mem.blobs[span["input_digest"]]) for span in mem.spans] == ["hello", "again"]


def test_traced_run_skips_cls(mem):
    class Bot:
        @classmethod
        @tdn.traced_run("Bot")
        def answer(cls, question):
            return question.upper()

    assert Bot.answer("hello") == "HELLO"
    assert json.loads(mem.blobs[_root(mem.spans)["input_digest"]]) == "hello"


def test_traced_run_records_async_method_keyword_input(mem):
    class Bot:
        @tdn.traced_run("Bot")
        async def answer(self, *, question):
            return question.upper()

    assert asyncio.run(Bot().answer(question="hello")) == "HELLO"
    assert json.loads(mem.blobs[_root(mem.spans)["input_digest"]]) == "hello"


def test_traced_run_method_without_input(mem):
    class Bot:
        @tdn.traced_run("Bot")
        def status(self):
            return "ready"

    assert Bot().status() == "ready"
    assert _root(mem.spans)["input_digest"] is None


def test_traced_run_preserves_keyword_order_for_plain_functions(mem):
    @tdn.traced_run("Bot")
    def answer(language, question):
        return f"{language}: {question}"

    assert answer(question="hello", language="en") == "en: hello"
    assert json.loads(mem.blobs[_root(mem.spans)["input_digest"]]) == "hello"


def test_traced_run_falls_back_for_uninspectable_callable(mem):
    class Bot:
        @property
        def __signature__(self):
            raise RuntimeError("signature unavailable")

        def __call__(self, question):
            return question.upper()

    answer = tdn.traced_run("Bot")(Bot())
    assert answer(question="hello") == "HELLO"
    assert json.loads(mem.blobs[_root(mem.spans)["input_digest"]]) == "hello"
