"""The ``group_aggregate`` business rule: independent oracle and comparison.

A rule says: "aggregate <measure> per <group columns> over <source_table>
(optionally filtered), and the query's output must equal that". The expected
values are computed here, by our own SQL over the original tables, from the
approved rule parameters only. The query under test and the LLM are never
consulted for the expected values.
"""

import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field
from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from app.dataset_loader import CsvTable, quote_identifier
from app.evaluation_engine import (
    MAX_VALUES_IN_EVIDENCE,
    _decimal,
    _error,
    _EvidenceCollector,
    _json_value,
    _normalize_key,
    _response,
)
from app.evaluation_models import (
    AssertionEvidence,
    Counterexamples,
    EvaluationAssertion,
    EvaluationResponse,
)

RULE_TYPE = "group_aggregate"
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

Aggregation = Literal["sum", "count", "count_distinct"]
FilterOp = Literal["=", "!=", "<", "<=", ">", ">=", "in", "is_null", "is_not_null"]
SQL_OPS = {"=": "=", "!=": "<>", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
NUMERIC_OPS = {"=", "!=", "<", "<=", ">", ">=", "in", "is_null", "is_not_null"}
TEXT_OPS = {"=", "!=", "in", "is_null", "is_not_null"}
MAX_FILTERS = 5
MAX_IN_VALUES = 20


class RuleFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str = Field(min_length=1, max_length=128)
    table: str | None = Field(default=None, max_length=128)
    op: FilterOp
    value: str | None = Field(default=None, max_length=200)
    values: list[str] = Field(default_factory=list, max_length=MAX_IN_VALUES)


class GroupAggregateRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64)
    type: Literal["group_aggregate"] = RULE_TYPE
    source_table: str = Field(min_length=1, max_length=128)
    group_by: list[str] = Field(min_length=1, max_length=2)
    aggregation: Aggregation
    measure: str | None = Field(default=None, max_length=128)
    filters: list[RuleFilter] = Field(default_factory=list, max_length=MAX_FILTERS)
    result_group_columns: list[str] = Field(min_length=1, max_length=2)
    result_measure: str = Field(min_length=1, max_length=128)
    rationale: str = Field(default="", max_length=600)


Cardinality = Literal["one_to_one", "one_to_many", "many_to_one", "many_to_many"]


class JoinSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left_table: str = Field(min_length=1, max_length=128)
    left_column: str = Field(min_length=1, max_length=128)
    right_table: str = Field(min_length=1, max_length=128)
    right_column: str = Field(min_length=1, max_length=128)
    join_type: Literal["inner", "left", "right", "full"] = "inner"
    # Read from left_table (source) to right_table (target): many orders to one customer is
    # "many_to_one". None means the rule-level expected_cardinality applies to this join.
    cardinality: Cardinality | None = None


class MultiTableAggregateRule(BaseModel):
    """A rule whose independent oracle is an approved, bounded join graph."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64)
    type: Literal["multi_table_aggregate"] = "multi_table_aggregate"
    source_tables: list[str] = Field(min_length=2, max_length=3)
    joins: list[JoinSpec] = Field(min_length=1, max_length=2)
    expected_cardinality: Cardinality | None = None  # default for joins that declare none
    group_by: list[str] = Field(min_length=1, max_length=2)  # qualified table.column
    aggregation: Aggregation
    measure: str | None = Field(default=None, max_length=256)  # qualified table.column
    filters: list[RuleFilter] = Field(default_factory=list, max_length=MAX_FILTERS)
    result_group_columns: list[str] = Field(min_length=1, max_length=2)
    result_measure: str = Field(min_length=1, max_length=128)
    rationale: str = Field(default="", max_length=600)


# --------------------------------------------------------------------------
# Schema access
# --------------------------------------------------------------------------

def is_numeric(column_type: str) -> bool:
    return column_type.upper().startswith(("BIGINT", "DECIMAL", "INT", "DOUBLE"))


class SchemaIndex:
    """Case-insensitive table/column lookup with the engine's inferred types."""

    def __init__(self, tables: dict[str, dict[str, str]]) -> None:
        # {table: {column: type}} with the original spelling preserved.
        self.tables = tables
        self._by_lower = {t.lower(): t for t in tables}

    @classmethod
    def from_csv_tables(cls, tables: list[CsvTable]) -> "SchemaIndex":
        return cls({t.name: dict(zip(t.columns, t.column_types)) for t in tables})

    def table(self, name: str) -> str | None:
        return self._by_lower.get(name.lower())

    def column(self, table: str, name: str) -> tuple[str, str] | None:
        actual_table = self.table(table)
        if actual_table is None:
            return None
        for column, column_type in self.tables[actual_table].items():
            if column.lower() == name.lower():
                return column, column_type
        return None


# --------------------------------------------------------------------------
# Rendering and static checks
# --------------------------------------------------------------------------

