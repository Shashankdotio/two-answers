"""Deterministic profiling and relationship inference. No AI, nothing stored.

Runs in the isolated worker with the same loader, limits and external-access
lock-down as verification. It only describes data: nothing here feeds the
verification engine or approves anything.
"""

import logging
import re

import duckdb

from app import evaluation_engine as engine
from app.data_models import (
    DataProfileRequest, DataProfileResponse, DataWarning, KeyCandidate, ProfiledColumn, ProfiledTable, Relationship,
)
from app.dataset_loader import CsvTable, DatasetValidationError, load_tables_bulk, quote_identifier as q
from app.evaluation_models import EvaluationError
from app.isolation import WorkerCrashed, WorkerError, WorkerLimits, WorkerTimeout, run_isolated

logger = logging.getLogger(__name__)

MAX_RELATIONSHIPS = 60
MAX_WARNINGS = 200
MAX_OUTPUT_BYTES = 1024 * 1024
KEY_SUFFIX = re.compile(r"_(id|key|code|no)$")
SENSITIVE_NAME = re.compile(
    r"(ssn|social_?sec|passport|card_?num|credit_?card|iban|routing|account_?num|phone|mobile|tax_?id|password|secret|token|(^|_)pin($|_))",
    re.IGNORECASE,
)
# Text shapes the engine keeps as VARCHAR but that are worth naming.
_SHAPES = {
    "date": (r"^\d{4}-\d{2}-\d{2}$", "DATE"),
    "timestamp": (r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$", "TIMESTAMP"),
}


def _one(connection: duckdb.DuckDBPyConnection, sql: str, params: list | None = None) -> tuple:
    return connection.execute(sql, params or []).fetchone()


def _detect(connection: duckdb.DuckDBPyConnection, table: str, column: str, engine_type: str) -> str:
    if engine_type == "BIGINT":
        return "integer"
    if engine_type.startswith("DECIMAL"):
        return "decimal"
    ref, source = q(column), q(table)
    present = _one(connection, f"SELECT COUNT({ref}) FROM {source}")[0]
    if not present:
        return "text"
    for kind, (pattern, cast) in _SHAPES.items():
        fits = _one(connection, f"SELECT COUNT(*) FROM {source} WHERE regexp_matches({ref}, ?) AND TRY_CAST({ref} AS {cast}) IS NOT NULL", [pattern])[0]
        if fits == present:
            return kind
    flags = _one(connection, f"SELECT COUNT(*) FROM {source} WHERE lower({ref}) IN ('true', 'false')")[0]
    return "boolean" if flags == present else "text"


def _range(connection: duckdb.DuckDBPyConnection, table: str, column: str, kind: str) -> tuple[str | None, str | None]:
    if kind in ("integer", "decimal"):
        expression = q(column)
    elif kind in _SHAPES:
        expression = f"TRY_CAST({q(column)} AS {_SHAPES[kind][1]})"
    else:
        return None, None
    low, high = _one(connection, f"SELECT MIN({expression}), MAX({expression}) FROM {q(table)}")
    return tuple(None if v is None else str(engine._json_value(v)) if kind in ("integer", "decimal") else str(v) for v in (low, high))


def _singular(name: str) -> str:
    name = name.lower()
    if name.endswith("ies"):
        return name[:-3] + "y"
    if name.endswith(("ses", "xes", "ches", "shes")):
        return name[:-2]
    return name[:-1] if name.endswith("s") and not name.endswith("ss") else name


def _names_table(column: str, table: str) -> bool:
    """True for "customer_id" (or "customer_code") against a table called customers/customer."""
    stem = KEY_SUFFIX.sub("", column.lower())
    return stem != column.lower() and stem in (table.lower(), _singular(table))


def _profile_table(connection: duckdb.DuckDBPyConnection, table: CsvTable, warnings: list[DataWarning]) -> ProfiledTable:
    name = table.name
    rows = _one(connection, f"SELECT COUNT(*) FROM {q(name)}")[0]
    duplicates = rows - _one(connection, f"SELECT COUNT(*) FROM (SELECT DISTINCT * FROM {q(name)})")[0]
    if rows == 0:
        warnings.append(DataWarning(code="empty_table", severity="warning", table=name, count=0, message=f"{name} has a header row but no data."))
    if duplicates:
        warnings.append(DataWarning(code="duplicate_rows", severity="warning", table=name, count=duplicates,
                                    message=f"{duplicates} row(s) in {name} are exact copies of another row."))
    columns: list[ProfiledColumn] = []
    keys: list[KeyCandidate] = []
    for column, engine_type in zip(table.columns, table.column_types):
        present, distinct = _one(connection, f"SELECT COUNT({q(column)}), COUNT(DISTINCT {q(column)}) FROM {q(name)}")
        kind = _detect(connection, name, column, engine_type)
        unique = rows > 0 and present == rows and distinct == rows
        withheld = bool(SENSITIVE_NAME.search(column))
        low, high = (None, None) if withheld else _range(connection, name, column, kind)
        columns.append(ProfiledColumn(
            name=column, detected_type=kind, engine_type=engine_type.split("(")[0], null_count=rows - present,
            distinct_count=distinct, is_unique=unique, min=low, max=high,
            range_withheld=withheld and kind != "text" and kind != "boolean",
        ))
        named = column.lower() == "id" or _names_table(column, name)
        # Unique amounts and timestamps are usually coincidence, not keys.
        if unique and (named or kind in ("integer", "text")):
            keys.append(KeyCandidate(column=column, name_matches=named))
        if rows - present:
            warnings.append(DataWarning(code="missing_values", severity="warning" if named else "info", table=name, column=column,
                                        count=rows - present, message=f"{rows - present} of {rows} row(s) in {name} have no {column}."))
        if named and present != distinct:
            warnings.append(DataWarning(code="duplicate_key", severity="warning", table=name, column=column, count=present - distinct,
                                        message=f"{name}.{column} looks like the table's key but repeats: {present - distinct} row(s) reuse a value."))
        if kind == "text" and 1 < distinct <= 1000:
            clashes = _one(connection, f"SELECT COUNT(*) FROM (SELECT lower(trim({q(column)})) AS k FROM {q(name)} "
                                       f"WHERE {q(column)} IS NOT NULL GROUP BY k HAVING COUNT(DISTINCT {q(column)}) > 1)")[0]
            if clashes:
                warnings.append(DataWarning(code="inconsistent_text", severity="warning", table=name, column=column, count=clashes,
                                            message=f"{name}.{column} has {clashes} group(s) of values that differ only in letter case or surrounding spaces."))
    keys.sort(key=lambda key: not key.name_matches)
    return ProfiledTable(name=name, row_count=rows, duplicate_row_count=duplicates, columns=columns, key_candidates=keys)


def _candidates(tables: list[ProfiledTable]) -> list[tuple[ProfiledTable, ProfiledColumn, ProfiledTable, ProfiledColumn, str]]:
    """(child, column, parent, column, reason). Names must agree: shared small
    integers alone would "relate" almost any two tables."""
    found = []
    seen: set[frozenset] = set()
    for parent in tables:
        for target in parent.columns:
            keyish = bool(KEY_SUFFIX.search(target.name.lower()))
            generic_id = target.name.lower() == "id"
            owns = _names_table(target.name, parent.name)
            for child in tables:
                if child is parent:
                    continue
                for column in child.columns:
                    pair = frozenset({(child.name, column.name), (parent.name, target.name)})
                    if pair in seen:
                        continue
                    if column.name.lower() == target.name.lower() and not generic_id and (
                        owns or (target.is_unique and keyish and not _names_table(column.name, child.name))
                    ):
                        reason = f"Both columns are named {target.name}."
                    elif generic_id and _names_table(column.name, parent.name):
                        reason = f"{column.name} is named after the {parent.name} table."
                    else:
                        continue
                    seen.add(pair)
                    found.append((child, column, parent, target, reason))
    return found


def _check(connection: duckdb.DuckDBPyConnection, number: int, child: ProfiledTable, column: ProfiledColumn,
           parent: ProfiledTable, target: ProfiledColumn, reason: str, warnings: list[DataWarning]) -> Relationship:
    relationship = Relationship(
        id=f"rel{number}", child_table=child.name, child_column=column.name, parent_table=parent.name,
        parent_column=target.name, inferred_from=reason, status="unverified",
        missing_rows=column.null_count,
    )
    label = f"{child.name}.{column.name} -> {parent.name}.{target.name}"
    if column.engine_type != target.engine_type:
        warnings.append(DataWarning(code="type_mismatch", severity="warning", table=child.name, column=column.name, count=1,
                                    message=f"{label} cannot be checked: one side is {column.detected_type}, the other {target.detected_type}."))
        return relationship
    c, p, child_table, parent_table = q(column.name), q(target.name), q(child.name), q(parent.name)
    matched, unmatched = _one(connection, f"SELECT COUNT(*) FILTER (WHERE found), COUNT(*) FILTER (WHERE NOT found) FROM ("
                                          f"SELECT EXISTS (SELECT 1 FROM {parent_table} p WHERE p.{p} = c.{c}) AS found "
                                          f"FROM {child_table} c WHERE c.{c} IS NOT NULL)")
    repeated = _one(connection, f"SELECT COUNT(*) FROM (SELECT {p} FROM {parent_table} WHERE {p} IS NOT NULL GROUP BY {p} HAVING COUNT(*) > 1)")[0]
    relationship.matched_rows, relationship.unmatched_rows = matched, unmatched
    relationship.repeated_parent_keys = repeated
    relationship.unreferenced_parents = _one(connection, f"SELECT COUNT(*) FROM (SELECT DISTINCT p.{p} FROM {parent_table} p WHERE p.{p} IS NOT NULL "
                                                         f"AND NOT EXISTS (SELECT 1 FROM {child_table} c WHERE c.{c} = p.{p}))")[0]
    if unmatched:
        warnings.append(DataWarning(code="unmatched_keys", severity="warning", table=child.name, column=column.name, count=unmatched,
                                    message=f"{unmatched} row(s) in {child.name} have a {column.name} that is not in {parent.name}.{target.name}."))
    if repeated:
        if not any(w.code == "duplicate_key" and w.table == parent.name and w.column == target.name for w in warnings):
            warnings.append(DataWarning(code="duplicate_key", severity="warning", table=parent.name, column=target.name, count=repeated,
                                        message=f"{repeated} value(s) of {parent.name}.{target.name} appear on more than one row."))
    elif matched:
        relationship.status = "partial" if unmatched or column.null_count else "validated"
        if column.null_count:
            for warning in warnings:   # a blank linking key is more than a note
                if warning.code == "missing_values" and (warning.table, warning.column) == (child.name, column.name):
                    warning.severity = "warning"
        relationship.cardinality = "one_to_one" if column.distinct_count == child.row_count - column.null_count else "many_to_one"
    return relationship


def _named_parent(link: Relationship) -> bool:
    """The parent key is that table's own ("id", or "customer_id" on customers)."""
    return link.parent_column.lower() == "id" or _names_table(link.parent_column, link.parent_table)


def _flag_ambiguity(relationships: list[Relationship], warnings: list[DataWarning]) -> None:
    """Data checks pass pair by pair, so they cannot say which pair was meant. When the
    names allow more than one reading, no cardinality is claimed for the doubtful ones."""
    by_column: dict[tuple[str, str], list[Relationship]] = {}
    for link in relationships:
        by_column.setdefault((link.child_table, link.child_column), []).append(link)
    for (table, column), links in by_column.items():
        named = [link for link in links if _named_parent(link)]
        kept = named[0] if len(named) == 1 else None
        if len(links) > 1:
            doubtful = [link for link in links if link is not kept]
            others = ", ".join(f"{link.parent_table}.{link.parent_column}" for link in doubtful)
            message = (f"{table}.{column} also matches {others}. It is read as {kept.parent_table}.{kept.parent_column} by name; confirm that is what you mean."
                       if kept else f"{table}.{column} could refer to {others}. Nothing in the names says which.")
        elif kept is None and links[0].cardinality == "one_to_one":
            doubtful = links
            other = f"{links[0].parent_table}.{links[0].parent_column}"
            message = f"{table}.{column} and {other} are both unique, so the data cannot say which one refers to the other."
        else:
            continue
        for link in doubtful:
            link.ambiguous, link.status, link.cardinality = True, "unverified", None
        if kept:   # rows "missing" from a table that was probably never meant are not a finding
            noise = sum(link.unmatched_rows for link in doubtful)
            if noise and not kept.unmatched_rows:
                warnings[:] = [w for w in warnings if not (w.code == "unmatched_keys" and (w.table, w.column) == (table, column))]
        warnings.append(DataWarning(code="ambiguous_relationship", severity="warning", table=table, column=column,
                                    count=len(doubtful), message=message))


def build_data_profile(connection: duckdb.DuckDBPyConnection, tables: list[CsvTable]) -> DataProfileResponse:
    warnings: list[DataWarning] = []
    profiled = [_profile_table(connection, table, warnings) for table in tables]
    candidates = _candidates(profiled)
    relationships = [_check(connection, i, *candidate, warnings) for i, candidate in enumerate(candidates[:MAX_RELATIONSHIPS], 1)]
    _flag_ambiguity(relationships, warnings)
    warnings.sort(key=lambda w: w.severity != "warning")
    return DataProfileResponse(
        status="OK", tables=profiled, relationships=relationships, warnings=warnings[:MAX_WARNINGS],
        truncated=len(candidates) > MAX_RELATIONSHIPS or len(warnings) > MAX_WARNINGS,
    )


def _failure(code: str, message: str, field: str | None = None) -> DataProfileResponse:
    return DataProfileResponse(status="ERROR", error=EvaluationError(code=code, message=message, field=field))


def _data_profile_worker(payload: bytes, workdir: str, options: dict) -> bytes:
    request = DataProfileRequest.model_validate_json(payload)
    try:
        tables = engine.parse_and_limit_tables(request.tables)
        connection = duckdb.connect(":memory:")
        try:
            engine._configure_connection(connection, workdir, options)
            load_tables_bulk(connection, tables, workdir)
            engine._lock_down_connection(connection)
            response = build_data_profile(connection, tables)
        finally:
            connection.close()
    except DatasetValidationError as exc:
        response = _failure(exc.code, str(exc), exc.field)
    return response.model_dump_json().encode("utf-8")


def profile_data(request: DataProfileRequest) -> DataProfileResponse:
    try:
        data = run_isolated(
            _data_profile_worker,
            request.model_dump_json().encode("utf-8"),
            deadline_seconds=engine.QUERY_TIMEOUT_SECONDS,
            max_output_bytes=MAX_OUTPUT_BYTES,
            limits=WorkerLimits.from_env(),
            options=engine._worker_options(),
        )
        return DataProfileResponse.model_validate_json(data)
    except WorkerTimeout:
        return _failure("QUERY_TIMEOUT", "Profiling the datasets exceeded the time limit.")
    except (WorkerCrashed, WorkerError) as exc:
        logger.error("Data profile worker failed: %s", type(exc).__name__)
    except Exception as exc:  # noqa: BLE001 - sanitised
        logger.error("Data profile failed: %s", type(exc).__name__)
    return _failure("EXECUTION_ERROR", "The datasets could not be profiled safely.")
