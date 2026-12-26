"""Deterministic validation of an LLM plan. Nothing here trusts the model."""

from dataclasses import dataclass, field
from typing import Callable

from pydantic import ValidationError
from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from app.ai_models import MAX_RULES, MAX_SQL_CHARS, LlmPlan, LlmRule, ProposedRule, SqlCheck
from app.group_rules import (
    GroupAggregateRule,
    JoinSpec,
    MultiTableAggregateRule,
    RuleFilter,
    SchemaIndex,
    is_numeric,
    render_rule,
    result_mapping_problems,
    join_shape_problems,
    multi_table_join_problems,
    multi_table_result_mapping_problems,
    multi_table_rule_problems,
    render_multi_table_rule,
    rule_problems,
)
from app.sql_validator import SqlValidationError, validate_select

MAX_TEXT = 1500


def clip(text: str, limit: int = MAX_TEXT) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class PlanValidation:
    sql: str
    sql_check: SqlCheck
    rules: list[ProposedRule]
    problems: list[str] = field(default_factory=list)          # blocking; shown to the user
    warnings: list[str] = field(default_factory=list)
    # What the model may be told. Usually the same as ``problems``, but messages that
    # would quote uploaded values are replaced by value-free wording unless the user
    # opted in to sharing samples, and problems only the user can settle are omitted.
    repair_problems: list[str] = field(default_factory=list)


def column_problems(sql: str, schema: SchemaIndex) -> list[str]:
    """Columns referenced by the SQL that exist in none of the referenced tables."""
    try:
        statement = parse_one(sql, read="duckdb")
    except SqlglotError:
        return []
    cte_names = {c.alias_or_name.lower() for c in statement.find_all(exp.CTE)}
    aliases = {a.alias.lower() for a in statement.find_all(exp.Alias) if a.alias} | cte_names
    table_by_alias: dict[str, str] = {}
    referenced: list[str] = []
    for table in statement.find_all(exp.Table):
        actual = schema.table(table.name)
        if actual is None:
            continue
        referenced.append(actual)
        table_by_alias[(table.alias or table.name).lower()] = actual
        table_by_alias[table.name.lower()] = actual
    problems: list[str] = []
    seen: set[str] = set()
    for column in statement.find_all(exp.Column):
        name = column.name
        if not name or isinstance(column.this, exp.Star) or name.lower() in aliases:
            continue
        if column.table:
            target = table_by_alias.get(column.table.lower())
            if target is None:
                continue  # alias of a subquery / CTE
            if schema.column(target, name) is None:
                key = f"{column.table}.{name}"
                if key not in seen:
                    seen.add(key)
                    problems.append(f"Column `{name}` does not exist in table `{target}`.")
        elif not any(schema.column(t, name) for t in referenced):
            if name.lower() not in seen:
                seen.add(name.lower())
                problems.append(f"Column `{name}` does not exist in any referenced table.")
    return problems


def check_sql(sql: str, schema: SchemaIndex) -> tuple[SqlCheck, list[str]]:
    """Returns the public SqlCheck and the problems to feed back for repair."""
    if not sql:
        return SqlCheck(valid=False, error="No SQL was proposed."), ["No SQL was proposed."]
    if len(sql) > MAX_SQL_CHARS:
        message = f"The SQL is longer than {MAX_SQL_CHARS} characters."
        return SqlCheck(valid=False, error=message), [message]
    try:
        validate_select(sql, set(schema.tables))
    except SqlValidationError as exc:
        message = f"Unsupported SQL function: {exc.function_name}." if exc.function_name else str(exc)
        return SqlCheck(valid=False, error=message), [f"SQL rejected: {message}"]
    problems = column_problems(sql, schema)
    try:
        columns = list(parse_one(sql, read="duckdb").named_selects)
    except SqlglotError:
        # validate_select already checked this, but keep this boundary defensive:
        # SQLGlot has separate tokenization and AST parsing paths, and neither
        # malformed model output nor a parser implementation detail may escape
        # the planning endpoint.
        message = "The SQL query could not be parsed."
        return SqlCheck(valid=False, error=message), [f"SQL rejected: {message}"]
    if problems:
        return SqlCheck(valid=False, error=problems[0], output_columns=columns), problems
    return SqlCheck(valid=True, output_columns=columns), []