def _quote_value(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def render_rule(rule: GroupAggregateRule) -> str:
    """Human-readable rule text built only from the parameters. This is what
    the user approves, not any model-written prose."""
    groups = ", ".join(f"`{g}`" for g in rule.group_by)
    if rule.aggregation == "sum":
        what = f"Sum of `{rule.measure}`"
    elif rule.aggregation == "count":
        what = "Number of rows"
    else:
        what = f"Number of distinct `{rule.measure}` values"
    text = f"{what} per {groups} in `{rule.source_table}`"
    parts = []
    for f in rule.filters:
        if f.op in ("is_null", "is_not_null"):
            parts.append(f"`{f.column}` {'IS NULL' if f.op == 'is_null' else 'IS NOT NULL'}")
        elif f.op == "in":
            parts.append(f"`{f.column}` IN ({', '.join(_quote_value(v) for v in f.values)})")
        else:
            parts.append(f"`{f.column}` {f.op} {_quote_value(f.value or '')}")
    if parts:
        text += " where " + " and ".join(parts)
    text += (
        f". The query must return exactly one row per group, with the group in "
        f"{', '.join(f'`{c}`' for c in rule.result_group_columns)} and the value in "
        f"`{rule.result_measure}`. Groups with no matching source rows are not expected."
    )
    return text


def _coerce(value: str, column_type: str) -> Decimal | str:
    if not is_numeric(column_type):
        return value
    number = Decimal(value.strip())  # InvalidOperation handled by caller
    if not number.is_finite():
        raise InvalidOperation
    return number


def rule_problems(rule: GroupAggregateRule, schema: SchemaIndex) -> list[str]:
    """Reference/type problems with the rule itself, independent of any SQL."""
    problems: list[str] = []
    table = schema.table(rule.source_table)
    if table is None:
        return [f"Table `{rule.source_table}` does not exist."]
    if len({g.lower() for g in rule.group_by}) != len(rule.group_by):
        problems.append("Group columns must be distinct.")
    for group in rule.group_by:
        if schema.column(table, group) is None:
            problems.append(f"Group column `{group}` does not exist in `{table}`.")
    if len(rule.result_group_columns) != len(rule.group_by):
        problems.append("There must be one result group column per group column.")
    for name in [*rule.result_group_columns, rule.result_measure]:
        if not IDENTIFIER_RE.fullmatch(name):
            problems.append(f"Result column name `{name[:40]}` is not a simple identifier.")
    names = [n.lower() for n in rule.result_group_columns] + [rule.result_measure.lower()]
    if len(set(names)) != len(names):
        problems.append("Result column names must be distinct.")

    measure = schema.column(table, rule.measure) if rule.measure else None
    if rule.aggregation == "count":
        if rule.measure:
            problems.append("`count` takes no measure column.")
    elif not rule.measure:
        problems.append(f"`{rule.aggregation}` needs a measure column.")
    elif measure is None:
        problems.append(f"Measure column `{rule.measure}` does not exist in `{table}`.")
    elif rule.aggregation == "sum" and not is_numeric(measure[1]):
        problems.append(f"Measure column `{rule.measure}` is not numeric, so it cannot be summed.")

    for f in rule.filters:
        found = schema.column(table, f.column)
        if found is None:
            problems.append(f"Filter column `{f.column}` does not exist in `{table}`.")
            continue
        allowed = NUMERIC_OPS if is_numeric(found[1]) else TEXT_OPS
        if f.op not in allowed:
            problems.append(f"Operator `{f.op}` is not supported for column `{f.column}` ({found[1]}).")
            continue
        if f.op in ("is_null", "is_not_null"):
            continue
        supplied = f.values if f.op == "in" else ([f.value] if f.value is not None else [])
        if not supplied:
            problems.append(f"Filter on `{f.column}` needs a value.")
            continue
        for value in supplied:
            try:
                _coerce(value, found[1])
            except InvalidOperation:
                problems.append(f"Filter value for numeric column `{f.column}` is not a number.")
                break
    return problems


def _qualified(value: str) -> tuple[str, str] | None:
    parts = value.split(".")
    return (parts[0], parts[1]) if len(parts) == 2 and all(IDENTIFIER_RE.fullmatch(p) for p in parts) else None


def multi_table_rule_problems(rule: MultiTableAggregateRule, schema: SchemaIndex) -> list[str]:
    """Static checks for a bounded join rule; data-dependent checks happen at execution."""
    problems: list[str] = []
    tables = [schema.table(t) for t in rule.source_tables]
    if len({t.lower() for t in rule.source_tables}) != len(rule.source_tables):
        problems.append("Source tables must be distinct.")
    if any(t is None for t in tables):
        problems.append("Every source table must exist in the uploaded schema.")
    if len(rule.joins) != len(rule.source_tables) - 1:
        problems.append("The join graph must contain exactly one join for each additional source table.")
    declared = [join_cardinality(rule, join) for join in rule.joins]
    if None in declared:
        problems.append("Every join must declare its cardinality, read from its left table to its right table.")
    elif rule.expected_cardinality and rule.expected_cardinality not in [*declared, "many_to_many"]:
        problems.append("The rule-level cardinality contradicts the cardinality declared on its joins.")
    if "many_to_many" in [rule.expected_cardinality, *declared]:
        problems.append("Many-to-many relationships are not supported because their aggregate cardinality is ambiguous.")
    seen = {rule.source_tables[0].lower()} if rule.source_tables else set()
    for join in rule.joins:
        if join.join_type != "inner":
            problems.append("Only inner joins are supported by the deterministic oracle.")
        left, right = schema.table(join.left_table), schema.table(join.right_table)
        if left is None or right is None or left.lower() not in {t.lower() for t in rule.source_tables} or right.lower() not in {t.lower() for t in rule.source_tables}:
            problems.append("Every join must connect declared source tables.")
            continue
        if schema.column(left, join.left_column) is None or schema.column(right, join.right_column) is None:
            problems.append("Every join key must exist in its declared table.")
        if join.left_table.lower() not in seen:
            problems.append("Joins must form a connected graph in source-table order.")
        if join.right_table.lower() in seen:
            problems.append("A source table may be introduced by only one join.")
        seen.add(join.right_table.lower())
    if len(seen) != len(rule.source_tables):
        problems.append("All source tables must be connected by the declared joins.")

    qualified_columns: list[tuple[str, str]] = []
    for value in [*rule.group_by, *( [rule.measure] if rule.measure else [])]:
        parsed = _qualified(value)
        if parsed is None:
            problems.append(f"Column reference `{value[:80]}` must be qualified as table.column.")
            continue
        qualified_columns.append(parsed)
    for table, column in qualified_columns:
        actual = schema.table(table)
        if actual is None or actual.lower() not in {t.lower() for t in rule.source_tables} or schema.column(actual, column) is None:
            problems.append(f"Column `{table}.{column}` does not exist in the declared source tables.")
    if len({g.lower() for g in rule.group_by}) != len(rule.group_by):
        problems.append("Group columns must be distinct.")
    if len(rule.result_group_columns) != len(rule.group_by):
        problems.append("There must be one result group column per group column.")
    result_names = [*rule.result_group_columns, rule.result_measure]
    if len({n.lower() for n in result_names}) != len(result_names) or any(not IDENTIFIER_RE.fullmatch(n) for n in result_names):
        problems.append("Result column names must be distinct simple identifiers.")
    if rule.aggregation == "count":
        if rule.measure:
            problems.append("`count` takes no measure column.")
    elif not rule.measure:
        problems.append(f"`{rule.aggregation}` needs a measure column.")
    else:
        parsed = _qualified(rule.measure)
        if parsed and schema.table(parsed[0]) and (column := schema.column(parsed[0], parsed[1])):
            if rule.aggregation == "sum" and not is_numeric(column[1]):
                problems.append(f"Measure column `{rule.measure}` is not numeric, so it cannot be summed.")
    for f in rule.filters:
        if not f.table or schema.table(f.table) is None or f.table.lower() not in {t.lower() for t in rule.source_tables}:
            problems.append(f"Filter `{f.column}` must name one declared source table.")
        elif schema.column(f.table, f.column) is None:
            problems.append(f"Filter column `{f.table}.{f.column}` does not exist.")
    return problems


def join_cardinality(rule: MultiTableAggregateRule, join: JoinSpec) -> str | None:
    return join.cardinality or rule.expected_cardinality


def join_shape_problems(rule: MultiTableAggregateRule, is_unique: Callable[[str, str], bool]) -> list[str]:
    """Checks the declared relationships against key uniqueness measured from the data.
    ``is_unique(table, column)``: no key value occurs on more than one row. Planning
    (from the profile) and verification (from the database) share this function."""
    problems: list[str] = []
    for join in rule.joins:
        declared = join_cardinality(rule, join)
        left = f"{join.left_table}.{join.left_column}"
        right = f"{join.right_table}.{join.right_column}"
        left_one, right_one = is_unique(join.left_table, join.left_column), is_unique(join.right_table, join.right_column)
        needs_left = declared in ("one_to_one", "one_to_many")
        needs_right = declared in ("one_to_one", "many_to_one")
        if (needs_left and not left_one) or (needs_right and not right_one):
            actual = {(True, True): "one_to_one", (True, False): "one_to_many",
                      (False, True): "many_to_one", (False, False): "many_to_many"}[left_one, right_one]
            problems.append(
                f"The uploaded data does not satisfy the declared {str(declared).replace('_', '-')} relationship "
                f"`{left}` -> `{right}`: its keys are {actual.replace('_', '-')} in that direction."
            )
    if problems or rule.aggregation == "count_distinct":
        return problems

    # Fan-out: every row being aggregated must appear at most once in the joined result. From
    # that table (the grain), each step along the join tree must lead to a unique key.
    def keeps_grain(start: str) -> bool:
        seen, frontier = {start}, [start]
        while frontier:
            here = frontier.pop()
            for join in rule.joins:
                ends = [(join.left_table.lower(), join.left_column), (join.right_table.lower(), join.right_column)]
                for (near, _), (far, far_column) in (ends, ends[::-1]):
                    if near == here and far not in seen:
                        if not is_unique(far, far_column):
                            return False
                        seen.add(far)
                        frontier.append(far)
        return True

    if rule.aggregation == "sum" and rule.measure:
        if not keeps_grain(rule.measure.split(".")[0].lower()):
            problems.append(
                f"The joins repeat rows of `{rule.measure.split('.')[0]}`, so summing `{rule.measure}` "
                "would count the same value more than once."
            )
    elif rule.aggregation == "count" and not any(keeps_grain(t.lower()) for t in rule.source_tables):
        problems.append("The joins multiply independent sets of rows, so a row count has no defined meaning.")
    return problems


def render_multi_table_rule(rule: MultiTableAggregateRule) -> str:
    groups = ", ".join(f"`{g}`" for g in rule.group_by)
    what = "Number of rows" if rule.aggregation == "count" else f"{rule.aggregation.title()} of `{rule.measure}`"
    joins = "; ".join(
        f"`{j.left_table}.{j.left_column}` = `{j.right_table}.{j.right_column}` ({join_cardinality(rule, j)})"
        for j in rule.joins
    )
    filters = ""
    if rule.filters:
        filters = " where " + " and ".join(f"`{f.table}.{f.column}` {f.op} {_quote_value(f.value or '')}" for f in rule.filters)
    return (
        f"{what} per {groups} across `{', '.join(rule.source_tables)}` joined by {joins}{filters}. "
        f"The query must return exactly one row per group, with the value in `{rule.result_measure}`."
    )


def result_mapping_problems(sql: str, rule: GroupAggregateRule) -> list[str]:
    """The result group columns must be direct references to the source group
    columns. Otherwise (e.g. a customer *name* from a joined table) the rows
    can't be matched to the oracle and a FAIL would be misleading."""
    try:
        statement = parse_one(sql, read="duckdb")
    except ParseError:
        return []
    selects = list(statement.selects)
    names = list(statement.named_selects)
    if any(isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star)) for e in selects):
        return []
    if len(selects) != len(names):
        return []
    by_name = {n.lower(): e for n, e in zip(names, selects)}
    problems = []
    for group, result in zip(rule.group_by, rule.result_group_columns):
        expression = by_name.get(result.lower())
        if expression is None:
            continue  # reported as RESULT_COLUMN_NOT_FOUND when evaluated
        inner = expression.this if isinstance(expression, exp.Alias) else expression
        if not (isinstance(inner, exp.Column) and inner.name.lower() == group.lower()):
            problems.append(
                f"Result column `{result}` is not a direct reference to the source column "
                f"`{group}`, so its groups cannot be matched to the source data."
            )
    return problems


