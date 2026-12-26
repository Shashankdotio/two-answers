"""Provider-agnostic LLM interface.

The planning workflow only knows about the types in this module. Everything
specific to a vendor (URLs, request fields, error shapes) lives in an adapter.
"""

import json
import os
from dataclasses import dataclass, field
from typing import Literal, Protocol

ErrorKind = Literal[
    "not_configured",   # no provider / key / model configured
    "auth",             # key rejected
    "model_unavailable",  # model removed, renamed, or not accessible
    "rate_limited",     # per-minute style limit; retry later
    "quota_exhausted",  # daily/monthly quota used up
    "timeout",
    "provider_error",   # 5xx, network failure, anything else upstream
    "bad_response",     # reached the model but output unusable (e.g. invalid JSON)
]

# How the adapter asks the provider for structured output.
StructuredMode = Literal["json_schema_strict", "json_schema", "json_object", "prompt_only"]
STRUCTURED_MODES: tuple[str, ...] = ("json_schema_strict", "json_schema", "json_object", "prompt_only")


class LlmError(Exception):
    """Normalised provider failure. ``message`` is safe to show to users: it
    never contains provider response bodies, URLs with credentials, or keys."""

    def __init__(self, kind: ErrorKind, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retry_after = retry_after


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class LlmRequest:
    messages: list[Message]
    json_schema: dict                 # JSON Schema of the expected object
    schema_name: str = "response"
    max_output_tokens: int = 1200
    temperature: float | None = None  # None = the configured LLM_TEMPERATURE


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class LlmResponse:
    text: str                          # the model's JSON text (reasoning removed)
    model: str
    usage: Usage = field(default_factory=Usage)
    finish_reason: str | None = None


class LlmProvider(Protocol):
    """What the rest of the application may rely on."""

    name: str
    model: str
    structured_mode: str

    def generate(self, request: LlmRequest) -> LlmResponse:
        """Return the model's JSON text or raise LlmError."""

    def list_models(self) -> list[str] | None:
        """Model ids visible to this key, or None if the provider can't say."""


def _float_env(name: str, default: float, minimum: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value >= minimum else default


@dataclass(frozen=True)
class LlmConfig:
    """Everything configurable by environment variables. No secrets are logged:
    ``__repr__`` hides the key."""

    provider: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    timeout_seconds: float = 20.0
    max_output_tokens: int = 1200
    temperature: float = 0.2
    structured_mode: str = ""          # empty = provider preset default
    max_tokens_param: str = ""         # empty = provider preset default
    extra_params: dict = field(default_factory=dict)

    @property
    def key_set(self) -> bool:
        return bool(self.api_key)

    @classmethod
    def from_env(cls) -> "LlmConfig":
        provider = os.environ.get("LLM_PROVIDER", "").strip().lower()
        extra: dict = {}
        raw_extra = os.environ.get("LLM_EXTRA_PARAMS", "").strip()
        if raw_extra:
            try:
                parsed = json.loads(raw_extra)
                if isinstance(parsed, dict):
                    extra = parsed
            except json.JSONDecodeError:
                extra = {}
        # One explicit key variable. Only the configured provider's own alias
        # is accepted; keys for other providers are never consulted.
        key = os.environ.get("LLM_API_KEY", "").strip()
        if not key and provider == "groq":
            key = os.environ.get("GROQ_API_KEY", "").strip()
        return cls(
            provider=provider,
            model=os.environ.get("LLM_MODEL", "").strip(),
            api_key=key,
            base_url=os.environ.get("LLM_BASE_URL", "").strip().rstrip("/"),
            timeout_seconds=_float_env("LLM_TIMEOUT_SECONDS", 20.0, 1.0),
            max_output_tokens=int(_float_env("LLM_MAX_OUTPUT_TOKENS", 1200, 64)),
            temperature=_float_env("LLM_TEMPERATURE", 0.2, 0.0),
            structured_mode=os.environ.get("LLM_STRUCTURED_MODE", "").strip().lower(),
            max_tokens_param=os.environ.get("LLM_MAX_TOKENS_PARAM", "").strip(),
            extra_params=extra,
        )