# --------------------------------------------------------------------------
# SQL <-> rule consistency (static; definite contradictions block, the rest warn)
# --------------------------------------------------------------------------

def _quoted(values) -> str:
    return ", ".join(f"'{v}'" for v in sorted(values))


def _parse(sql: str):
    try:
        return parse_one(sql, read="duckdb")
    except SqlglotError:
        return None


def output_column_problems(sql: str, rule_id: str, rule: GroupAggregateRule) -> tuple[list[str], list[str]]:
    """Every column the rule reads from the result must be an actual output column
    of the query. Returns (problems, warnings)."""
    statement = _parse(sql)
    if statement is None:
        return [], []
    selects = list(statement.selects)
    if any(isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star)) for e in selects):
        return [], [f"Rule {rule_id}: the query uses SELECT *, so its output columns could not be checked statically."]
    names = [n.lower() for n in statement.named_selects]
    shown = ", ".join(f"`{n}`" for n in statement.named_selects) or "(none)"
    problems: list[str] = []
    for column in rule.result_group_columns:
        if column.lower() not in names:
            problems.append(
                f"Rule {rule_id} needs a group column named `{column}` in the query output, but the query "
                f"outputs: {shown}. Select the group column as `{column}` (extra descriptive columns, such "
                f"as a name, may be selected in addition)."
            )
    if rule.result_measure.lower() not in names:
        problems.append(
            f"Rule {rule_id} needs the aggregate in a column named `{rule.result_measure}`, but the query "
            f"outputs: {shown}. Alias the aggregate `AS {rule.result_measure}`."
        )
    for column in [*rule.result_group_columns, rule.result_measure]:
        if names.count(column.lower()) > 1:
            problems.append(f"Rule {rule_id}: the query outputs more than one column named `{column}`.")
    return problems, []


def _aggregate_kinds(expression: exp.Expression) -> set[str]:
    kinds: set[str] = set()
    for node in expression.find_all(exp.AggFunc):
        if isinstance(node, exp.Sum):
            kinds.add("sum")
        elif isinstance(node, exp.Count):
            kinds.add("count_distinct" if isinstance(node.this, exp.Distinct) else "count")
        else:
            kinds.add("other")
    return kinds


_AGG_WORDS = {"sum": "SUM", "count": "COUNT", "count_distinct": "COUNT(DISTINCT ...)", "other": "another aggregate"}


def aggregation_problems(sql: str, rule_id: str, rule: GroupAggregateRule) -> tuple[list[str], list[str]]:
    """The aggregate in the rule's result column should be the rule's aggregation
    over the rule's measure. Only definite contradictions block; anything else
    that cannot be established statically is a warning."""
    statement = _parse(sql)
    if statement is None:
        return [], []
    names = [n.lower() for n in statement.named_selects]
    selects = list(statement.selects)
    if rule.result_measure.lower() not in names or len(names) != len(selects):
        return [], []   # reported by output_column_problems
    expression = selects[names.index(rule.result_measure.lower())]
    inner = expression.this if isinstance(expression, exp.Alias) else expression
    problems: list[str] = []
    warnings: list[str] = []
    if any(inner.find_all(exp.Window)):
        return [], [f"Rule {rule_id}: `{rule.result_measure}` uses a window function, so its aggregation could not be checked."]
    kinds = _aggregate_kinds(inner)
    if not kinds:
        warnings.append(
            f"Rule {rule_id}: could not confirm statically that `{rule.result_measure}` is a {rule.aggregation} "
            f"aggregate (it may come from a subquery)."
        )
    elif rule.aggregation not in kinds:
        found = ", ".join(_AGG_WORDS[k] for k in sorted(kinds))
        problems.append(
            f"Rule {rule_id} requires `{rule.result_measure}` to be a {_AGG_WORDS[rule.aggregation]} aggregate, "
            f"but the query computes it with {found}."
        )
    elif rule.measure:
        used = {c.name.lower() for c in inner.find_all(exp.Column)}
        if rule.measure.lower() not in used:
            warnings.append(
                f"Rule {rule_id}: `{rule.result_measure}` does not directly reference the measure column "
                f"`{rule.measure}`; it could not be confirmed statically."
            )
    return problems, warnings