# --------------------------------------------------------------------------
# Oracle and comparison
# --------------------------------------------------------------------------

def _inconclusive(rule: GroupAggregateRule | None, text: str, issue: str, message: str) -> EvaluationResponse:
    assertion = EvaluationAssertion(
        id=rule.id if rule else "rule",
        name=text,
        status="INCONCLUSIVE",
        evidence=[AssertionEvidence(issue=issue, message=message)],
        total_affected=1,
    )
    return _response(
        "INCONCLUSIVE",
        "Evaluation is inconclusive",
        message,
        "This requirement cannot be verified by the supported rule catalog.",
        assertions=[assertion],
    )


def inconclusive_unsupported(rule_id: str, text: str, message: str) -> EvaluationResponse:
    assertion = EvaluationAssertion(
        id=rule_id,
        name=text,
        status="INCONCLUSIVE",
        evidence=[AssertionEvidence(issue="unsupported_rule", message=message)],
        total_affected=1,
    )
    return _response(
        "INCONCLUSIVE",
        "Evaluation is inconclusive",
        message,
        "This requirement cannot be verified by the supported rule catalog.",
        assertions=[assertion],
    )


def _where_clause(rule: GroupAggregateRule, schema: SchemaIndex, table: str) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    for f in rule.filters:
        column, column_type = schema.column(table, f.column)  # validated by rule_problems
        quoted = quote_identifier(column)
        if f.op == "is_null":
            clauses.append(f"{quoted} IS NULL")
        elif f.op == "is_not_null":
            clauses.append(f"{quoted} IS NOT NULL")
        elif f.op == "in":
            clauses.append(f"{quoted} IN ({', '.join('?' for _ in f.values)})")
            params.extend(_coerce(v, column_type) for v in f.values)
        else:
            clauses.append(f"{quoted} {SQL_OPS[f.op]} ?")
            params.append(_coerce(f.value or "", column_type))
    return (" AND ".join(clauses) if clauses else "TRUE"), params


