# LLM providers

TwoAnswers talks to a language model only to **plan** an analysis (interpretation, SQL, proposed
rules). Everything that decides correctness is deterministic and never calls a model.

All provider-specific code lives in `apps/api/app/llm/`. The planning workflow
(`plan_workflow.py`), prompts, profiling, validation and the evaluation engine only see:

- `LlmProvider.generate(LlmRequest) -> LlmResponse`  (messages + JSON Schema in, JSON text + usage out)
- `LlmError(kind, message)`  with kinds `not_configured`, `auth`, `model_unavailable`, `rate_limited`,
  `quota_exhausted`, `timeout`, `provider_error`, `bad_response`

The JSON text is always validated again by our own Pydantic models, whichever provider produced it.
Messages in `LlmError` never contain provider response text, request URLs with credentials, or keys.

## Configuration

Environment variables (see `.env.example`):

| Variable | Meaning |
|---|---|
| `LLM_PROVIDER` | `groq`, `openai`, `openrouter`, `gemini`, `ollama`, `openai_compatible` (or `mock` for tests) |
| `LLM_MODEL` | Model id exactly as the provider spells it |
| `LLM_API_KEY` | Your key. For `groq` only, `GROQ_API_KEY` is also read. Keys for other providers are never consulted, and TwoAnswers never switches to a different key or provider by itself. |
| `LLM_BASE_URL` | Optional for presets, required for `openai_compatible` |
| `LLM_STRUCTURED_MODE` | `json_schema_strict`, `json_schema`, `json_object` or `prompt_only` (empty = preset default) |
| `LLM_MAX_TOKENS_PARAM` | `max_tokens` or `max_completion_tokens` (empty = preset default) |
| `LLM_EXTRA_PARAMS` | JSON object merged into the request body, for vendor knobs such as `{"reasoning_effort":"none"}` |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_TEMPERATURE` | Generation settings (planning requests always use temperature 0; `LLM_TEMPERATURE` applies to other calls) |

Structured-output modes, from strongest to weakest:

| Mode | What is sent | When to use |
|---|---|---|
| `json_schema_strict` | `response_format: json_schema` with `strict: true` (constrained decoding) | Provider supports it |
| `json_schema` | same without strict | Provider takes a schema but does not guarantee it |
| `json_object` | `response_format: json_object`; the schema is described in the prompt | JSON mode only |
| `prompt_only` | the schema is described in the prompt | No JSON mode at all |

Our schema uses only strings, enums, lists and objects (no unions, nulls, `$ref` or constraints), with every
field required, which is the subset strict modes accept. Nothing relies on the provider enforcing it.

## Which providers and models support what

| Provider / model | Structured output | Status |
|---|---|---|
| Groq `qwen/qwen3.8-27b` | `json_schema` strict and best-effort, JSON object | Per [Groq docs](https://console.groq.com/docs/structured-outputs) on 2026-12-25. **Preview model: can be discontinued at short notice.** Streaming and tool use are not supported together with structured outputs (we use neither). |
| Groq `openai/gpt-oss-20b`, `openai/gpt-oss-120b` | strict and best-effort | Per the same page; a documented fallback to try if Qwen is removed. Free-tier limits not verified. |
| OpenAI, Gemini (OpenAI-compatible endpoint), OpenRouter, Ollama | JSON schema or JSON object, depending on model | Presets exist and are covered by adapter tests with mocked HTTP. **Not verified against the live services**: run `python -m app.llm_check --full` with your key. |

Free-tier limits change. At the time of writing, Groq's pages disagree with each other for this model
(for example 10 requests/minute, 100 requests/day, 8K tokens/minute, 200K tokens/day on one page). Check
<https://console.groq.com/settings/limits> for your organization. Plan requests are kept small
(about 2-3K input tokens, at most 1.2K output tokens, at most two repair calls).

## Switching provider or model

1. Put the new key in `apps/api/.env` (or your deployment secrets) as `LLM_API_KEY`.
2. Change `LLM_PROVIDER` and `LLM_MODEL` (and `LLM_BASE_URL` for `openai_compatible`).
3. Run `cd apps/api && python3 -m app.llm_check --full`. It prints the configuration (the key only as
   `set` / `NOT SET`), whether the model is listed for your key, a tiny structured request, and a full
   plan of the built-in example.
4. Restart the API. The frontend and the evaluation engine need no change.

Examples:

```
# another model on Groq
LLM_PROVIDER=groq
LLM_MODEL=openai/gpt-oss-20b

