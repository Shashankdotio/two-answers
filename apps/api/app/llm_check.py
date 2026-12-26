"""Provider health check.

    cd apps/api
    python -m app.llm_check            # config, model availability, tiny structured request
    python -m app.llm_check --full     # also plan the built-in example (about 3K tokens)

Reads LLM_* from the environment, and from ./.env or --env-file when present
(variables already set win). Prints whether a key is set, never the key.
"""

import argparse
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, ValidationError

from app.llm import LlmConfig, LlmError, LlmRequest, Message, create_provider, known_providers


class _Ping(BaseModel):
    ok: bool
    word: str


_PING_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}, "word": {"type": "string"}},
    "required": ["ok", "word"],
    "additionalProperties": False,
}

STRUCTURED_HELP = {
    "json_schema_strict": "constrained decoding (schema is enforced by the provider)",
    "json_schema": "schema-guided JSON (best effort, validated by TwoAnswers)",
    "json_object": "JSON mode; the schema is described in the prompt and validated by TwoAnswers",
    "prompt_only": "prompt-only JSON; validated by TwoAnswers",
}


def load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip("'\"")
        os.environ.setdefault(key.strip(), value)


def _line(status: str, text: str) -> None:
    print(f"[{status:^4}] {text}")


def run(full: bool) -> int:
    config = LlmConfig.from_env()
    host = urlparse(config.base_url).netloc if config.base_url else "(preset default)"
    print("TwoAnswers LLM provider check")
    print(f"  provider        : {config.provider or '(not set)'}   (known: {', '.join(known_providers())})")
    print(f"  model           : {config.model or '(not set)'}")
    print(f"  base url host   : {host}")
    print(f"  api key         : {'set' if config.key_set else 'NOT SET'}")
    print(f"  timeout / tokens: {config.timeout_seconds}s / {config.max_output_tokens}")
    print()

    failures = 0
    try:
        provider = create_provider(config)
    except LlmError as exc:
        _line("FAIL", f"configuration: {exc.message}")
        return 1
    _line("OK", f"configuration accepted; structured mode = {provider.structured_mode} "
                f"({STRUCTURED_HELP.get(provider.structured_mode, '')})")

    try:
        models = provider.list_models()
        if models is None:
            _line("SKIP", "model listing: this provider does not expose /models")
        elif provider.model in models:
            _line("OK", f"model '{provider.model}' is available to this key ({len(models)} models listed)")
        else:
            failures += 1
            near = [m for m in models if provider.model.split("/")[-1][:4].lower() in m.lower()][:5]
            _line("FAIL", f"model '{provider.model}' is NOT listed for this key. Similar: {', '.join(near) or 'none'}")
    except LlmError as exc:
        failures += 1
        _line("FAIL", f"model listing: {exc.kind}: {exc.message}")
        if exc.kind == "auth":
            return 1

    started = time.monotonic()
    try:
        response = provider.generate(
            LlmRequest(
                messages=[
                    Message("system", "You reply with a single JSON object."),
                    Message("user", 'Return {"ok": true, "word": "pong"}.'),
                ],
                json_schema=_PING_SCHEMA,
                schema_name="ping",
                max_output_tokens=60,
            )
        )
        parsed = _Ping.model_validate_json(response.text)
        seconds = time.monotonic() - started
        _line("OK", f"structured request returned valid JSON in {seconds:.1f}s "
                    f"(ok={parsed.ok}, tokens in/out={response.usage.input_tokens}/{response.usage.output_tokens})")
    except LlmError as exc:
        failures += 1
        _line("FAIL", f"structured request: {exc.kind}: {exc.message}")
    except ValidationError:
        failures += 1
        _line("FAIL", "structured request: the reply was not valid JSON for the test schema. "
                      "Try LLM_STRUCTURED_MODE=json_object or prompt_only.")

    if full and failures == 0:
        from app.ai_budget import DailyBudget
        from app.demo_example import QUESTION, TABLES
        from app.ai_models import PlanRequest
        from app.plan_workflow import generate_plan
        from app.profiling import profile_tables

        # The built-in example is synthetic, so sharing its sample values is safe.
        profiled = profile_tables(PlanRequest(question=QUESTION, tables=TABLES, share_samples=True))
        if profiled.profile is None:
            _line("FAIL", "could not profile the built-in example")
            return 1
        result = generate_plan(PlanRequest(question=QUESTION, tables=TABLES), profiled.profile, provider, DailyBudget(5))
        ok = result.status == "READY_FOR_REVIEW"
        failures += 0 if ok else 1
        _line("OK" if ok else "FAIL", f"built-in example plan: status={result.status}, attempts={result.attempts}, "
                                       f"rules={len(result.rules)}" + (f", error={result.error.code}" if result.error else ""))

    print()
    print("Result:", "ALL CHECKS PASSED" if failures == 0 else f"{failures} CHECK(S) FAILED")
    return 0 if failures == 0 else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Check the configured LLM provider.")
    parser.add_argument("--env-file", default=".env", help="env file to read (default: ./.env if present)")
    parser.add_argument("--full", action="store_true", help="also plan the built-in example")
    args = parser.parse_args()
    load_env_file(Path(args.env_file))
    sys.exit(run(args.full))


if __name__ == "__main__":
    main()