def evaluate_group_rule(
    connection: duckdb.DuckDBPyConnection,
    rule: GroupAggregateRule,
    schema: SchemaIndex,
    columns: list[str],
    rows: list[tuple],
) -> EvaluationResponse:
    """Compare the query output (``columns``/``rows``) with the oracle."""
    text = render_rule(rule)
    problems = rule_problems(rule, schema)
    if problems:
        return _error("INVALID_RULE", problems[0], f"rules.{rule.id}")

    table = schema.table(rule.source_table)
    assert table is not None
    group_info = [schema.column(table, g) for g in rule.group_by]
    group_cols = [quote_identifier(c) for c, _ in group_info]  # type: ignore[misc]
    group_types = [t for _, t in group_info]  # type: ignore[misc]
    measure_col = quote_identifier(schema.column(table, rule.measure)[0]) if rule.measure else None  # type: ignore[index]
    where, params = _where_clause(rule, schema, table)
    source = quote_identifier(table)

    # Data conditions that would make the oracle ambiguous.
    null_group = " OR ".join(f"{c} IS NULL" for c in group_cols)
    if connection.execute(f"SELECT COUNT(*) FROM {source} WHERE ({where}) AND ({null_group})", params).fetchone()[0]:
        return _error("NULL_GROUP_KEY", "NULL group keys are not allowed in the filtered source rows.", f"rules.{rule.id}")
    if rule.aggregation == "sum" and connection.execute(
        f"SELECT COUNT(*) FROM {source} WHERE ({where}) AND {measure_col} IS NULL", params
    ).fetchone()[0]:
        return _error("NULL_SOURCE_MEASURE", "NULL source measures are not allowed in the filtered source rows.", f"rules.{rule.id}")

    aggregate = {
        "sum": f"SUM({measure_col})",
        "count": "COUNT(*)",
        "count_distinct": f"COUNT(DISTINCT {measure_col})",
    }[rule.aggregation]
    expected_rows = connection.execute(
        f"SELECT {', '.join(group_cols)}, {aggregate} AS expected_measure "
        f"FROM {source} WHERE {where} GROUP BY {', '.join(group_cols)}",
        params,
    ).fetchall()
    expected: dict[tuple, Decimal | None] = {
        tuple(_normalize_key(v, t) for v, t in zip(row[:-1], group_types)): _decimal(row[-1])
        for row in expected_rows
    }

    lowered = [c.lower() for c in columns]
    if len(lowered) != len(set(lowered)):
        return _error("RESULT_COLUMNS_AMBIGUOUS", "The query result contains duplicate column names.", "query result")
    index = {c: i for i, c in enumerate(lowered)}
    wanted = [*rule.result_group_columns, rule.result_measure]
    if any(name.lower() not in index for name in wanted):
        return _error("RESULT_COLUMN_NOT_FOUND", "The query result is missing a required column.", "query result")
    group_idx = [index[c.lower()] for c in rule.result_group_columns]
    measure_idx = index[rule.result_measure.lower()]

    actual_by_key: dict[tuple, list[Decimal | None]] = defaultdict(list)
    all_values: list[Decimal | None] = []
    for row in rows:
        key = tuple(_normalize_key(row[i], t) for i, t in zip(group_idx, group_types))
        value = _decimal(row[measure_idx])
        actual_by_key[key].append(value)
        all_values.append(value)

    def show(key: tuple) -> Any:
        shown = [_json_value(part) for part in key]
        return shown[0] if len(shown) == 1 else shown

    def counter_row(key: tuple, expected_value: Any, actual_value: Any) -> list[Any]:
        shown = [_json_value(part) for part in key]
        return [*shown, expected_value, actual_value]

    collector = _EvidenceCollector()
    for key, expected_value in expected.items():
        values = actual_by_key.pop(key, [])
        if not values:
            collector.add(
                AssertionEvidence(
                    issue="missing_entity",
                    message="An expected group is missing from the query result.",
                    entity=show(key),
                    expected=_json_value(expected_value),
                ),
                counter_row(key, _json_value(expected_value), None),
            )
        elif len(values) > 1:
            sample = [_json_value(v) for v in values[:MAX_VALUES_IN_EVIDENCE]]
            collector.add(
                AssertionEvidence(
                    issue="duplicate_result_row",
                    message="A group appears more than once in the query result.",
                    entity=show(key),
                    expected=_json_value(expected_value),
                    actual=sample,
                ),
                counter_row(key, _json_value(expected_value), sample),
            )
        elif values[0] != expected_value:
            collector.add(
                AssertionEvidence(
                    issue="measure_mismatch",
                    message="The group's measure does not match the source-table oracle.",
                    entity=show(key),
                    expected=_json_value(expected_value),
                    actual=_json_value(values[0]),
                ),
                counter_row(key, _json_value(expected_value), _json_value(values[0])),
            )
    for key, values in actual_by_key.items():
        sample = [_json_value(v) for v in values[:MAX_VALUES_IN_EVIDENCE]]
        collector.add(
            AssertionEvidence(
                issue="unexpected_entity",
                message="A group that has no matching source rows appears in the query result.",
                entity=show(key),
                actual=sample,
            ),
            counter_row(key, None, sample),
        )

    expected_total = sum((v for v in expected.values() if v is not None), start=Decimal("0"))
    actual_total: Decimal | None = (
        None if any(v is None for v in all_values) else sum(all_values, start=Decimal("0"))  # type: ignore[arg-type]
    )
    if actual_total != expected_total:
        collector.add(
            AssertionEvidence(
                issue="total_mismatch",
                message="The total of the result measure does not match the source-table total.",
                expected=_json_value(expected_total),
                actual=_json_value(actual_total),
            )
        )

    passed = collector.evidence_total == 0
    assertion = EvaluationAssertion(
        id=rule.id,
        name=text,
        status="PASS" if passed else "FAIL",
        expected=_json_value(expected_total),
        actual=_json_value(actual_total),
        evidence=collector.evidence,
        truncated=collector.evidence_truncated,
        total_affected=collector.evidence_total,
    )
    counterexamples = Counterexamples(
        columns=[*rule.result_group_columns, "expected", "actual"],
        rows=collector.counterexample_rows,
        truncated=collector.counterexample_truncated,
        total_affected=collector.counterexample_total,
    )
    return _response(
        "PASS" if passed else "FAIL",
        "Business rule satisfied" if passed else "Business rule violation detected",
        "The query satisfies the approved rule." if passed else "The query result differs from the source-table oracle.",
        "Every expected group appears exactly once with the expected value." if passed else "The query result differs from the oracle computed from the source tables.",
        assertions=[assertion],
        counterexamples=counterexamples,
    )