def _sql_literals(statement: exp.Expression, schema: SchemaIndex) -> dict[tuple[str, str], dict[str, set[str]]]:
    """String literals keyed by resolved (table, column), preserving aliases."""
    aliases: dict[str, str] = {}
    for table in statement.find_all(exp.Table):
        actual = schema.table(table.name)
        if actual:
            aliases[(table.alias or table.name).lower()] = actual.lower()
            aliases[table.name.lower()] = actual.lower()
    found: dict[tuple[str, str], dict[str, set[str]]] = {}

    def add(column: exp.Expression, literal_nodes, polarity: str) -> None:
        if not isinstance(column, exp.Column) or not column.name:
            return
        values = {n.this for n in literal_nodes if isinstance(n, exp.Literal) and n.is_string}
        if values:
            table = aliases.get(column.table.lower(), "") if column.table else ""
            key = (table, column.name.lower())
            found.setdefault(key, {"pos": set(), "neg": set()})[polarity] |= values

    for node in statement.find_all((exp.EQ, exp.NEQ)):
        polarity = "pos" if isinstance(node, exp.EQ) else "neg"
        add(node.left, [node.right], polarity)
        add(node.right, [node.left], polarity)
    for node in statement.find_all(exp.In):
        if node.args.get("query") is None:
            add(node.this, node.expressions, "neg" if isinstance(node.parent, exp.Not) else "pos")
    return found


def _rule_filter_table(rule: GroupAggregateRule | MultiTableAggregateRule, f: RuleFilter, schema: SchemaIndex) -> str | None:
    if isinstance(rule, MultiTableAggregateRule):
        return schema.table(f.table or "")
    return schema.table(rule.source_table)


def _rule_column_reference(rule: GroupAggregateRule | MultiTableAggregateRule, column: str) -> str:
    if isinstance(rule, MultiTableAggregateRule):
        return column.split(".")[-1].lower()
    return column.lower()


def filter_consistency(
    sql: str, rule_id: str, rule: GroupAggregateRule | MultiTableAggregateRule, schema: SchemaIndex,
) -> tuple[list[str], list[str]]:
    statement = _parse(sql)
    if statement is None:
        return [], []
    referenced = {c.name.lower() for c in statement.find_all(exp.Column)}
    literals = _sql_literals(statement, schema)
    table = schema.table(rule.source_table) if isinstance(rule, GroupAggregateRule) else None
    problems: list[str] = []
    warnings: list[str] = []
    measure_name = _rule_column_reference(rule, rule.measure) if rule.measure else None
    if measure_name and measure_name not in referenced:
        problems.append(f"Rule {rule_id}: the query never references the measure column `{rule.measure}`.")
    for f in rule.filters:
        column_name = f.column.lower()
        if column_name not in referenced:
            problems.append(
                f"Rule {rule_id} filters on `{f.column}`, but the query never references that column, "
                f"so the filter is not applied."
            )
            continue
        filter_table = _rule_filter_table(rule, f, schema) or table
        found = schema.column(filter_table, f.column) if filter_table else None
        if found is None or is_numeric(found[1]) or f.op in ("is_null", "is_not_null", "<", "<=", ">", ">="):
            continue
        wanted = set(f.values) if f.op == "in" else ({f.value} if f.value is not None else set())
        polarity = "neg" if f.op == "!=" else "pos"
        literal_key = ((filter_table or "").lower(), column_name)
        seen = literals.get(literal_key, {}).get(polarity, set())
        if not seen:
            # An unqualified SQL column has no table key. This is safe only when
            # the rule identifies a single source table for the filter.
            seen = literals.get(("", column_name), {}).get(polarity, set())
        if not seen:
            warnings.append(
                f"Rule {rule_id}: could not confirm statically that the query applies "
                f"`{f.column}` {f.op} {_quoted(wanted)}."
            )
        elif not (wanted & seen):
            problems.append(
                f"Rule {rule_id} filters `{f.column}` to {_quoted(wanted)}, but the query compares "
                f"`{f.column}` to {_quoted(seen)}. Use the same values (case-sensitive) in the rule and the query."
            )
        elif wanted != seen:
            warnings.append(
                f"Rule {rule_id}: the rule's values for `{f.column}` ({_quoted(wanted)}) differ from the "
                f"query's ({_quoted(seen)}); check they mean the same."
            )
    return problems, warnings


# --------------------------------------------------------------------------
# Filter values versus the uploaded data (local only)
# --------------------------------------------------------------------------

