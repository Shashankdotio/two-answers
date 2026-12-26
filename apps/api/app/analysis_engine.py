"""Executes a user-approved plan with the deterministic engine.

Everything user-controlled (CSV parsing, loading, SQL validation, the query,
the oracles, evidence) runs in ONE isolated worker: data is loaded once, the
connection is locked down, the SQL is validated and run once, and every
approved rule is then checked against that single result. The LLM is not
involved at any point.
"""

import logging

import duckdb
from pydantic import ValidationError

from app import evaluation_engine as engine
from app.ai_models import ApprovedRule, ExecuteRequest, RuleResult, TraceStep, VerificationResponse
from app.dataset_loader import DatasetValidationError, load_tables_bulk
from app.evaluation_models import EvaluationError
from app.group_rules import (
    RULE_TYPE,
    GroupAggregateRule,
    MultiTableAggregateRule,
    SchemaIndex,
    _inconclusive,
    evaluate_group_rule,
    evaluate_multi_table_rule,
    inconclusive_unsupported,
    render_rule,
    render_multi_table_rule,
    result_mapping_problems,
    rule_problems,
)
from app.isolation import WorkerCrashed, WorkerError, WorkerLimits, WorkerTimeout, run_isolated
from app.sql_validator import SqlValidationError, validate_select

logger = logging.getLogger(__name__)


def aggregate_status(statuses: list[str]) -> str:
    """FAIL beats ERROR beats INCONCLUSIVE beats PASS. PASS needs at least one
    rule and every rule passing, so unsupported or missing rules can never pass."""
    if not statuses:
        return "INCONCLUSIVE"
    for status in ("FAIL", "ERROR", "INCONCLUSIVE"):
        if status in statuses:
            return status
    return "PASS"


_TITLES = {
    "PASS": ("All approved rules satisfied", "The query satisfies every approved rule."),
    "FAIL": ("Business rule violation detected", "The query result differs from what an approved rule requires."),
    "INCONCLUSIVE": ("Verification is inconclusive", "At least one requirement could not be verified, so the query is not reported as correct."),
    "ERROR": ("Verification could not be completed", "At least one rule could not be evaluated."),
}


def verification_error(code: str, message: str, field: str | None = None) -> VerificationResponse:
    return VerificationResponse(
        status="ERROR",
        title="Verification could not be completed",
        summary=message,
        error=EvaluationError(code=code, message=message, field=field),
    )


def _combine(results: list[RuleResult]) -> VerificationResponse:
    status = aggregate_status([r.evaluation.status for r in results])
    title, summary = _TITLES[status]
    if not results:
        summary = "No approved rules were provided, so nothing could be verified."
    return VerificationResponse(status=status, title=title, summary=summary, results=results)  # type: ignore[arg-type]


def _evaluate_rule(
    raw: ApprovedRule, sql: str, schema: SchemaIndex,
    connection: duckdb.DuckDBPyConnection, columns: list[str], rows: list[tuple],
) -> RuleResult:
    if raw.type != RULE_TYPE:
        if raw.type == "multi_table_aggregate":
            try:
                rule = MultiTableAggregateRule.model_validate(raw.model_dump())
            except ValidationError:
                text = f"Requirement `{raw.id}` has invalid multi-table parameters."
                return RuleResult(rule_id=raw.id, rendered_text=text, evaluation=engine._error("INVALID_RULE", "The rule parameters are invalid.", f"rules.{raw.id}"))
            text = render_multi_table_rule(rule)
            return RuleResult(rule_id=raw.id, rendered_text=text, evaluation=evaluate_multi_table_rule(connection, rule, schema, sql, columns, rows))
        text = f"Requirement `{raw.id}` uses an unsupported rule type."
        return RuleResult(
            rule_id=raw.id, rendered_text=text,
            evaluation=inconclusive_unsupported(raw.id, text, "This business-rule type is not supported, so it cannot be verified."),
        )
    try:
        rule = GroupAggregateRule.model_validate(raw.model_dump())
    except ValidationError:
        text = f"Rule `{raw.id}` has invalid parameters."
        return RuleResult(rule_id=raw.id, rendered_text=text, evaluation=engine._error("INVALID_RULE", "The rule parameters are invalid.", f"rules.{raw.id}"))
    text = render_rule(rule)
    problems = rule_problems(rule, schema)
    if problems:
        return RuleResult(rule_id=raw.id, rendered_text=text, evaluation=engine._error("INVALID_RULE", problems[0], f"rules.{raw.id}"))
    mapping = result_mapping_problems(sql, rule)
    if mapping:
        return RuleResult(
            rule_id=raw.id, rendered_text=text,
            evaluation=_inconclusive(rule, text, "unverifiable_result_mapping", mapping[0]),
        )
    return RuleResult(rule_id=raw.id, rendered_text=text, evaluation=evaluate_group_rule(connection, rule, schema, columns, rows))