def multi_table_join_problems(sql: str, rule: MultiTableAggregateRule, schema: SchemaIndex) -> list[str]:
    """Ensure the approved SQL uses exactly the approved inner-join keys."""
    try:
        statement = parse_one(sql, read="duckdb")
    except ParseError:
        return []
    aliases: dict[str, str] = {}
    for table in statement.find_all(exp.Table):
        if table.name and schema.table(table.name):
            actual = schema.table(table.name)
            aliases[(table.alias or table.name).lower()] = actual  # type: ignore[assignment]
            aliases[table.name.lower()] = actual  # type: ignore[assignment]
    found: set[tuple[str, str, str, str]] = set()
    problems: list[str] = []
    join_count = 0
    for join in statement.find_all(exp.Join):
        join_count += 1
        if join.args.get("side") or join.args.get("kind") or join.args.get("method"):
            problems.append("Only inner joins matching the approved relationships are supported.")
        condition = join.args.get("on")
        if not isinstance(condition, exp.EQ) or not isinstance(condition.left, exp.Column) or not isinstance(condition.right, exp.Column):
            problems.append("Every join must use one direct equality between approved key columns.")
            continue
        left_table = aliases.get((condition.left.table or "").lower())
        right_table = aliases.get((condition.right.table or "").lower())
        if not left_table or not right_table:
            problems.append("Every join key must reference a declared source table.")
            continue
        pair = (left_table.lower(), condition.left.name.lower(), right_table.lower(), condition.right.name.lower())
        reverse = (right_table.lower(), condition.right.name.lower(), left_table.lower(), condition.left.name.lower())
        found.add(pair)
        found.add(reverse)
    expected = set()
    for join in rule.joins:
        expected.add((join.left_table.lower(), join.left_column.lower(), join.right_table.lower(), join.right_column.lower()))
        expected.add((join.right_table.lower(), join.right_column.lower(), join.left_table.lower(), join.left_column.lower()))
    if found != expected:
        problems.append("The SQL joins do not exactly match the approved join keys.")
    if join_count != len(rule.joins):
        problems.append("The SQL contains a different number of joins than the approved relationship.")
    return problems