# any OpenAI-compatible server
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://my-provider.example/v1
LLM_MODEL=their-model-id
LLM_API_KEY=...
LLM_STRUCTURED_MODE=json_object
```

## Adding a provider

**It speaks the OpenAI chat-completions protocol:** no code. Use `openai_compatible`, or add an entry to
`PRESETS` in `app/llm/registry.py` (base URL, default structured mode, max-tokens field, default extra params).

**It has its own SDK or protocol:** add one class and register it.

```python
# apps/api/app/llm/my_vendor.py
from app.llm.base import LlmConfig, LlmError, LlmRequest, LlmResponse, Usage

class MyVendorProvider:
    name = "myvendor"
    structured_mode = "json_schema"          # informational, shown by llm_check

    def __init__(self, config: LlmConfig) -> None:
        self.model = config.model
        ...                                   # build the vendor client from config.api_key etc.

    def generate(self, request: LlmRequest) -> LlmResponse:
        # request.messages, request.json_schema, request.max_output_tokens
        # Call the vendor, translate ITS errors into LlmError(kind, safe_message),
        # and return the model's JSON text in LlmResponse(text=..., model=..., usage=Usage(...)).
        ...

    def list_models(self) -> list[str] | None:
        return None                           # or the ids visible to this key
```

```python
# apps/api/app/llm/registry.py
ADAPTERS["myvendor"] = lambda config: MyVendorProvider(config)
```

Rules for adapters: never put keys, URLs with credentials or provider response bodies into an `LlmError`
message or a log line; map HTTP 401/403 to `auth`, unknown or retired models to `model_unavailable`, per-minute
limits to `rate_limited`, daily or billing limits to `quota_exhausted`, and invalid or schema-violating output
to `bad_response`. Then add the cases to `tests/test_llm_providers.py` using a mocked transport.

## Troubleshooting

| Symptom (`error.code` in the plan response) | Likely cause and fix |
|---|---|
| `AI_NOT_CONFIGURED` | `LLM_PROVIDER`, `LLM_MODEL` or the key is empty, or the API was started without `--env-file .env`. Run `python3 -m app.llm_check`. |
| `AI_AUTH_FAILED` | The key was rejected: wrong, revoked, or for a different provider. |
| `AI_MODEL_UNAVAILABLE` | The model was removed, renamed or your account has no access (Preview models get discontinued). Run `llm_check` to see whether it is listed, then change `LLM_MODEL`. |
| `AI_RATE_LIMITED` | A per-minute limit was hit. Wait a minute. The free Groq budget is small. |
| `AI_QUOTA_EXHAUSTED` | A daily or billing quota is used up. TwoAnswers never switches to a paid provider or another key. |
| `AI_TIMEOUT` / `AI_PROVIDER_ERROR` | Provider slow or down; raise `LLM_TIMEOUT_SECONDS` or retry later. |
| `AI_INVALID_RESPONSE` | The model did not return usable JSON after two repairs. Try `LLM_STRUCTURED_MODE=json_schema` or `json_object`, or a stronger model. |
| `AI_BUDGET_EXHAUSTED` | `TWOANSWERS_AI_DAILY_CALLS` reached for this process; raise it or wait until UTC midnight. |
| HTTP 429 from the plan endpoint itself | The per-IP limit (`TWOANSWERS_AI_RATE_LIMIT_*`). Raise it for local use. |
| Reasoning text in output | `<think>` blocks are stripped automatically. To switch reasoning off use `LLM_EXTRA_PARAMS` (for Groq presets `reasoning_effort` is already `none`). |

Server logs contain only error kinds and HTTP status codes, never prompts, data or keys.
