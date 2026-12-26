import re

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError


class SqlValidationError(Exception):
    """``function_name`` is set when the query was rejected for calling a function
    that is not allow-listed. It is always a plain identifier (never arbitrary
    user text) so callers may show it. The public message stays generic because
    the evaluation endpoint's contract pins it; the AI planner shows the name."""

    def __init__(self, message: str, function_name: str | None = None) -> None:
        super().__init__(message)
        self.function_name = function_name


ALLOWED_FUNCTIONS = {
    "abs",
    "avg",
    "case",
    "cast",
    "ceil",
    "ceiling",
    "coalesce",
    "concat",
    "count",
    "date_part",
    "date_trunc",
    "floor",
    "if",
    "length",
    "lower",
    "max",
    "min",
    "nullif",
    "round",
    "substr",
    "substring",
    "sum",
    "upper",
}


def _function_name(function: exp.Func) -> str:
    if isinstance(function, exp.Anonymous) and isinstance(function.this, str):
        return function.this.lower()
    return function.sql_name().lower()


_CALL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]{0,63})\s*\(")


def _written_function_name(function: exp.Func) -> str:
    """The function as the user wrote it (STRFTIME, not sqlglot's TIME_TO_STR)."""
    try:
        match = _CALL_RE.match(function.sql(dialect="duckdb"))
    except Exception:  # noqa: BLE001 - naming is best effort
        match = None
    name = match.group(1) if match else _function_name(function)
    return name.upper() if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name) else "UNKNOWN"


def validate_select(query: str, allowed_tables: set[str]) -> None:
    try:
        statements = parse(query, read="duckdb")
    except SqlglotError as exc:
        raise SqlValidationError("The SQL query could not be parsed.") from exc

    if len(statements) != 1:
        raise SqlValidationError("Exactly one SQL statement is allowed.")

    statement = statements[0]
    if not isinstance(statement, (exp.Select, exp.Union)):
        raise SqlValidationError("Only a read-only SELECT query is allowed.")

    with_expression = statement.args.get("with_")
    if with_expression is not None and with_expression.args.get("recursive"):
        raise SqlValidationError("Recursive CTEs are not allowed.")

    cte_names = {
        cte.alias_or_name.lower() for cte in statement.find_all(exp.CTE)
    }
    referenced_tables = {
        table.name.lower()
        for table in statement.find_all(exp.Table)
        if table.name
    }
    if any(table.db or table.catalog for table in statement.find_all(exp.Table)):
        raise SqlValidationError("Qualified table references are not allowed.")
    unknown_tables = referenced_tables - {name.lower() for name in allowed_tables}
    unknown_tables -= cte_names
    if unknown_tables:
        raise SqlValidationError("The query references an unavailable table.")

    for function in statement.find_all(exp.Func):
        if _function_name(function) not in ALLOWED_FUNCTIONS:
            raise SqlValidationError(
                "The query uses an unsupported function.", function_name=_written_function_name(function)
            )