def _group_correction(statement: exp.Expression, table: str, column: str, result: str, current: exp.Expression | None) -> str:
    """The exact edit that would expose an approved grouping key. Advice only: nothing is rewritten."""
    refs = [t.alias_or_name for t in statement.find_all(exp.Table) if t.name.lower() == table.lower()]
    if not refs:
        return f"The query never reads `{table}`: join it and select `{table}.{column}` as `{result}`."
    wanted = f"{refs[0]}.{column}" + (f" AS {result}" if result.lower() != column.lower() else "")
    if statement.args.get("with") or statement.find(exp.Subquery):
        wanted_where = " directly from the table in the outermost SELECT, not through a CTE or subquery"
    else:
        wanted_where = ""
    if any(isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star)) for e in statement.selects):
        return f"Replace `*` with explicit columns, including `{wanted}`{wanted_where}."
    if current is None:
        return f"Add `{wanted}` to the SELECT list{wanted_where}, and keep it in GROUP BY."
    return f"Change output column `{result}` to `{wanted}`{wanted_where}."


def multi_table_result_mapping_problems(sql: str, rule: MultiTableAggregateRule) -> list[str]:
    try:
        statement = parse_one(sql, read="duckdb")
    except ParseError:
        return []
    aliases = {(t.alias or t.name).lower(): t.name.lower() for t in statement.find_all(exp.Table) if t.name}
    by_name = {name.lower(): expression for name, expression in zip(statement.named_selects, statement.selects)}
    problems: list[str] = []
    for qualified, result in zip(rule.group_by, rule.result_group_columns):
        table, column = _qualified(qualified) or ("", "")
        expression = by_name.get(result.lower())
        inner = expression.this if isinstance(expression, exp.Alias) else expression
        actual_table = aliases.get(inner.table.lower()) if isinstance(inner, exp.Column) and inner.table else None
        if not isinstance(inner, exp.Column) or inner.name.lower() != column.lower() or actual_table != table.lower():
            problems.append(
                f"Result column `{result}` is not a direct reference to approved group `{qualified}`. "
                + _group_correction(statement, table, column, result, expression)
            )
    return problems


