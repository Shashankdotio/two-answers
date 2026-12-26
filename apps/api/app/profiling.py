"""Deterministic dataset profiling. Runs in the isolated worker.

The profile is the only description of the user's data that is ever sent to
an LLM: names, inferred types, counts, numeric ranges and - only for
low-cardinality text columns, and only if sharing is enabled - a few values.
"""

import re

import duckdb
from pydantic import BaseModel

from app import evaluation_engine as engine
from app.ai_models import ColumnProfile, PlanRequest, SchemaProfile, TableProfile
from app.dataset_loader import DatasetValidationError, load_tables_bulk, quote_identifier
from app.evaluation_models import EvaluationError
from app.isolation import WorkerCrashed, WorkerError, WorkerLimits, WorkerTimeout, run_isolated

CATEGORICAL_MAX_DISTINCT = 20
MAX_SAMPLE_VALUES = 8
MAX_SAMPLE_CHARS = 30
MAX_PROFILE_BYTES = 1024 * 1024
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


# Exact distinct values of low-cardinality text columns, kept ONLY in the API
# process to validate proposed filter values locally. They are never put in a
# prompt or in any API response (the response carries ``SchemaProfile`` only).
LOCAL_MAX_DISTINCT = 200
LOCAL_MAX_VALUE_CHARS = 200
LOCAL_MAX_TOTAL_VALUES = 4000
LOCAL_MAX_TOTAL_CHARS = 200_000
LocalValues = dict[str, dict[str, list[str]]]   # {table: {column: [exact values]}}


class ProfileResult(BaseModel):
    profile: SchemaProfile | None = None
    local_values: LocalValues = {}
    error: EvaluationError | None = None


def _clean_sample(value: object) -> str:
    return _CONTROL_RE.sub(" ", str(value))[:MAX_SAMPLE_CHARS]


def _is_numeric(column_type: str) -> bool:
    return column_type.upper().startswith(("BIGINT", "DECIMAL"))


def _display(value: object) -> str | None:
    if value is None:
        return None
    shown = engine._json_value(value)
    return str(shown)


def collect_local_values(connection: duckdb.DuckDBPyConnection, tables: list, profile: SchemaProfile) -> LocalValues:
    """Exact distinct values (original casing) per low-cardinality text column.
    A column is left out when it has too many values or any value is too long, so
    "not listed" always means "unknown", never "absent"."""
    found: LocalValues = {}
    budget = LOCAL_MAX_TOTAL_VALUES
    chars = LOCAL_MAX_TOTAL_CHARS
    for table, table_profile in zip(tables, profile.tables):
        for column, column_type, column_profile in zip(table.columns, table.column_types, table_profile.columns):
            if column_type != "VARCHAR" or not 0 < column_profile.distinct_count <= min(LOCAL_MAX_DISTINCT, budget):
                continue
            q = quote_identifier(column)
            rows = connection.execute(
                f"SELECT DISTINCT {q} FROM {quote_identifier(table.name)} WHERE {q} IS NOT NULL ORDER BY 1"
            ).fetchall()
            values = [str(r[0]) for r in rows]
            if len(values) > budget or any(len(v) > LOCAL_MAX_VALUE_CHARS for v in values):
                continue
            if sum(len(v) for v in values) > chars:
                continue
            budget -= len(values)
            chars -= sum(len(v) for v in values)
            found.setdefault(table.name, {})[column] = values
    return found


def build_profile(connection: duckdb.DuckDBPyConnection, tables: list, share_samples: bool) -> SchemaProfile:
    profiles: list[TableProfile] = []
    for table in tables:
        quoted_table = quote_identifier(table.name)
        selects = ["COUNT(*)"]
        for column, column_type in zip(table.columns, table.column_types):
            q = quote_identifier(column)
            selects += [f"COUNT({q})", f"COUNT(DISTINCT {q})"]
            selects += [f"MIN({q})", f"MAX({q})"] if _is_numeric(column_type) else ["NULL", "NULL"]
        row = connection.execute(f"SELECT {', '.join(selects)} FROM {quoted_table}").fetchone()
        row_count = int(row[0])
        columns: list[ColumnProfile] = []
        for i, (column, column_type) in enumerate(zip(table.columns, table.column_types)):
            non_null, distinct, low, high = row[1 + i * 4 : 5 + i * 4]
            values: list[str] = []
            if (
                share_samples
                and column_type == "VARCHAR"
                and 0 < distinct <= CATEGORICAL_MAX_DISTINCT
            ):
                q = quote_identifier(column)
                found = connection.execute(
                    f"SELECT DISTINCT {q} FROM {quoted_table} WHERE {q} IS NOT NULL ORDER BY 1 LIMIT {MAX_SAMPLE_VALUES}"
                ).fetchall()
                values = [_clean_sample(v[0]) for v in found]
            columns.append(
                ColumnProfile(
                    name=column,
                    type=column_type.split("(")[0],
                    null_count=row_count - int(non_null),
                    distinct_count=int(distinct),
                    is_unique=row_count > 0 and int(non_null) == row_count and int(distinct) == row_count,
                    min=_display(low),
                    max=_display(high),
                    values=values,
                )
            )
        profiles.append(TableProfile(name=table.name, row_count=row_count, columns=columns))
    return SchemaProfile(tables=profiles, samples_included=share_samples)


def _profile_worker(payload: bytes, workdir: str, options: dict) -> bytes:
    request = PlanRequest.model_validate_json(payload)
    try:
        tables = engine.parse_and_limit_tables(request.tables)
        connection = duckdb.connect(":memory:")
        try:
            engine._configure_connection(connection, workdir, options)
            load_tables_bulk(connection, tables, workdir)
            engine._lock_down_connection(connection)
            profile = build_profile(connection, tables, request.share_samples)
            local_values = collect_local_values(connection, tables, profile)
        finally:
            connection.close()
        return ProfileResult(profile=profile, local_values=local_values).model_dump_json().encode()
    except DatasetValidationError as exc:
        error = EvaluationError(code=exc.code, message=str(exc), field=exc.field)
        return ProfileResult(error=error).model_dump_json().encode()


def profile_tables(request: PlanRequest) -> ProfileResult:
    """Profile the uploaded tables in an isolated worker (never in the API process)."""
    try:
        data = run_isolated(
            _profile_worker,
            request.model_dump_json().encode("utf-8"),
            deadline_seconds=engine.QUERY_TIMEOUT_SECONDS,
            max_output_bytes=MAX_PROFILE_BYTES,
            limits=WorkerLimits.from_env(),
            options=engine._worker_options(),
        )
        return ProfileResult.model_validate_json(data)
    except WorkerTimeout:
        code, message = "QUERY_TIMEOUT", "Profiling the datasets exceeded the time limit."
    except (WorkerCrashed, WorkerError):
        code, message = "EXECUTION_ERROR", "The datasets could not be profiled safely."
    except Exception:  # noqa: BLE001 - sanitised
        code, message = "EXECUTION_ERROR", "The datasets could not be profiled safely."
    return ProfileResult(error=EvaluationError(code=code, message=message, field=None))
