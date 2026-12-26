import logging
import os
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

import duckdb
from pydantic import ValidationError

from app.dataset_loader import (
    CsvTable,
    DatasetValidationError,
    load_tables_bulk,
    parse_csv_table,
    quote_identifier,
    validate_identifier,
)
from app.evaluation_models import (
    AssertionEvidence,
    BusinessRuleRequest,
    Counterexamples,
    EvaluationAssertion,
    EvaluationError,
    EvaluationRequest,
    EvaluationResponse,
    EvaluationStatus,
)
from app.isolation import (
    WorkerCrashed,
    WorkerError,
    WorkerLimits,
    WorkerTimeout,
    run_isolated,
)
from app.sql_validator import SqlValidationError, validate_select


logger = logging.getLogger(__name__)

SUPPORTED_RULE = "sum_once_per_entity"
ASSERTION_ID = SUPPORTED_RULE
ASSERTION_NAME = "Each entity's measure is counted exactly once"
MAX_RESULT_ROWS = 100_000
MAX_EVIDENCE_ENTRIES = 100
MAX_COUNTEREXAMPLE_ENTRIES = 100
MAX_TOTAL_CSV_BYTES = 20 * 1024 * 1024
MAX_TOTAL_ROWS = 100_000
MAX_TOTAL_COLUMNS = 200
MAX_TOTAL_CELLS = 1_000_000
def _env_seconds(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


# Overall wall-clock deadline for one evaluation, measured from before the
# worker process is spawned and covering CSV parsing, loading, SQL validation,
# the oracle, the user query and evidence generation. The name is kept for
# compatibility (tests patch it); it is read at call time.
QUERY_TIMEOUT_SECONDS = _env_seconds("TWOANSWERS_QUERY_TIMEOUT_SECONDS", 10)
MAX_VALUES_IN_EVIDENCE = 10
MAX_RESPONSE_BYTES = 1024 * 1024
# Evidence and counterexample display values longer than this are shortened.
# Comparisons always use the full values.
MAX_DISPLAY_CHARS = 256
DUCKDB_MEMORY_LIMIT = "128MB"
DUCKDB_MAX_TEMP_SIZE = "256MB"


class QueryTimeoutError(Exception):
    pass


class QueryResultLimitError(Exception):
    pass


class QueryExecutionError(Exception):
    pass


class _EvidenceCollector:
    def __init__(self) -> None:
        self.evidence: list[AssertionEvidence] = []
        self.counterexample_rows: list[list[Any]] = []
        self.evidence_total = 0
        self.counterexample_total = 0
        self.evidence_truncated = False
        self.counterexample_truncated = False

    def add(
        self,
        evidence: AssertionEvidence,
        counterexample: list[Any] | None = None,
    ) -> None:
        self.evidence_total += 1
        if len(self.evidence) < MAX_EVIDENCE_ENTRIES:
            self.evidence.append(evidence)
        else:
            self.evidence_truncated = True

        if counterexample is not None:
            self.counterexample_total += 1
            if len(self.counterexample_rows) < MAX_COUNTEREXAMPLE_ENTRIES:
                self.counterexample_rows.append(counterexample)
            else:
                self.counterexample_truncated = True


def _response(
    status: EvaluationStatus,
    title: str,
    summary: str,
    detail: str,
    assertions: list[EvaluationAssertion] | None = None,
    counterexamples: Counterexamples | None = None,
    error: EvaluationError | None = None,
) -> EvaluationResponse:
    return EvaluationResponse(
        status=status,
        title=title,
        summary=summary,
        detail=detail,
        assertions=assertions or [],
        counterexamples=counterexamples or Counterexamples(),
        error=error,
    )


def _error(code: str, message: str, field: str | None = None) -> EvaluationResponse:
    return _response(
        "ERROR",
        "Evaluation could not be completed",
        message,
        "The request was not evaluated.",
        error=EvaluationError(code=code, message=message, field=field),
    )


def _inconclusive(rule: BusinessRuleRequest) -> EvaluationResponse:
    assertion = EvaluationAssertion(
        id=rule.type,
        name=rule.description,
        status="INCONCLUSIVE",
        evidence=[
            AssertionEvidence(
                issue="unsupported_rule",
                message="This business rule type is not supported yet.",
            )
        ],
        total_affected=1,
    )
    return _response(
        "INCONCLUSIVE",
        "Evaluation is inconclusive",
        "The requested business rule is not supported.",
        "Only sum_once_per_entity is supported by this evaluation API.",
        assertions=[assertion],
    )


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        decimal_value = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return decimal_value if decimal_value.is_finite() else None


def _json_value(value: Any) -> Any:
    """Display representation of a value for evidence/counterexamples only."""
    if isinstance(value, Decimal):
        normalized = value.normalize()
        if normalized == 0:
            normalized = Decimal(0)
        return format(normalized, "f")
    if isinstance(value, str) and len(value) > MAX_DISPLAY_CHARS:
        return f"{value[:MAX_DISPLAY_CHARS]}... [truncated, {len(value)} characters]"
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def _normalize_key(value: Any, source_type: str) -> Any:
    if value is None:
        return None
    try:
        if source_type == "BIGINT":
            return int(value)
        if source_type.startswith("DECIMAL"):
            decimal_value = _decimal(value)
            return decimal_value if decimal_value is not None else ("invalid", str(value))
        return str(value)
    except (TypeError, ValueError):
        return ("invalid", str(value))


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _configure_connection(
    connection: duckdb.DuckDBPyConnection, workdir: str, options: dict
) -> None:
    """Resource settings. External access is still on so the trusted loader
    can read the CSV files it wrote; call _lock_down_connection before any
    user-controlled SQL runs."""
    connection.execute(f"PRAGMA memory_limit={_sql_literal(options['duckdb_memory_limit'])}")
    connection.execute("PRAGMA threads=1")
    connection.execute(
        f"SET temp_directory={_sql_literal(os.path.join(workdir, 'duckdb-tmp'))}"
    )
    connection.execute(
        f"SET max_temp_directory_size={_sql_literal(options['duckdb_max_temp_size'])}"
    )


def _lock_down_connection(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute("SET enable_external_access=false")


def _run_user_query(
    connection: duckdb.DuckDBPyConnection, query: str
) -> tuple[list[str], list[tuple]]:
    try:
        result = connection.execute(query)
        columns = [description[0] for description in result.description]
        rows = result.fetchmany(MAX_RESULT_ROWS + 1)
    except Exception as exc:  # noqa: BLE001 - details stay in the worker
        logger.error("Query failed: %s", type(exc).__name__)
        raise QueryExecutionError() from exc
    if len(rows) > MAX_RESULT_ROWS:
        raise QueryResultLimitError()
    return columns, rows


def _prepare_source_dataset(
    rule: BusinessRuleRequest, tables: list[CsvTable]
) -> tuple[list[CsvTable], CsvTable, str]:
    table_by_name = {table.name.lower(): table for table in tables}
    source_table = table_by_name.get(rule.source_table.lower())
    if source_table is None:
        raise DatasetValidationError(
            "The source table was not provided.",
            "business_rule.source_table",
            "SOURCE_TABLE_NOT_FOUND",
        )

    columns = {column.lower(): index for index, column in enumerate(source_table.columns)}
    entity_index = columns.get(rule.entity_key.lower())
    measure_index = columns.get(rule.source_measure.lower())
    if entity_index is None:
        raise DatasetValidationError(
            "A required source column was not provided.",
            "business_rule.entity_key",
            "SOURCE_COLUMN_NOT_FOUND",
        )
    if measure_index is None:
        raise DatasetValidationError(
            "A required source column was not provided.",
            "business_rule.source_measure",
            "SOURCE_COLUMN_NOT_FOUND",
        )

    column_type = source_table.column_types[measure_index]
    source_key_type = source_table.column_types[entity_index]
    seen_keys: set[Any] = set()
    for row_number, row in enumerate(source_table.rows, start=2):
        if row[entity_index] is None:
            raise DatasetValidationError(
                "NULL entity keys are not allowed.",
                f"business_rule.entity_key row {row_number}",
                "NULL_ENTITY_KEY",
            )
        if row[measure_index] is None:
            raise DatasetValidationError(
                "NULL source measures are not allowed.",
                f"business_rule.source_measure row {row_number}",
                "NULL_SOURCE_MEASURE",
            )
        normalized_key = _normalize_key(row[entity_index], source_key_type)
        if normalized_key in seen_keys:
            raise DatasetValidationError(
                "Duplicate source entity keys are not allowed.",
                "business_rule.entity_key",
                "DUPLICATE_SOURCE_ENTITY",
            )
        seen_keys.add(normalized_key)

    if source_table.rows and column_type == "VARCHAR":
        raise DatasetValidationError(
            "The source measure column must contain only supported numeric values.",
            "business_rule.source_measure",
            "SOURCE_MEASURE_NOT_NUMERIC",
        )

    if not source_table.rows and column_type == "VARCHAR":
        adjusted_types = list(source_table.column_types)
        adjusted_types[measure_index] = "DECIMAL(38, 18)"
        source_table = CsvTable(
            source_table.name,
            source_table.columns,
            adjusted_types,
            source_table.rows,
        )
        tables = [
            source_table if table.name.lower() == source_table.name.lower() else table
            for table in tables
        ]
    return tables, source_table, source_key_type


def _evaluate_sum_once(
    connection: duckdb.DuckDBPyConnection,
    request: EvaluationRequest,
    rule: BusinessRuleRequest,
    tables: list[CsvTable],
    source_table: CsvTable,
    source_key_type: str,
) -> EvaluationResponse:
    allowed_tables = {table.name for table in tables}
    validate_select(request.query, allowed_tables)

    expected: dict[Any, Decimal | None] = {}
    if source_table.rows:
        expected_sql = (
            f"SELECT {quote_identifier(rule.entity_key)} AS entity_key, "
            f"SUM({quote_identifier(rule.source_measure)}) AS expected_measure "
            f"FROM {quote_identifier(rule.source_table)} "
            f"GROUP BY {quote_identifier(rule.entity_key)}"
        )
        expected_rows = connection.execute(expected_sql).fetchall()
        expected = {
            _normalize_key(row[0], source_key_type): _decimal(row[1])
            for row in expected_rows
        }

    columns, rows = _run_user_query(connection, request.query)
    lowered_columns = [column.lower() for column in columns]
    if len(lowered_columns) != len(set(lowered_columns)):
        return _error(
            "RESULT_COLUMNS_AMBIGUOUS",
            "The query result contains duplicate column names.",
            "query result",
        )

    column_indexes = {column: index for index, column in enumerate(lowered_columns)}
    missing_result_columns = [
        field_name
        for field_name in (rule.result_key, rule.result_measure)
        if field_name.lower() not in column_indexes
    ]
    if missing_result_columns:
        return _error(
            "RESULT_COLUMN_NOT_FOUND",
            "The query result is missing a required column.",
            "query result",
        )

    key_index = column_indexes[rule.result_key.lower()]
    measure_index = column_indexes[rule.result_measure.lower()]
    actual_by_entity: dict[Any, list[Decimal | None]] = defaultdict(list)
    for row in rows:
        actual_key = _normalize_key(row[key_index], source_key_type)
        actual_by_entity[actual_key].append(_decimal(row[measure_index]))

    collector = _EvidenceCollector()
    for entity, expected_value in expected.items():
        actual_values = actual_by_entity.pop(entity, [])
        if not actual_values:
            collector.add(
                AssertionEvidence(
                    issue="missing_entity",
                    message="An expected entity is missing from the query result.",
                    entity=_json_value(entity),
                    expected=_json_value(expected_value),
                ),
                [_json_value(entity), _json_value(expected_value), None],
            )
        elif len(actual_values) > 1:
            sample = actual_values[:MAX_VALUES_IN_EVIDENCE]
            collector.add(
                AssertionEvidence(
                    issue="duplicate_result_row",
                    message="An entity appears more than once in the query result.",
                    entity=_json_value(entity),
                    expected=_json_value(expected_value),
                    actual=[_json_value(value) for value in sample],
                ),
                [
                    _json_value(entity),
                    _json_value(expected_value),
                    [_json_value(value) for value in sample],
                ],
            )
        elif actual_values[0] != expected_value:
            collector.add(
                AssertionEvidence(
                    issue="measure_mismatch",
                    message="The entity measure does not match the source-table oracle.",
                    entity=_json_value(entity),
                    expected=_json_value(expected_value),
                    actual=_json_value(actual_values[0]),
                ),
                [
                    _json_value(entity),
                    _json_value(expected_value),
                    _json_value(actual_values[0]),
                ],
            )

    for entity, actual_values in actual_by_entity.items():
        sample = actual_values[:MAX_VALUES_IN_EVIDENCE]
        collector.add(
            AssertionEvidence(
                issue="unexpected_entity",
                message="An entity not present in the source table appears in the query result.",
                entity=_json_value(entity),
                actual=[_json_value(value) for value in sample],
            ),
            [
                _json_value(entity),
                None,
                [_json_value(value) for value in sample],
            ],
        )

    expected_total = sum(
        (value for value in expected.values() if value is not None), start=Decimal("0")
    )
    all_result_values = [_decimal(row[measure_index]) for row in rows]
    actual_total: Decimal | None
    if any(value is None for value in all_result_values):
        actual_total = None
    else:
        actual_total = sum(all_result_values, start=Decimal("0"))  # type: ignore[arg-type]
    if actual_total != expected_total:
        collector.add(
            AssertionEvidence(
                issue="total_mismatch",
                message="The total query result does not match the source-table total.",
                expected=_json_value(expected_total),
                actual=_json_value(actual_total),
            )
        )

    passed = collector.evidence_total == 0
    assertion = EvaluationAssertion(
        id=ASSERTION_ID,
        name=ASSERTION_NAME,
        status="PASS" if passed else "FAIL",
        expected=_json_value(expected_total),
        actual=_json_value(actual_total),
        evidence=collector.evidence,
        truncated=collector.evidence_truncated,
        total_affected=collector.evidence_total,
    )
    counterexamples = Counterexamples(
        columns=[rule.result_key, "expected", "actual"],
        rows=collector.counterexample_rows,
        truncated=collector.counterexample_truncated,
        total_affected=collector.counterexample_total,
    )
    return _response(
        "PASS" if passed else "FAIL",
        "Business rule satisfied" if passed else "Business rule violation detected",
        "The query satisfies the business rule." if passed else "The query returned an incorrect amount.",
        "Each source entity appears exactly once with the expected measure." if passed else "The query result differs from the source-table oracle.",
        assertions=[assertion],
        counterexamples=counterexamples,
    )


def parse_and_limit_tables(table_requests: list) -> list[CsvTable]:
    """Parse every CSV table and enforce the aggregate request limits.

    Shared by the evaluation, profiling and analysis workers; the error order
    (per-table errors first, then aggregate limits) is part of the contract.
    """
    table_names: set[str] = set()
    tables: list[CsvTable] = []
    total_bytes = total_rows = total_columns = total_cells = 0
    for index, table_request in enumerate(table_requests):
        table = parse_csv_table(table_request.name, table_request.csv, f"tables[{index}]")
        if table.name.lower() in table_names:
            raise DatasetValidationError(
                "Table names must be unique.",
                f"tables[{index}].name",
                "DUPLICATE_TABLE_NAME",
            )
        table_names.add(table.name.lower())
        tables.append(table)
        total_bytes += len(table_request.csv.encode("utf-8"))
        total_rows += len(table.rows)
        total_columns += len(table.columns)
        total_cells += len(table.rows) * len(table.columns)
    if total_bytes > MAX_TOTAL_CSV_BYTES:
        raise DatasetValidationError(
            "The request exceeds the total CSV size limit.",
            code="REQUEST_LIMIT_EXCEEDED",
        )
    if total_rows > MAX_TOTAL_ROWS:
        raise DatasetValidationError(
            "The request exceeds the total row limit.",
            code="REQUEST_LIMIT_EXCEEDED",
        )
    if total_columns > MAX_TOTAL_COLUMNS or total_cells > MAX_TOTAL_CELLS:
        raise DatasetValidationError(
            "The request exceeds the total schema size limit.",
            code="REQUEST_LIMIT_EXCEEDED",
        )
    return tables


def _evaluate_in_process(
    request: EvaluationRequest, workdir: str, options: dict
) -> EvaluationResponse:
    """The whole evaluation pipeline. Runs inside the isolated worker."""
    if request.business_rule.type != SUPPORTED_RULE:
        return _inconclusive(request.business_rule)

    try:
        validate_identifier(request.business_rule.source_table, "business_rule.source_table")
        for field_name in ("entity_key", "source_measure", "result_key", "result_measure"):
            validate_identifier(
                getattr(request.business_rule, field_name),
                f"business_rule.{field_name}",
            )
        if request.business_rule.result_key.lower() == request.business_rule.result_measure.lower():
            raise DatasetValidationError(
                "The result key and result measure must be different columns.",
                "business_rule",
                "INVALID_RULE",
            )

        tables = parse_and_limit_tables(request.tables)
        tables, source_table, source_key_type = _prepare_source_dataset(
            request.business_rule, tables
        )
        connection = duckdb.connect(":memory:")
        try:
            _configure_connection(connection, workdir, options)
            try:
                load_tables_bulk(connection, tables, workdir)
            except duckdb.Error as exc:
                logger.error("DuckDB table loading failed: %s", type(exc).__name__)
                return _error("LOADING_ERROR", "The input tables could not be loaded safely.")
            _lock_down_connection(connection)
            try:
                return _evaluate_sum_once(
                    connection,
                    request,
                    request.business_rule,
                    tables,
                    source_table,
                    source_key_type,
                )
            except QueryTimeoutError:
                return _error("QUERY_TIMEOUT", "The SQL query exceeded the execution time limit.", "query")
            except QueryResultLimitError:
                return _error("RESULT_LIMIT_EXCEEDED", "The SQL query returned too many rows.", "query")
            except QueryExecutionError:
                return _error("EXECUTION_ERROR", "The SQL query could not be executed safely.")
            except duckdb.Error as exc:
                logger.error("Evaluation SQL execution failed: %s", type(exc).__name__)
                return _error("EXECUTION_ERROR", "The SQL query could not be executed safely.")
        finally:
            connection.close()
    except DatasetValidationError as exc:
        return _error(exc.code, str(exc), exc.field)
    except SqlValidationError as exc:
        return _error("INVALID_SQL", str(exc), "query")
    except Exception as exc:  # noqa: BLE001 - sanitize all unexpected failures
        logger.error("Evaluation failed: %s", type(exc).__name__)
        return _error("EXECUTION_ERROR", "The evaluation could not be executed safely.")


def _serialize_bounded(response: EvaluationResponse, max_bytes: int) -> bytes:
    data = response.model_dump_json().encode("utf-8")
    if len(data) <= max_bytes:
        return data
    return _error(
        "RESPONSE_TOO_LARGE",
        "The evaluation result is too large to return.",
    ).model_dump_json().encode("utf-8")


def _evaluation_worker(payload: bytes, workdir: str, options: dict) -> bytes:
    """Worker entry point (see app.isolation.run_isolated)."""
    global MAX_DISPLAY_CHARS
    MAX_DISPLAY_CHARS = options["display_max_chars"]
    request = EvaluationRequest.model_validate_json(payload)
    response = _evaluate_in_process(request, workdir, options)
    return _serialize_bounded(response, options["max_response_bytes"])


def _worker_options() -> dict:
    return {
        "max_response_bytes": MAX_RESPONSE_BYTES,
        "display_max_chars": MAX_DISPLAY_CHARS,
        "duckdb_memory_limit": DUCKDB_MEMORY_LIMIT,
        "duckdb_max_temp_size": DUCKDB_MAX_TEMP_SIZE,
    }


def evaluate(request: EvaluationRequest) -> EvaluationResponse:
    # Cheap, first-in-order short-circuit; no worker needed.
    if request.business_rule.type != SUPPORTED_RULE:
        return _inconclusive(request.business_rule)

    try:
        data = run_isolated(
            _evaluation_worker,
            request.model_dump_json().encode("utf-8"),
            deadline_seconds=QUERY_TIMEOUT_SECONDS,
            max_output_bytes=MAX_RESPONSE_BYTES,
            limits=WorkerLimits.from_env(),
            options=_worker_options(),
        )
        return EvaluationResponse.model_validate_json(data)
    except WorkerTimeout:
        return _error(
            "QUERY_TIMEOUT", "The SQL query exceeded the execution time limit.", "query"
        )
    except WorkerCrashed as exc:
        logger.error("Evaluation worker crashed (exit code %s)", exc.exitcode)
        if exc.hit_cpu_limit:
            return _error(
                "QUERY_TIMEOUT",
                "The SQL query exceeded the execution time limit.",
                "query",
            )
        return _error("EXECUTION_ERROR", "The evaluation could not be executed safely.")
    except (WorkerError, ValidationError) as exc:
        logger.error("Evaluation worker failed: %s", type(exc).__name__)
        return _error("EXECUTION_ERROR", "The evaluation could not be executed safely.")
    except Exception as exc:  # noqa: BLE001 - sanitize all unexpected failures
        logger.error("Evaluation failed: %s", type(exc).__name__)
        return _error("EXECUTION_ERROR", "The evaluation could not be executed safely.")