def _count_unmatched(connection: duckdb.DuckDBPyConnection, left: str, left_col: str, right: str, right_col: str) -> int:
    return connection.execute(
        f"SELECT COUNT(*) FROM {quote_identifier(left)} l WHERE l.{quote_identifier(left_col)} IS NULL "
        f"OR NOT EXISTS (SELECT 1 FROM {quote_identifier(right)} r WHERE r.{quote_identifier(right_col)} = l.{quote_identifier(left_col)})"
    ).fetchone()[0]


def _max_rows_per_key(connection: duckdb.DuckDBPyConnection, table: str, column: str) -> int:
    return connection.execute(
        f"SELECT COALESCE(MAX(rows_per_key), 0) FROM (SELECT {quote_identifier(column)} key, COUNT(*) rows_per_key "
        f"FROM {quote_identifier(table)} GROUP BY {quote_identifier(column)})"
    ).fetchone()[0]


def _cardinality_problem(connection: duckdb.DuckDBPyConnection, rule: MultiTableAggregateRule, schema: SchemaIndex) -> str | None:
    """Declared relationships are claims: each is checked against the uploaded rows."""
    def is_unique(table: str, column: str) -> bool:
        return _max_rows_per_key(connection, schema.table(table), column) <= 1

    shape = join_shape_problems(rule, is_unique)
    if shape:
        return shape[0]
    for join in rule.joins:
        left, right = schema.table(join.left_table), schema.table(join.right_table)
        declared = join_cardinality(rule, join)
        # Every row on a "many" side must find its "one"; one-to-one needs both directions.
        orphans = 0
        if declared in ("many_to_one", "one_to_one"):
            orphans += _count_unmatched(connection, left, join.left_column, right, join.right_column)
        if declared in ("one_to_many", "one_to_one"):
            orphans += _count_unmatched(connection, right, join.right_column, left, join.left_column)
        if orphans:
            return (
                f"The uploaded data does not satisfy the declared {declared.replace('_', '-')} relationship "
                f"`{join.left_table}.{join.left_column}` -> `{join.right_table}.{join.right_column}`: "
                "some keys have no match."
            )
    return None


