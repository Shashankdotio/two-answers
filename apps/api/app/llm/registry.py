"""Maps LLM_PROVIDER to an adapter. This is the only place that knows which
vendors exist.

To add a vendor that speaks the OpenAI protocol: add a PRESETS entry (or just
set LLM_PROVIDER=openai_compatible and LLM_BASE_URL).
To add a vendor with its own SDK/protocol: write a class implementing
``LlmProvider`` and add it to ADAPTERS.
"""

from collections.abc import Callable

from app.llm.base import STRUCTURED_MODES, LlmConfig, LlmError, LlmProvider
from app.llm.mock import MockProvider
from app.llm.openai_compat import OpenAICompatProvider

# Defaults for OpenAI-compatible vendors. Every field can be overridden by env.
PRESETS: dict[str, dict] = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "structured_mode": "json_schema_strict",
        "max_tokens_param": "max_completion_tokens",
        # Qwen 3.x on Groq: skip reasoning tokens to save the free-tier budget.
        "default_extra": {"reasoning_effort": "none"},
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "structured_mode": "json_schema",
        "max_tokens_param": "max_tokens",
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "structured_mode": "json_schema",
        "max_tokens_param": "max_tokens",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "structured_mode": "json_schema_strict",
        "max_tokens_param": "max_completion_tokens",
    },
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "structured_mode": "json_object",
        "max_tokens_param": "max_tokens",
    },
    "openai_compatible": {
        "base_url": "",  # must come from LLM_BASE_URL
        "structured_mode": "json_object",
        "max_tokens_param": "max_tokens",
    },
}

KEYLESS = {"mock", "ollama"}


def _mock(_config: LlmConfig) -> LlmProvider:
    return MockProvider()


# Adapters with their own protocol go here: name -> factory(config).
ADAPTERS: dict[str, Callable[[LlmConfig], LlmProvider]] = {"mock": _mock}


def known_providers() -> list[str]:
    return sorted(set(PRESETS) | set(ADAPTERS))


def create_provider(config: LlmConfig) -> LlmProvider:
    """Build the configured provider or raise LlmError('not_configured')."""
    name = config.provider
    if not name:
        raise LlmError("not_configured", "No AI provider is configured (LLM_PROVIDER is empty).")
    if name in ADAPTERS:
        return ADAPTERS[name](config)
    preset = PRESETS.get(name)
    if preset is None:
        raise LlmError("not_configured", f"Unknown LLM_PROVIDER '{name}'. Known: {', '.join(known_providers())}.")
    if not config.model:
        raise LlmError("not_configured", "LLM_MODEL is not set.")
    if not config.api_key and name not in KEYLESS:
        raise LlmError("not_configured", "No API key is configured for the AI provider.")
    base_url = config.base_url or preset["base_url"]
    if not base_url:
        raise LlmError("not_configured", "LLM_BASE_URL is required for this provider.")
    mode = config.structured_mode or preset["structured_mode"]
    if mode not in STRUCTURED_MODES:
        raise LlmError("not_configured", f"LLM_STRUCTURED_MODE must be one of {', '.join(STRUCTURED_MODES)}.")
    return OpenAICompatProvider(
        config,
        name=name,
        base_url=base_url,
        structured_mode=mode,
        max_tokens_param=config.max_tokens_param or preset["max_tokens_param"],
        default_extra=preset.get("default_extra"),
    )


def provider_from_env() -> LlmProvider:
    return create_provider(LlmConfig.from_env())
