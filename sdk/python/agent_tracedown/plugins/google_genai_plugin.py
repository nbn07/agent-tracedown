"""Google Gen AI SDK (``google-genai``), Gemini models.

    client = tdn.plugins.instrument("google-genai", genai.Client())

Wraps ``client.models.generate_content``; duck-typed, so the google-genai package
is not imported (the SDK stays importable without it).
"""
from __future__ import annotations

from typing import Any

from .. import tracer
from . import Plugin, register


class GoogleGenAIPlugin(Plugin):
    name = "google-genai"
    provider = "gcp.gemini"

    def instrument(self, client: Any) -> Any:
        models = client.models
        if getattr(models, "_abx_original", None):
            return client
        original = models.generate_content
        provider = self.provider

        def generate_content(*args: Any, **kwargs: Any) -> Any:
            contents = _jsonable(kwargs.get("contents"))
            model = kwargs.get("model", "unknown")

            def call(prompt, model, **_):
                kw = dict(kwargs, model=model, contents=prompt)
                return _normalize(original(*args, **kw))

            return tracer.llm_call(call, prompt=contents, model=model, provider=provider)

        models._abx_original = original
        models.generate_content = generate_content
        return client

    def uninstrument(self, client: Any) -> None:
        models = client.models
        if getattr(models, "_abx_original", None):
            models.generate_content = models._abx_original
            models._abx_original = None


def _jsonable(value: Any) -> Any:
    """Plain dicts/lists so the recorded prompt is JSON-safe and replayable."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", exclude_none=True)
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


def _normalize(resp: Any) -> Any:
    """Turn a GenerateContentResponse into {text, tool_calls, usage, finish_reason}."""
    if isinstance(resp, dict):
        return resp
    candidates = getattr(resp, "candidates", None) or []
    candidate = candidates[0] if candidates else None
    finish = getattr(candidate, "finish_reason", None)
    usage = getattr(resp, "usage_metadata", None)
    return {
        "text": getattr(resp, "text", None),
        "tool_calls": [
            {"name": fc.name, "arguments": _jsonable(fc.args)}
            for fc in (getattr(resp, "function_calls", None) or [])
        ],
        "finish_reason": getattr(finish, "name", None) or (str(finish) if finish is not None else None),
        "usage": {
            "input_tokens": getattr(usage, "prompt_token_count", None),
            "output_tokens": getattr(usage, "candidates_token_count", None),
        } if usage else None,
    }


register(GoogleGenAIPlugin())
