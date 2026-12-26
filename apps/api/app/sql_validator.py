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


def _visible_cte_names(table: exp.Table) -> set[str]:
    """Names of the CTEs in scope at the point where ``table`` is referenced.

    A query's CTEs are visible to that query and its subqueries, nowhere else.
    Inside the WITH clause a CTE sees only those declared before it: anywhere
    else the name would resolve to a DuckDB catalog view, not to the CTE.
    """
    names: set[str] = set()
    child: exp.Expression = table
    node = table.parent
    while node is not None:
        if isinstance(node, exp.With):
            for cte in node.expressions:
                if cte is child:
                    break
                names.add(cte.alias_or_name.lower())
        else:
            with_clause = node.args.get("with_")
            if with_clause is not None and with_clause is not child:
                names.update(cte.alias_or_name.lower() for cte in with_clause.expressions)
        child, node = node, node.parent
    return names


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

    if any(clause.args.get("recursive") for clause in statement.find_all(exp.With)):
        raise SqlValidationError("Recursive CTEs are not allowed.")

    if any(table.db or table.catalog for table in statement.find_all(exp.Table)):
        raise SqlValidationError("Qualified table references are not allowed.")
    allowed = {name.lower() for name in allowed_tables}
    if any(
        table.name
        and table.name.lower() not in allowed
        and table.name.lower() not in _visible_cte_names(table)
        for table in statement.find_all(exp.Table)
    ):
        raise SqlValidationError("The query references an unavailable table.")

    for function in statement.find_all(exp.Func):
        if _function_name(function) not in ALLOWED_FUNCTIONS:
            raise SqlValidationError(
                "The query uses an unsupported function.", function_name=_written_function_name(function)
            )
