import csv
import io
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import duckdb


IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_ROWS_PER_TABLE = 100_000
MAX_DECIMAL_PRECISION = 38
MAX_DECIMAL_SCALE = 18
# DuckDB's CSV reader rejects lines over 2 MiB by default. A row can be as large
# as the table (5 MiB), and the canonical rewrite may double quote characters.
MAX_LINE_BYTES = 16 * 1024 * 1024


class DatasetValidationError(Exception):
    def __init__(
        self,
        message: str,
        field: str | None = None,
        code: str = "INVALID_DATASET",
    ) -> None:
        super().__init__(message)
        self.field = field
        self.code = code


@dataclass(frozen=True)
class CsvTable:
    name: str
    columns: list[str]
    column_types: list[str]
    rows: list[list[str | None]]


def validate_identifier(value: str, field: str) -> str:
    if not IDENTIFIER_RE.fullmatch(value):
        raise DatasetValidationError(
            f"{field} must be a simple SQL identifier.", field
        )
    return value


def _validate_decimal(value: str, field: str) -> Decimal:
    try:
        decimal_value = Decimal(value)
    except InvalidOperation as exc:
        raise DatasetValidationError(
            "A numeric column contains an invalid value.", field
        ) from exc
    if not decimal_value.is_finite():
        raise DatasetValidationError(
            "A numeric column contains a non-finite value.", field
        )

    sign, digits, exponent = decimal_value.as_tuple()
    del sign
    integer_digits = max(len(digits) + exponent, 0)
    scale = max(-exponent, 0)
    if scale > MAX_DECIMAL_SCALE or integer_digits + scale > MAX_DECIMAL_PRECISION:
        raise DatasetValidationError(
            "A numeric value exceeds the supported decimal precision or scale.",
            field,
        )
    return decimal_value


def _infer_column_type(values: list[str | None], field: str) -> str:
    non_empty = [value for value in values if value not in (None, "")]
    if not non_empty:
        return "VARCHAR"

    if all(re.fullmatch(r"[-+]?\d+", value) for value in non_empty):
        if all(-(2**63) <= int(value) <= 2**63 - 1 for value in non_empty):
            return "BIGINT"
        for value in non_empty:
            _validate_decimal(value, field)
        return f"DECIMAL({MAX_DECIMAL_PRECISION}, {MAX_DECIMAL_SCALE})"

    for value in non_empty:
        try:
            Decimal(value)
        except InvalidOperation:
            return "VARCHAR"
        _validate_decimal(value, field)
    return f"DECIMAL({MAX_DECIMAL_PRECISION}, {MAX_DECIMAL_SCALE})"


def parse_csv_table(name: str, csv_content: str, field: str) -> CsvTable:
    validate_identifier(name, f"{field}.name")
    if len(csv_content.encode("utf-8")) > MAX_CSV_BYTES:
        raise DatasetValidationError(
            f"{field}.csv exceeds the maximum allowed size.", f"{field}.csv"
        )

    reader = csv.reader(io.StringIO(csv_content, newline=""), strict=True)
    try:
        headers = next(reader)
    except StopIteration as exc:
        raise DatasetValidationError(
            f"{field}.csv must contain a header row.", f"{field}.csv"
        ) from exc
    except csv.Error as exc:
        raise DatasetValidationError(
            f"{field}.csv is malformed.", f"{field}.csv"
        ) from exc

    if not headers or any(not header for header in headers):
        raise DatasetValidationError(
            f"{field}.csv must contain non-empty column names.", f"{field}.csv"
        )
    for index, header in enumerate(headers):
        validate_identifier(header, f"{field}.csv header {index + 1}")
    if len({header.lower() for header in headers}) != len(headers):
        raise DatasetValidationError(
            f"{field}.csv contains duplicate column names.", f"{field}.csv"
        )

    rows: list[list[str | None]] = []
    try:
        for row_number, row in enumerate(reader, start=2):
            if len(rows) >= MAX_ROWS_PER_TABLE:
                raise DatasetValidationError(
                    f"{field}.csv exceeds the maximum row count.", f"{field}.csv"
                )
            if len(row) != len(headers):
                raise DatasetValidationError(
                    f"{field}.csv row {row_number} has the wrong number of fields.",
                    f"{field}.csv",
                )
            rows.append([value if value != "" else None for value in row])
    except csv.Error as exc:
        raise DatasetValidationError(
            f"{field}.csv is malformed.", f"{field}.csv"
        ) from exc

    column_values = list(zip(*rows)) if rows else [[] for _ in headers]
    column_types = [
        _infer_column_type(list(values), f"{field}.csv column {index + 1}")
        for index, values in enumerate(column_values)
    ]
    return CsvTable(name, headers, column_types, rows)


def quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def load_tables(connection: duckdb.DuckDBPyConnection, tables: list[CsvTable]) -> None:
    for table in tables:
        columns_sql = ", ".join(
            f"{quote_identifier(column)} {column_type}"
            for column, column_type in zip(table.columns, table.column_types)
        )
        connection.execute(
            f"CREATE TABLE {quote_identifier(table.name)} ({columns_sql})"
        )
        if table.rows:
            placeholders = ", ".join("?" for _ in table.columns)
            connection.executemany(
                f"INSERT INTO {quote_identifier(table.name)} VALUES ({placeholders})",
                table.rows,
            )


def _sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def load_tables_bulk(
    connection: duckdb.DuckDBPyConnection, tables: list[CsvTable], workdir: str
) -> None:
    """Load validated tables with DuckDB's CSV reader instead of row-by-row inserts.

    ``load_tables`` (executemany) needs ~40 s for 100k rows x 10 columns;
    this takes well under a second. The rows are re-written as a canonical CSV
    into the private job directory and read back as VARCHAR, then cast to the
    inferred column types, which is the same string-to-type conversion the
    executemany path performed. ``tests/test_isolation.py`` compares both
    loaders on edge-case values.

    Must be called while external access is still enabled, i.e. before the
    caller locks the connection down. Everything interpolated into SQL is a
    validated identifier, an inferred type name, or a path we created.
    """
    load_dir = os.path.join(workdir, "load")
    os.makedirs(load_dir, exist_ok=True)
    for index, table in enumerate(tables):
        columns_sql = ", ".join(
            f"{quote_identifier(column)} {column_type}"
            for column, column_type in zip(table.columns, table.column_types)
        )
        table_sql = quote_identifier(table.name)
        connection.execute(f"CREATE TABLE {table_sql} ({columns_sql})")
        if not table.rows:
            continue
        path = os.path.join(load_dir, f"table_{index}.csv")
        with open(path, "w", newline="", encoding="utf-8") as csv_file:
            writer = csv.writer(csv_file, lineterminator="\n")
            # The header row keeps DuckDB's BOM stripping away from real data.
            writer.writerow(table.columns)
            writer.writerows(table.rows)
        varchar_columns = ", ".join(
            f"{_sql_string(column)}: 'VARCHAR'" for column in table.columns
        )
        select_sql = ", ".join(
            f"CAST({quote_identifier(column)} AS {column_type})"
            for column, column_type in zip(table.columns, table.column_types)
        )
        connection.execute(
            f"INSERT INTO {table_sql} SELECT {select_sql} FROM read_csv("
            f"{_sql_string(path)}, header=true, columns={{{varchar_columns}}}, "
            "nullstr='', all_varchar=true, auto_detect=false, delimiter=',', "
            f"quote='\"', escape='\"', new_line='\\n', max_line_size={MAX_LINE_BYTES})"
        )
        os.unlink(path)