def _rule_step(result: RuleResult) -> TraceStep:
    """Read off a finished rule result; it never influences one."""
    evaluation = result.evaluation
    reason = evaluation.error.code if evaluation.error else None
    if reason is None and evaluation.status == "INCONCLUSIVE":
        reason = next((item.issue for a in evaluation.assertions for item in a.evidence), None)
    return TraceStep(step="rule_checked", ok=evaluation.status != "ERROR", rule_id=result.rule_id,
                     verdict=evaluation.status, reason=reason)


def _run(request: ExecuteRequest, workdir: str, options: dict) -> VerificationResponse:
    trace: list[TraceStep] = []   # appended only after a step has happened

    def stopped(step: str, code: str, message: str, field: str | None = None) -> VerificationResponse:
        trace.append(TraceStep(step=step, ok=False, reason=code))  # type: ignore[arg-type]
        response = verification_error(code, message, field)
        response.trace = trace
        return response

    try:
        tables = engine.parse_and_limit_tables(request.tables)
        connection = duckdb.connect(":memory:")
        try:
            engine._configure_connection(connection, workdir, options)
            try:
                load_tables_bulk(connection, tables, workdir)
            except duckdb.Error as exc:
                logger.error("DuckDB table loading failed: %s", type(exc).__name__)
                return stopped("tables_loaded", "LOADING_ERROR", "The input tables could not be loaded safely.")
            engine._lock_down_connection(connection)
            trace.append(TraceStep(step="tables_loaded", ok=True, tables=len(tables), rows=sum(len(t.rows) for t in tables)))

            schema = SchemaIndex.from_csv_tables(tables)
            sql = request.sql.strip()
            validate_select(sql, {t.name for t in tables})
            trace.append(TraceStep(step="sql_validated", ok=True))
            try:
                columns, rows = engine._run_user_query(connection, sql)
            except engine.QueryResultLimitError:
                return stopped("query_executed", "RESULT_LIMIT_EXCEEDED", "The SQL query returned too many rows.", "query")
            except engine.QueryExecutionError:
                return stopped("query_executed", "EXECUTION_ERROR", "The SQL query could not be executed safely.")
            trace.append(TraceStep(step="query_executed", ok=True, rows=len(rows)))
            results = []
            for raw in request.rules:
                results.append(_evaluate_rule(raw, sql, schema, connection, columns, rows))
                trace.append(_rule_step(results[-1]))
            response = _combine(results)
            response.trace = trace
            return response
        finally:
            connection.close()
    except DatasetValidationError as exc:
        return stopped("tables_loaded", exc.code, str(exc), exc.field)
    except SqlValidationError as exc:
        return stopped("sql_validated", "INVALID_SQL", str(exc), "sql")
    except Exception as exc:  # noqa: BLE001 - sanitised
        logger.error("Verification failed: %s", type(exc).__name__)
        response = verification_error("EXECUTION_ERROR", "The verification could not be executed safely.")
        response.trace = trace    # only what had completed
        return response


def _analysis_worker(payload: bytes, workdir: str, options: dict) -> bytes:
    engine.MAX_DISPLAY_CHARS = options["display_max_chars"]
    request = ExecuteRequest.model_validate_json(payload)
    response = _run(request, workdir, options)
    data = response.model_dump_json().encode("utf-8")
    if len(data) > options["max_response_bytes"]:
        data = verification_error(
            "RESPONSE_TOO_LARGE", "The verification result is too large to return."
        ).model_dump_json().encode("utf-8")
    return data


def execute_plan(request: ExecuteRequest) -> VerificationResponse:
    if not request.rules:
        return _combine([])
    try:
        data = run_isolated(
            _analysis_worker,
            request.model_dump_json().encode("utf-8"),
            deadline_seconds=engine.QUERY_TIMEOUT_SECONDS,
            max_output_bytes=engine.MAX_RESPONSE_BYTES,
            limits=WorkerLimits.from_env(),
            options=engine._worker_options(),
        )
        return VerificationResponse.model_validate_json(data)
    except WorkerTimeout:
        return verification_error("QUERY_TIMEOUT", "The verification exceeded the execution time limit.", "query")
    except WorkerCrashed as exc:
        logger.error("Verification worker crashed (exit code %s)", exc.exitcode)
        if exc.hit_cpu_limit:
            return verification_error("QUERY_TIMEOUT", "The verification exceeded the execution time limit.", "query")
        return verification_error("EXECUTION_ERROR", "The verification could not be executed safely.")
    except (WorkerError, ValidationError) as exc:
        logger.error("Verification worker failed: %s", type(exc).__name__)
        return verification_error("EXECUTION_ERROR", "The verification could not be executed safely.")
    except Exception as exc:  # noqa: BLE001 - sanitised
        logger.error("Verification failed: %s", type(exc).__name__)
        return verification_error("EXECUTION_ERROR", "The verification could not be executed safely.")