def value_issues(
    rule_id: str, rule: GroupAggregateRule | MultiTableAggregateRule, schema: SchemaIndex,
    local_values: dict[str, dict[str, list[str]]] | None, share_samples: bool,
) -> list[tuple[str, str | None, bool]]:
    """Checks proposed text filter values against the exact values found in the
    uploaded data. Nothing is rewritten. Returns (user_text, llm_text, blocking):
    ``llm_text`` is None when the problem is for the user to settle."""
    if not local_values:
        return []
    issues: list[tuple[str, str | None, bool]] = []
    for f in rule.filters:
        table = _rule_filter_table(rule, f, schema)
        found = schema.column(table, f.column) if table else None
        if found is None or f.op not in ("=", "!=", "in"):
            continue
        known = local_values.get(table, {}).get(found[0])
        if known is None:
            continue    # high-cardinality or long values: not checked
        exact = set(known)
        where = f"`{table}.{found[0]}`"
        for value in (f.values if f.op == "in" else [f.value or ""]):
            if value in exact:
                continue
            near = [k for k in known if k.lower() == value.strip().lower()]
            if len(near) == 1:
                issues.append((
                    f"Rule {rule_id}: Value '{value}' was not found in {where}. Did you mean '{near[0]}'?",
                    (f"Rule {rule_id}: Value '{value}' was not found in {where}. Did you mean '{near[0]}'?"
                     if share_samples else
                     f"Rule {rule_id}: filter value '{value}' on {where} does not exactly match any stored value "
                     f"(matching is case-sensitive; a stored value that differs only in letter case exists). "
                     f"Use the exact spelling and casing the data most likely uses."),
                    f.op != "!=",
                ))
            elif len(near) > 1:
                issues.append((
                    f"Rule {rule_id}: Value '{value}' in {where} is ambiguous: it matches several stored values "
                    f"that differ only in letter case ({_quoted(near[:4])}). Say which one you mean.",
                    None, True,
                ))
            else:
                issues.append((
                    f"Rule {rule_id}: Value '{value}' was not found in {where}.",
                    f"Rule {rule_id}: filter value '{value}' on {where} does not exist in the data "
                    f"(exact, case-sensitive match). Use a value that exists, or state the assumption.",
                    f.op != "!=",
                ))
    return issues


def sql_value_issues(
    rule_id: str, sql: str, rule: GroupAggregateRule | MultiTableAggregateRule, schema: SchemaIndex,
    local_values: dict[str, dict[str, list[str]]] | None, share_samples: bool,
) -> list[tuple[str, str | None, bool]]:
    """Validate literals in the SQL itself against the exact local categories."""
    if not local_values:
        return []
    statement = _parse(sql)
    if statement is None:
        return []
    literals = _sql_literals(statement, schema)
    issues: list[tuple[str, str | None, bool]] = []
    for f in rule.filters:
        if f.op not in ("=", "!=", "in"):
            continue
        table = _rule_filter_table(rule, f, schema)
        found = schema.column(table, f.column) if table else None
        if not table or not found:
            continue
        polarity = "neg" if f.op == "!=" else "pos"
        values = literals.get((table.lower(), f.column.lower()), {}).get(polarity, set())
        if not values:
            values = literals.get(("", f.column.lower()), {}).get(polarity, set())
        known = local_values.get(table, {}).get(found[0])
        if known is None:
            continue
        rule_values = set(f.values if f.op == "in" else ([f.value] if f.value is not None else []))
        for value in values:
            # The structured rule check reports this same source mismatch when
            # SQL and rule use the identical bad spelling. Keep one actionable
            # problem while still checking SQL independently when its literal
            # differs from the approved rule value.
            if value in rule_values:
                continue
            if value in known:
                continue
            near = [candidate for candidate in known if candidate.lower() == value.strip().lower()]
            where = f"`{table}.{found[0]}`"
            if len(near) == 1:
                user = f"Rule {rule_id}: SQL filter value '{value}' was not found in {where}. Did you mean '{near[0]}'?"
                llm = (user if share_samples else
                       f"Rule {rule_id}: SQL filter value '{value}' on {where} differs only in letter case from a stored value. "
                       "Use the exact spelling and casing from the source data.")
            elif len(near) > 1:
                user = f"Rule {rule_id}: SQL filter value '{value}' in {where} is ambiguous because several stored values differ only in letter case."
                llm = None
            else:
                user = f"Rule {rule_id}: SQL filter value '{value}' was not found in {where}."
                llm = (f"Rule {rule_id}: SQL filter value '{value}' on {where} does not exist in the data. "
                       "Use a value that exists, or state an assumption.")
            issues.append((user, llm, f.op != "!="))
    return issues


