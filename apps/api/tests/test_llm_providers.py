"""Provider layer: configuration, registry, the OpenAI-compatible adapter, error mapping."""

import json
import logging

import httpx
import pytest

from app.llm import LlmConfig, LlmError, LlmRequest, Message, MockProvider, create_provider, known_providers
from app.llm.base import STRUCTURED_MODES
from app.llm.openai_compat import OpenAICompatProvider, _extract_json

SECRET = "sk-test-SECRET-KEY-123"
SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"], "additionalProperties": False}


def request(max_tokens=100) -> LlmRequest:
    return LlmRequest(
        messages=[Message("system", "SYS"), Message("user", "hello")],
        json_schema=SCHEMA, schema_name="thing", max_output_tokens=max_tokens,
    )


def provider_with(handler, **config_overrides) -> OpenAICompatProvider:
    config = LlmConfig(provider="groq", model="m", api_key=SECRET, **config_overrides)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatProvider(
        config, name="groq", base_url="https://llm.example/v1", structured_mode="json_schema_strict",
        max_tokens_param="max_completion_tokens", default_extra={"reasoning_effort": "none"}, client=client,
    )


def ok_body(content='{"a": "x"}', **extra) -> dict:
    return {"model": "m-1", "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7}, **extra}


# ---------- configuration ----------

def test_config_from_env_and_key_is_hidden(monkeypatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "Groq")
    monkeypatch.setenv("LLM_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setenv("LLM_API_KEY", SECRET)
    monkeypatch.setenv("LLM_EXTRA_PARAMS", '{"top_p": 0.8}')
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "abc")
    config = LlmConfig.from_env()
    assert config.provider == "groq" and config.model == "qwen/qwen3.8-27b"
    assert config.timeout_seconds == 20.0 and config.extra_params == {"top_p": 0.8}
    assert SECRET not in repr(config) and SECRET not in str(config)


def test_groq_key_alias_only_applies_to_groq(monkeypatch) -> None:
    for name in ("LLM_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    assert LlmConfig.from_env().api_key == "groq-key"
    monkeypatch.setenv("LLM_PROVIDER", "openai")        # never borrows another provider's key
    assert LlmConfig.from_env().api_key == ""
    monkeypatch.setenv("OPENAI_API_KEY", "other")       # unrelated variables are never read
    assert LlmConfig.from_env().api_key == ""
    monkeypatch.setenv("LLM_API_KEY", "explicit")
    assert LlmConfig.from_env().api_key == "explicit"


# ---------- registry ----------

@pytest.mark.parametrize("config, kind, text", [
    (LlmConfig(), "not_configured", "LLM_PROVIDER"),
    (LlmConfig(provider="nope", model="m", api_key="k"), "not_configured", "Unknown"),
    (LlmConfig(provider="groq", api_key="k"), "not_configured", "LLM_MODEL"),
    (LlmConfig(provider="groq", model="m"), "not_configured", "API key"),
    (LlmConfig(provider="openai_compatible", model="m", api_key="k"), "not_configured", "LLM_BASE_URL"),
    (LlmConfig(provider="groq", model="m", api_key="k", structured_mode="weird"), "not_configured", "LLM_STRUCTURED_MODE"),
])
def test_registry_rejects_incomplete_configuration(config, kind, text) -> None:
    with pytest.raises(LlmError) as excinfo:
        create_provider(config)
    assert excinfo.value.kind == kind and text in excinfo.value.message


def test_registry_presets_and_overrides() -> None:
    groq = create_provider(LlmConfig(provider="groq", model="m", api_key="k"))
    assert groq.name == "groq" and groq.structured_mode == "json_schema_strict"
    assert groq._base_url == "https://api.groq.com/openai/v1"
    assert groq._max_tokens_param == "max_completion_tokens" and groq._extra == {"reasoning_effort": "none"}
    custom = create_provider(LlmConfig(provider="openai_compatible", model="m", api_key="k",
                                       base_url="https://x.test/v1", structured_mode="prompt_only",
                                       max_tokens_param="max_tokens", extra_params={"reasoning_effort": "low"}))
    assert custom._base_url == "https://x.test/v1" and custom.structured_mode == "prompt_only"
    assert custom._extra == {"reasoning_effort": "low"}          # env overrides the preset
    assert create_provider(LlmConfig(provider="ollama", model="m")).name == "ollama"   # keyless
    assert isinstance(create_provider(LlmConfig(provider="mock")), MockProvider)


def test_every_documented_provider_is_registered() -> None:
    assert {"groq", "openai", "openrouter", "gemini", "ollama", "openai_compatible", "mock"} <= set(known_providers())
    assert set(STRUCTURED_MODES) == {"json_schema_strict", "json_schema", "json_object", "prompt_only"}


# ---------- request building ----------

def test_request_shape_for_strict_json_schema() -> None:
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["headers"], seen["body"] = str(req.url), req.headers, json.loads(req.content)
        return httpx.Response(200, json=ok_body())

    response = provider_with(handler, max_output_tokens=1200).generate(request(321))
    body = seen["body"]
    assert seen["url"] == "https://llm.example/v1/chat/completions"
    assert seen["headers"]["authorization"] == f"Bearer {SECRET}"
    assert body["model"] == "m" and body["max_completion_tokens"] == 321 and body["reasoning_effort"] == "none"
    assert body["response_format"] == {"type": "json_schema", "json_schema": {"name": "thing", "strict": True, "schema": SCHEMA}}
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert response.text == '{"a": "x"}' and response.model == "m-1"
    assert (response.usage.input_tokens, response.usage.output_tokens) == (11, 7)


def test_json_object_and_prompt_only_modes_put_the_schema_in_the_prompt() -> None:
    bodies = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json=ok_body())

    for mode in ("json_object", "prompt_only"):
        p = provider_with(handler)
        p.structured_mode = mode
        p.generate(request())
    assert bodies[0]["response_format"] == {"type": "json_object"}
    assert "response_format" not in bodies[1]
    for body in bodies:
        assert '"additionalProperties":false' in body["messages"][0]["content"]
        assert body["messages"][0]["content"].startswith("SYS")


@pytest.mark.parametrize("content, expected", [
    ('<think>hmm {"a": 1}</think>{"a": "x"}', '{"a": "x"}'),
    ('```json\n{"a": "x"}\n```', '{"a": "x"}'),
    ('Here you go: {"a": "x"} thanks', '{"a": "x"}'),
    ("not json at all", "not json at all"),
])
def test_reasoning_and_fences_are_stripped(content, expected) -> None:
    assert _extract_json(content) == expected


# ---------- error mapping ----------

def error_response(status: int, message: str = "", code: str = "", headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json={"error": {"message": message, "code": code}}, headers=headers or {})


@pytest.mark.parametrize("response, kind", [
    (error_response(401, "Invalid API Key"), "auth"),
    (error_response(403, "forbidden"), "auth"),
    (error_response(404, "nope"), "model_unavailable"),
    (error_response(400, "The model `m` does not exist or you do not have access to it."), "model_unavailable"),
    (error_response(400, "The model has been decommissioned", "model_decommissioned"), "model_unavailable"),
    (error_response(400, "Failed to generate JSON", "json_validate_failed"), "bad_response"),
    (error_response(422, "schema invalid"), "bad_response"),
    (error_response(429, "Rate limit reached for tokens per minute (TPM)", "rate_limit_exceeded", {"retry-after": "12"}), "rate_limited"),
    (error_response(429, "Rate limit reached ... tokens per day (TPD)", "rate_limit_exceeded"), "quota_exhausted"),
    (error_response(429, "You exceeded your current quota", "insufficient_quota"), "quota_exhausted"),
    (error_response(500, "boom"), "provider_error"),
    (httpx.Response(503, text="<html>down</html>"), "provider_error"),
    (httpx.Response(200, text="not json"), "bad_response"),
    (httpx.Response(200, json={"choices": []}), "bad_response"),
])
def test_http_failures_map_to_normalised_kinds(response, kind) -> None:
    with pytest.raises(LlmError) as excinfo:
        provider_with(lambda req: response).generate(request())
    assert excinfo.value.kind == kind


def test_retry_after_is_parsed() -> None:
    handler = lambda req: error_response(429, "tokens per minute", headers={"retry-after": "12"})  # noqa: E731
    with pytest.raises(LlmError) as excinfo:
        provider_with(handler).generate(request())
    assert excinfo.value.retry_after == 12


def test_timeouts_and_network_errors() -> None:
    def timeout(req):
        raise httpx.ReadTimeout("slow", request=req)

    def refused(req):
        raise httpx.ConnectError("refused", request=req)

    with pytest.raises(LlmError) as excinfo:
        provider_with(timeout).generate(request())
    assert excinfo.value.kind == "timeout"
    with pytest.raises(LlmError) as excinfo:
        provider_with(refused).generate(request())
    assert excinfo.value.kind == "provider_error"


def test_errors_and_logs_never_contain_keys_or_provider_text(caplog) -> None:
    leak = "PROVIDER-BODY-TEXT-WITH-DETAILS"
    handler = lambda req: error_response(500, leak)  # noqa: E731
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(LlmError) as excinfo:
            provider_with(handler).generate(request())
    for text in (str(excinfo.value), excinfo.value.message, caplog.text):
        assert SECRET not in text and leak not in text


# ---------- model listing ----------

def test_list_models_variants() -> None:
    listing = lambda req: httpx.Response(200, json={"data": [{"id": "b"}, {"id": "a"}]})  # noqa: E731
    assert provider_with(listing).list_models() == ["a", "b"]
    assert provider_with(lambda req: httpx.Response(404)).list_models() is None
    with pytest.raises(LlmError) as excinfo:
        provider_with(lambda req: httpx.Response(401, json={})).list_models()
    assert excinfo.value.kind == "auth"


# ---------- mock provider ----------

def test_mock_provider_scripting() -> None:
    mock = MockProvider(['{"a": "1"}', LlmError("rate_limited", "slow down"), lambda req: '{"a": "2"}'])
    assert mock.generate(request()).text == '{"a": "1"}'
    with pytest.raises(LlmError):
        mock.generate(request())
    assert mock.generate(request()).text == '{"a": "2"}'
    with pytest.raises(LlmError):          # exhausted script
        mock.generate(request())
    assert len(mock.requests) == 4
