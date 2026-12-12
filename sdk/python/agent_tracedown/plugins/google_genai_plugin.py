"""Google Gen AI SDK (``google-genai``), Gemini models.

    client = tdn.plugins.instrument("google-genai", genai.Client())

Wraps ``client.models.generate_content``; duck-typed, so the google-genai package
is not imported (the SDK stays importable without it).

Not covered: ``client.models.generate_content_stream`` and the async ``client.aio``
API are not wrapped, so those calls are not recorded.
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
            config = kwargs.get("config")
            model = kwargs.get("model", "unknown")
            system = _jsonable(_config_get(config, "system_instruction"))
            temperature = _config_get(config, "temperature")
            prompt = {"contents": _jsonable(kwargs.get("contents"))}
            if system is not None:
                prompt["system_instruction"] = system

            def call(prompt, model, temperature=None, **_):
                contents = prompt["contents"] if isinstance(prompt, dict) and "contents" in prompt else prompt
                kw = dict(kwargs, model=model, contents=contents)
                changes = {}
                if temperature is not None and temperature != _config_get(config, "temperature"):
                    changes["temperature"] = temperature
                now_system = prompt.get("system_instruction") if isinstance(prompt, dict) else None
                if now_system != system:
                    changes["system_instruction"] = now_system
                if changes:
                    kw["config"] = _config_with(config, **changes)
                return _normalize(original(*args, **kw))

            return tracer.llm_call(call, prompt=prompt, model=model, provider=provider,
                                   temperature=temperature)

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


def _config_get(config: Any, name: str) -> Any:
    """Read a field from a GenerateContentConfig object or a plain dict config."""
    if config is None:
        return None
    if isinstance(config, dict):
        return config.get(name)
    return getattr(config, name, None)


def _config_with(config: Any, **changes: Any) -> Any:
    """A copy of ``config`` with ``changes`` applied, leaving the caller's object alone."""
    if config is None:
        return dict(changes)
    if isinstance(config, dict):
        return dict(config, **changes)
    return config.model_copy(update=changes)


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
