"""Adapter for any server that speaks the OpenAI chat-completions protocol
(Groq, OpenRouter, Gemini's compatible endpoint, OpenAI, Ollama, vLLM, ...).

Vendor differences are data, not code: base URL, structured-output mode, the
name of the max-tokens field and extra request fields come from the preset
and from environment variables.
"""

import json
import logging
import re

import httpx

from app.llm.base import LlmConfig, LlmError, LlmRequest, LlmResponse, Message, Usage

logger = logging.getLogger(__name__)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_QUOTA_HINTS = ("per day", "daily", "quota", "billing", "insufficient_quota", "exceeded your current")
_MODEL_HINTS = ("model", )
_MODEL_GONE = ("not found", "does not exist", "decommission", "deprecated", "not supported",
               "no longer", "unknown model", "invalid model", "not available", "access")


def _extract_json(text: str) -> str:
    """Remove reasoning markup and code fences; fall back to the outermost braces."""
    text = _THINK_RE.sub("", text).strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
    try:
        json.loads(text)
        return text
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return text[start : end + 1]
        return text


def _error_text(response: httpx.Response) -> str:
    try:
        body = response.json()
        error = body.get("error", body) if isinstance(body, dict) else {}
        if isinstance(error, dict):
            return f"{error.get('code', '')} {error.get('message', '')}".lower()
    except ValueError:
        pass
    return ""


class OpenAICompatProvider:
    def __init__(
        self,
        config: LlmConfig,
        *,
        name: str,
        base_url: str,
        structured_mode: str,
        max_tokens_param: str,
        default_extra: dict | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.name = name
        self.model = config.model
        self.structured_mode = structured_mode
        self._config = config
        self._base_url = base_url.rstrip("/")
        self._max_tokens_param = max_tokens_param
        self._extra = {**(default_extra or {}), **config.extra_params}
        self._client = client or httpx.Client(timeout=config.timeout_seconds)

    # ---- request building -------------------------------------------------
    def _messages(self, request: LlmRequest) -> list[Message]:
        messages = list(request.messages)
        if self.structured_mode in ("json_object", "prompt_only"):
            hint = (
                "Respond with ONE JSON object and nothing else, matching this JSON Schema:\n"
                + json.dumps(request.json_schema, separators=(",", ":"))
            )
            if messages and messages[0].role == "system":
                messages[0] = Message("system", messages[0].content + "\n\n" + hint)
            else:
                messages.insert(0, Message("system", hint))
        return messages

    def _body(self, request: LlmRequest) -> dict:
        body: dict = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in self._messages(request)],
            "temperature": self._config.temperature if request.temperature is None else request.temperature,
            self._max_tokens_param: request.max_output_tokens,
        }
        if self.structured_mode in ("json_schema_strict", "json_schema"):
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": request.schema_name,
                    "strict": self.structured_mode == "json_schema_strict",
                    "schema": request.json_schema,
                },
            }
        elif self.structured_mode == "json_object":
            body["response_format"] = {"type": "json_object"}
        body.update(self._extra)
        return body

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._config.api_key}", "Content-Type": "application/json"}

    # ---- error mapping ----------------------------------------------------
    @staticmethod
    def _http_error(response: httpx.Response) -> LlmError:
        status = response.status_code
        text = _error_text(response)
        if status in (401, 403):
            return LlmError("auth", "The AI provider rejected the configured API key.")
        if status == 429:
            retry_after = None
            try:
                retry_after = float(response.headers.get("retry-after", ""))
            except ValueError:
                pass
            if any(hint in text for hint in _QUOTA_HINTS):
                return LlmError("quota_exhausted", "The AI provider's usage quota is exhausted.", retry_after)
            return LlmError("rate_limited", "The AI provider is rate limiting requests.", retry_after)
        if status == 404 or (status in (400, 422) and "model" in text and any(h in text for h in _MODEL_GONE)):
            return LlmError("model_unavailable", "The configured AI model is not available.")
        if status in (400, 422):
            # Reached the model but it could not satisfy the schema (e.g. json_validate_failed).
            return LlmError("bad_response", "The AI provider could not produce a valid structured response.")
        return LlmError("provider_error", f"The AI provider returned an error (HTTP {status}).")

    # ---- public API -------------------------------------------------------
    def generate(self, request: LlmRequest) -> LlmResponse:
        try:
            response = self._client.post(
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=self._body(request),
                timeout=self._config.timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise LlmError("timeout", "The AI provider did not respond in time.") from exc
        except httpx.HTTPError as exc:
            logger.error("LLM transport error: %s", type(exc).__name__)
            raise LlmError("provider_error", "Could not reach the AI provider.") from exc

        if response.status_code != 200:
            error = self._http_error(response)
            logger.warning("LLM request failed: kind=%s status=%s", error.kind, response.status_code)
            raise error
        try:
            data = response.json()
            choice = data["choices"][0]
            content = choice["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LlmError("bad_response", "The AI provider returned an unexpected response shape.") from exc
        usage = data.get("usage") or {}
        return LlmResponse(
            text=_extract_json(str(content)),
            model=str(data.get("model") or self.model),
            usage=Usage(usage.get("prompt_tokens"), usage.get("completion_tokens")),
            finish_reason=choice.get("finish_reason"),
        )

    def list_models(self) -> list[str] | None:
        try:
            response = self._client.get(
                f"{self._base_url}/models", headers=self._headers(), timeout=self._config.timeout_seconds
            )
        except httpx.TimeoutException as exc:
            raise LlmError("timeout", "The AI provider did not respond in time.") from exc
        except httpx.HTTPError as exc:
            raise LlmError("provider_error", "Could not reach the AI provider.") from exc
        if response.status_code in (401, 403):
            raise LlmError("auth", "The AI provider rejected the configured API key.")
        if response.status_code != 200:
            return None  # many compatible servers don't implement /models
        try:
            return sorted(str(item["id"]) for item in response.json()["data"])
        except (ValueError, KeyError, TypeError):
            return None
