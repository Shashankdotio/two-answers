from sqlglot import exp, parse
from sqlglot.errors import ParseError


class SqlValidationError(Exception):
    pass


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


def validate_select(query: str, allowed_tables: set[str]) -> None:
    try:
        statements = parse(query, read="duckdb")
    except ParseError as exc:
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
            raise SqlValidationError("The query uses an unsupported function.")