def multi_table_sql_problems(sql: str, rule: MultiTableAggregateRule, schema: SchemaIndex) -> list[str]:
    """Reasons the verifier would refuse this SQL for an otherwise valid rule. These are the
    verifier's own checks, so planning and verification cannot disagree."""
    problems = multi_table_result_mapping_problems(sql, rule) + multi_table_join_problems(sql, rule, schema)
    statement = _parse(sql)
    if statement is not None and "*" not in statement.named_selects:
        if rule.result_measure.lower() not in {n.lower() for n in statement.named_selects}:
            problems.append(f"The query has no output column `{rule.result_measure}`: alias the aggregate with that name.")
    return problems


def _build_rule(index: int, raw: LlmRule) -> tuple[GroupAggregateRule | None, list[str]]:
    rule_id = f"r{index}"
    if raw.aggregation == "none":
        return None, ["aggregation must be sum, count or count_distinct."]
    try:
        rule = GroupAggregateRule(
            id=rule_id,
            source_table=raw.source_table,
            group_by=raw.group_by,
            aggregation=raw.aggregation,
            measure=raw.measure or None,
            filters=[
                RuleFilter(column=f.column, op=f.op, value=f.value if f.value != "" else None, values=f.values)
                for f in raw.filters
            ],
            result_group_columns=raw.result_group_columns,
            result_measure=raw.result_measure,
            rationale=clip(raw.rationale, 600),
        )
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in err["loc"]) for err in exc.errors()})
        return None, [f"Invalid rule parameters: {', '.join(fields[:6])}."]
    return rule, []


def _build_multi_rule(index: int, raw: LlmRule) -> tuple[MultiTableAggregateRule | None, list[str]]:
    try:
        rule = MultiTableAggregateRule(
            id=f"r{index}", source_tables=raw.source_tables,
            joins=[JoinSpec(**{**join.model_dump(), "cardinality": join.cardinality or None}) for join in raw.joins],
            expected_cardinality=raw.expected_cardinality or None,
            group_by=raw.group_by, aggregation=raw.aggregation, measure=raw.measure or None,
            filters=[RuleFilter(table=f.table or None, column=f.column, op=f.op, value=f.value if f.value != "" else None, values=f.values) for f in raw.filters],
            result_group_columns=raw.result_group_columns, result_measure=raw.result_measure,
            rationale=clip(raw.rationale, 600),
        )
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in err["loc"]) for err in exc.errors()})
        return None, [f"Invalid multi-table rule parameters: {', '.join(fields[:6])}."]
    return rule, []