def evaluate_multi_table_rule(
    connection: duckdb.DuckDBPyConnection,
    rule: MultiTableAggregateRule,
    schema: SchemaIndex,
    sql: str,
    columns: list[str],
    rows: list[tuple],
) -> EvaluationResponse:
    text = render_multi_table_rule(rule)
    problems = multi_table_rule_problems(rule, schema)
    if problems:
        return _inconclusive(rule, text, "invalid_multi_table_rule", problems[0])
    join_problem = multi_table_join_problems(sql, rule, schema)
    if join_problem:
        return _inconclusive(rule, text, "unapproved_join", join_problem[0])
    mapping = multi_table_result_mapping_problems(sql, rule)
    if mapping:
        return _inconclusive(rule, text, "unverifiable_result_mapping", mapping[0])
    cardinality = _cardinality_problem(connection, rule, schema)
    if cardinality:
        return _inconclusive(rule, text, "relationship_not_verified", cardinality)

    aliases = {table.lower(): f"t{index}" for index, table in enumerate(rule.source_tables)}
    from_sql = f"{quote_identifier(schema.table(rule.source_tables[0]))} {aliases[rule.source_tables[0].lower()]}"
    joined = {rule.source_tables[0].lower()}
    for join in rule.joins:
        if join.left_table.lower() not in joined:
            return _inconclusive(rule, text, "unsupported_join_graph", "The join graph is not ordered from the first source table.")
        joined.add(join.right_table.lower())
        from_sql += (
            f" JOIN {quote_identifier(schema.table(join.right_table))} {aliases[join.right_table.lower()]}"
            f" ON {aliases[join.left_table.lower()]}.{quote_identifier(join.left_column)} = "
            f"{aliases[join.right_table.lower()]}.{quote_identifier(join.right_column)}"
        )
    clauses: list[str] = []
    params: list[Any] = []
    for f in rule.filters:
        column, column_type = schema.column(f.table, f.column)  # validated above
        ref = f"{aliases[f.table.lower()]}.{quote_identifier(column)}"
        if f.op == "is_null":
            clauses.append(f"{ref} IS NULL")
        elif f.op == "is_not_null":
            clauses.append(f"{ref} IS NOT NULL")
        elif f.op == "in":
            clauses.append(f"{ref} IN ({', '.join('?' for _ in f.values)})")
            params.extend(_coerce(v, column_type) for v in f.values)
        else:
            clauses.append(f"{ref} {SQL_OPS[f.op]} ?")
            params.append(_coerce(f.value or "", column_type))
    where = " AND ".join(clauses) if clauses else "TRUE"
    group_refs, group_types = [], []
    for value in rule.group_by:
        table, column = _qualified(value)  # validated above
        actual = schema.column(table, column)
        group_refs.append(f"{aliases[table.lower()]}.{quote_identifier(actual[0])}")
        group_types.append(actual[1])
    measure_ref = None
    if rule.measure:
        table, column = _qualified(rule.measure)
        actual = schema.column(table, column)
        measure_ref = f"{aliases[table.lower()]}.{quote_identifier(actual[0])}"
    aggregate = "COUNT(*)" if rule.aggregation == "count" else f"{rule.aggregation.upper()}({measure_ref})" if rule.aggregation == "sum" else f"COUNT(DISTINCT {measure_ref})"
    expected_rows = connection.execute(
        f"SELECT {', '.join(group_refs)}, {aggregate} expected_measure FROM {from_sql} WHERE {where} GROUP BY {', '.join(group_refs)}", params
    ).fetchall()
    expected = {tuple(_normalize_key(v, t) for v, t in zip(row[:-1], group_types)): _decimal(row[-1]) for row in expected_rows}
    lowered = [c.lower() for c in columns]
    if len(lowered) != len(set(lowered)):
        return _error("RESULT_COLUMNS_AMBIGUOUS", "The query result contains duplicate column names.", "query result")
    index = {c: i for i, c in enumerate(lowered)}
    wanted = [*rule.result_group_columns, rule.result_measure]
    if any(name.lower() not in index for name in wanted):
        return _error("RESULT_COLUMN_NOT_FOUND", "The query result is missing a required column.", "query result")
    group_idx = [index[c.lower()] for c in rule.result_group_columns]
    measure_idx = index[rule.result_measure.lower()]
    actual_by_key: dict[tuple, list[Decimal | None]] = defaultdict(list)
    for row in rows:
        key = tuple(_normalize_key(row[i], t) for i, t in zip(group_idx, group_types))
        actual_by_key[key].append(_decimal(row[measure_idx]))
    collector = _EvidenceCollector()
    def show(key: tuple) -> Any:
        values = [_json_value(v) for v in key]
        return values[0] if len(values) == 1 else values
    for key, expected_value in expected.items():
        values = actual_by_key.pop(key, [])
        if not values:
            collector.add(AssertionEvidence(issue="missing_entity", message="An expected group is missing from the query result.", entity=show(key), expected=_json_value(expected_value)))
        elif len(values) > 1:
            collector.add(AssertionEvidence(issue="duplicate_result_row", message="A group appears more than once in the query result.", entity=show(key), expected=_json_value(expected_value), actual=[_json_value(v) for v in values[:MAX_VALUES_IN_EVIDENCE]]))
        elif values[0] != expected_value:
            collector.add(AssertionEvidence(issue="measure_mismatch", message="The group's measure does not match the independent joined-table oracle.", entity=show(key), expected=_json_value(expected_value), actual=_json_value(values[0])))
    for key, values in actual_by_key.items():
        collector.add(AssertionEvidence(issue="unexpected_entity", message="An unexpected group appears in the query result.", entity=show(key), actual=[_json_value(v) for v in values[:MAX_VALUES_IN_EVIDENCE]]))
    expected_total = sum((v for v in expected.values() if v is not None), start=Decimal("0"))
    actual_values = [value for values in actual_by_key.values() for value in values]
    # Include values consumed above by querying the output again through the indexed rows.
    actual_values = [_decimal(row[measure_idx]) for row in rows]
    actual_total = None if any(v is None for v in actual_values) else sum(actual_values, start=Decimal("0"))
    if actual_total != expected_total:
        collector.add(AssertionEvidence(issue="total_mismatch", message="The total of the result measure does not match the independent joined-table oracle.", expected=_json_value(expected_total), actual=_json_value(actual_total)))
    passed = collector.evidence_total == 0
    assertion = EvaluationAssertion(id=rule.id, name=text, status="PASS" if passed else "FAIL", expected=_json_value(expected_total), actual=_json_value(actual_total), evidence=collector.evidence, truncated=collector.evidence_truncated, total_affected=collector.evidence_total)
    return _response("PASS" if passed else "FAIL", "Business rule satisfied" if passed else "Business rule violation detected", "The query satisfies the approved multi-table rule." if passed else "The query result differs from the independent joined-table oracle.", "The expected result was computed from the approved source tables and relationship.", assertions=[assertion], counterexamples=Counterexamples(columns=[*rule.result_group_columns, "expected", "actual"], rows=collector.counterexample_rows, truncated=collector.counterexample_truncated, total_affected=collector.counterexample_total))
