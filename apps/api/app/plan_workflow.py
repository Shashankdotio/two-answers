"""Plain-Python planning workflow:

    profile (done by the caller, in a worker)
      -> build prompt -> generate -> parse -> validate
      -> at most MAX_REPAIRS repair rounds (only for actionable problems) -> finalize

Never executes SQL. Provider-specific details never appear here; the only
things used from a provider are ``generate`` and the normalised ``LlmError``.
"""

import logging

from pydantic import ValidationError

from app.ai_budget import DailyBudget
from app.ai_models import LlmPlan, PlanRequest, PlanResponse, SchemaProfile, parse_llm_plan
from app.evaluation_models import EvaluationError
from app.group_rules import SchemaIndex
from app.llm.base import ErrorKind, LlmError, LlmProvider, LlmRequest
from app.plan_changes import repair_record
from app.plan_validation import PlanValidation, clip, validate_plan
from app.prompts import initial_messages, plan_json_schema, repair_messages

logger = logging.getLogger(__name__)

MAX_REPAIRS = 2
PLANNING_TEMPERATURE = 0.0      # planning wants the most repeatable output the provider can give
TRUNCATED_PROBLEM = (
    "The previous answer was cut off at the output-token limit, so it was incomplete. Return the complete JSON "
    "object again, shorter: a one-sentence interpretation, at most 3 short assumptions, and only the rules needed."
)

# (error code, message shown to the user) per normalised provider failure.
UNAVAILABLE: dict[str, tuple[str, str]] = {
    "not_configured": ("AI_NOT_CONFIGURED", "AI planning isn't configured on this server."),
    "auth": ("AI_AUTH_FAILED", "The server's AI provider key was rejected."),
    "model_unavailable": ("AI_MODEL_UNAVAILABLE", "The configured AI model is currently unavailable."),
    "rate_limited": ("AI_RATE_LIMITED", "The AI service is busy right now. Please try again in a minute."),
    "quota_exhausted": ("AI_QUOTA_EXHAUSTED", "The free AI quota is used up for now. Please try again later."),
    "timeout": ("AI_TIMEOUT", "The AI service took too long to respond. Please try again."),
    "provider_error": ("AI_PROVIDER_ERROR", "The AI service is temporarily unavailable."),
}
BUDGET_EXHAUSTED = ("AI_BUDGET_EXHAUSTED", "Today's AI usage limit for this demo has been reached. Please try again tomorrow.")


def unavailable(code: str, message: str, attempts: int = 0, profile: SchemaProfile | None = None) -> PlanResponse:
    return PlanResponse(
        status="UNAVAILABLE",
        message=message + " You can still explore the built-in example or use the manual rule workflow.",
        profile=profile,
        attempts=attempts,
        error=EvaluationError(code=code, message=message, field=None),
    )


def unavailable_for(kind: ErrorKind, attempts: int, profile: SchemaProfile | None) -> PlanResponse:
    code, message = UNAVAILABLE.get(kind, UNAVAILABLE["provider_error"])
    return unavailable(code, message, attempts, profile)


def _schema_problems(exc: ValidationError) -> list[str]:
    seen: list[str] = []
    for err in exc.errors():
        where = ".".join(str(p) for p in err["loc"]) or "response"
        text = f"{where}: {err['type']}"
        if text not in seen:
            seen.append(text)
    return ["The JSON did not match the required schema (" + "; ".join(seen[:8]) + ")."]


def _finalize(
    plan: LlmPlan, validation: PlanValidation, profile: SchemaProfile, trim_warnings: list[str],
    model: str, attempts: int,
) -> PlanResponse:
    common = dict(
        interpretation=clip(plan.interpretation),
        assumptions=[clip(a, 400) for a in plan.assumptions[:8]],
        profile=profile,
        model=model,
        attempts=attempts,
    )
    if not plan.answerable:
        return PlanResponse(
            status="UNANSWERABLE",
            message=clip(plan.unanswerable_reason or "The question can't be answered from these datasets."),
            warnings=trim_warnings,
            **common,
        )
    warnings = [*trim_warnings, *validation.warnings]
    ready = validation.sql_check.valid and any(r.valid for r in validation.rules)
    if validation.problems:
        warnings += [f"Unresolved: {p}" for p in validation.problems[:6]]
    message = ""
    if not ready:
        message = (
            "The AI's plan needs attention before it can be verified. "
            "You can edit the SQL below, or re-run planning."
        )
    elif any(r.valid and r.problems for r in validation.rules):
        message = "The proposed SQL needs a fix before it can be verified. Edit it as described, or re-run planning."
    return PlanResponse(
        status="READY_FOR_REVIEW" if ready and not validation.problems else "NEEDS_ATTENTION",
        message=message,
        sql=validation.sql or None,
        sql_check=validation.sql_check,
        rules=validation.rules,
        warnings=warnings,
        **common,
    )