def validate_plan(
    plan: LlmPlan,
    schema: SchemaIndex,
    local_values: dict[str, dict[str, list[str]]] | None = None,
    share_samples: bool = False,
    is_unique: Callable[[str, str], bool] | None = None,
) -> PlanValidation:
    sql = plan.sql.strip().rstrip(";").strip() if plan.sql else ""
    if not plan.answerable:
        return PlanValidation(sql="", sql_check=SqlCheck(valid=False, error=None), rules=[])

    sql_check, sql_problems = check_sql(sql, schema)
    problems = list(sql_problems)
    repair = list(sql_problems)
    warnings: list[str] = []
    proposed: list[ProposedRule] = []

    raw_rules = plan.rules
    if len(raw_rules) > MAX_RULES:
        warnings.append(f"Only the first {MAX_RULES} proposed rules are shown.")
        raw_rules = raw_rules[:MAX_RULES]

    for number, raw in enumerate(raw_rules, start=1):
        rule_id = f"r{number}"
        if raw.type == "unsupported":
            reason = clip(raw.unsupported_reason or raw.rationale or "This requirement is not supported.", 600)
            proposed.append(
                ProposedRule(
                    id=rule_id, type="unsupported", supported=False, valid=False,
                    rendered_text=reason, rationale=clip(raw.rationale, 600), unsupported_reason=reason,
                )
            )
            warnings.append(f"Not verifiable: {reason}")
            continue
        if raw.type == "multi_table_aggregate":
            rule, rule_issues = _build_multi_rule(number, raw)
            extra_problems: list[str] = []
            sql_fixes: list[str] = []   # the rule is sound; the SQL needs a change
            if rule is not None:
                rule_issues += multi_table_rule_problems(rule, schema)
                if not rule_issues and is_unique:
                    rule_issues += join_shape_problems(rule, is_unique)
                if not rule_issues:
                    for issue_user, issue_llm, _blocking in [
                        *value_issues(rule_id, rule, schema, local_values, share_samples),
                        *sql_value_issues(rule_id, sql, rule, schema, local_values, share_samples),
                    ]:
                        if _blocking:
                            extra_problems.append(issue_user)
                            if issue_llm:
                                repair.append(issue_llm)
                        else:
                            warnings.append(issue_user)
                    if sql_check.valid:
                        found_problems, found_warnings = filter_consistency(sql, rule_id, rule, schema)
                        extra_problems += found_problems
                        repair += found_problems
                        warnings += found_warnings
                        sql_fixes = multi_table_sql_problems(sql, rule, schema)
            if rule_issues:
                prefixed = [f"Rule {rule_id}: {issue}" for issue in rule_issues]
                problems += prefixed
                repair += prefixed
            problems += extra_problems
            prefixed_fixes = [f"Rule {rule_id}: {fix}" for fix in sql_fixes]
            problems += prefixed_fixes
            repair += prefixed_fixes
            proposed.append(
                ProposedRule(
                    id=rule_id, type="multi_table_aggregate", supported=True, valid=not [*rule_issues, *extra_problems],
                    rendered_text=render_multi_table_rule(rule) if rule else "This proposed rule could not be built.",
                    rationale=clip(raw.rationale, 600), problems=[*rule_issues, *extra_problems, *sql_fixes], params=rule,
                )
            )
            continue
        rule, rule_issues = _build_rule(number, raw)
        extra_problems: list[str] = []       # already prefixed with the rule id
        sql_fixes: list[str] = []            # the rule is sound; the SQL needs a change (prefixed)
        if rule is not None:
            rule_issues += rule_problems(rule, schema)
            if sql_check.valid:
                sql_fixes += [f"Rule {rule_id}: {p}" for p in result_mapping_problems(sql, rule)]
            if not rule_issues:
                for issue_user, issue_llm, _blocking in value_issues(rule_id, rule, schema, local_values, share_samples):
                    if _blocking:
                        extra_problems.append(issue_user)
                        if issue_llm:
                            repair.append(issue_llm)
                    else:
                        warnings.append(issue_user)
                for issue_user, issue_llm, _blocking in sql_value_issues(rule_id, sql, rule, schema, local_values, share_samples):
                    if _blocking:
                        extra_problems.append(issue_user)
                        if issue_llm:
                            repair.append(issue_llm)
                    else:
                        warnings.append(issue_user)
                if sql_check.valid:
                    found_problems, found_warnings = output_column_problems(sql, rule_id, rule)
                    sql_fixes += found_problems
                    warnings += found_warnings
                    for check in (aggregation_problems, filter_consistency):
                        args = (sql, rule_id, rule, schema) if check is filter_consistency else (sql, rule_id, rule)
                        found_problems, found_warnings = check(*args)
                        extra_problems += found_problems
                        repair += found_problems
                        warnings += found_warnings
        if rule_issues:
            prefixed = [f"Rule {rule_id}: {issue}" for issue in rule_issues]
            problems += prefixed
            repair += prefixed
        problems += extra_problems + sql_fixes
        repair += sql_fixes

        def unprefixed(found: list[str]) -> list[str]:
            return [p.removeprefix(f"Rule {rule_id}: ") for p in found]

        blocking = [*rule_issues, *unprefixed(extra_problems)]
        proposed.append(
            ProposedRule(
                id=rule_id, type="group_aggregate", supported=True, valid=not blocking,
                rendered_text=render_rule(rule) if rule else "This proposed rule could not be built.",
                rationale=clip(raw.rationale, 600), problems=[*blocking, *unprefixed(sql_fixes)], params=rule,
            )
        )

    if not proposed:
        warnings.append("No rule was proposed, so there is nothing to verify yet.")
    return PlanValidation(
        sql=sql, sql_check=sql_check, rules=proposed, problems=problems, warnings=warnings,
        repair_problems=repair,
    )