def _rule_fingerprints(plan: LlmPlan) -> list:
    """The business meaning of each rule, ignoring wording, to notice a repair changing it."""
    return [
        (r.type, r.source_table.lower(), tuple(c.lower() for c in r.group_by), r.aggregation, r.measure.lower(),
         tuple(sorted((f.column.lower(), f.op, f.value, tuple(f.values)) for f in r.filters)))
        for r in plan.rules
    ]


def generate_plan(
    request: PlanRequest,
    profile: SchemaProfile,
    provider: LlmProvider,
    budget: DailyBudget,
    *,
    max_output_tokens: int = 1200,
    schema_index: SchemaIndex | None = None,
    local_values: dict[str, dict[str, list[str]]] | None = None,
) -> PlanResponse:
    schema = schema_index or SchemaIndex(
        {t.name: {c.name: c.type for c in t.columns} for t in profile.tables}
    )
    messages, trim_warnings = initial_messages(request.question, profile)
    json_schema = plan_json_schema()
    # Keys that never repeat (at most one NULL), as measured from the uploaded data.
    unique_keys = {
        (t.name.lower(), c.name.lower())
        for t in profile.tables for c in t.columns
        if c.null_count <= 1 and c.distinct_count == t.row_count - c.null_count
    }

    def is_unique(table: str, column: str) -> bool:
        return (table.lower(), column.lower()) in unique_keys

    attempts = 0
    last_output: str | None = None
    problems: list[str] = []
    first_rules: list | None = None
    first_draft: PlanResponse | None = None      # for showing what repair changed
    first_reasons: list[str] = []

    for round_number in range(MAX_REPAIRS + 1):
        if round_number > 0:
            messages = repair_messages(messages, last_output, problems)
        if not budget.try_acquire():
            return unavailable(*BUDGET_EXHAUSTED, attempts=attempts, profile=profile)
        attempts += 1
        try:
            response = provider.generate(
                LlmRequest(messages=messages, json_schema=json_schema, schema_name="analysis_plan",
                           max_output_tokens=max_output_tokens, temperature=PLANNING_TEMPERATURE)
            )
        except LlmError as exc:
            logger.warning("Plan generation failed: kind=%s attempt=%d", exc.kind, attempts)
            if exc.kind == "bad_response":
                last_output, problems = None, [exc.message]
                if round_number < MAX_REPAIRS:
                    continue
                return PlanResponse(
                    status="ERROR", profile=profile, attempts=attempts,
                    message="The AI returned an unusable response. Please try again.",
                    error=EvaluationError(code="AI_INVALID_RESPONSE", message="The AI returned an unusable response.", field=None),
                )
            return unavailable_for(exc.kind, attempts, profile)

        if response.finish_reason == "length":
            if round_number == 0:
                first_reasons = ["The first answer was cut off at the output limit."]
            # Cut off at the token limit: the JSON is incomplete. Say so explicitly instead of
            # surfacing a parse error, and ask for a shorter answer (bounded by MAX_REPAIRS).
            last_output, problems = None, [TRUNCATED_PROBLEM]
            if round_number < MAX_REPAIRS:
                continue
            return PlanResponse(
                status="NEEDS_ATTENTION", profile=profile, attempts=attempts, model=response.model,
                message="The AI's answer was cut off by the output limit, even after asking for a shorter one. "
                        "Try a simpler question, or use the manual rule workflow.",
                warnings=[*trim_warnings, "Unresolved: the model's answer was truncated at the output-token limit."],
            )

        last_output = response.text
        try:
            plan = parse_llm_plan(response.text)
        except ValidationError as exc:
            problems = _schema_problems(exc)
            if round_number == 0:
                first_reasons = ["The first answer did not match the required format."]
            if round_number < MAX_REPAIRS:
                continue
            return PlanResponse(
                status="ERROR", profile=profile, attempts=attempts, model=response.model,
                message="The AI returned an unusable response. Please try again.",
                error=EvaluationError(code="AI_INVALID_RESPONSE", message="The AI returned an unusable response.", field=None),
            )

        validation = validate_plan(plan, schema, local_values, request.share_samples, is_unique)
        if first_rules is None:
            first_rules = _rule_fingerprints(plan)
        if first_draft is None:
            # Built the same way as the final response, so the two are comparable.
            first_draft = _finalize(plan, validation, profile, trim_warnings, response.model, attempts)
            first_reasons = first_reasons or validation.problems
            drafted_at = round_number
        if not validation.repair_problems or round_number == MAX_REPAIRS:
            if round_number > 0 and _rule_fingerprints(plan) != first_rules:
                validation.warnings.append(
                    "The AI changed the proposed rules while repairing the plan. Review every rule carefully "
                    "before approving."
                )
            final = _finalize(plan, validation, profile, trim_warnings, response.model, attempts)
            if round_number > 0:
                comparable = first_draft if drafted_at < round_number else None
                final.repair = repair_record(round_number, comparable, first_reasons, final)
            return final
        problems = validation.repair_problems

    raise AssertionError("unreachable")  # pragma: no cover
