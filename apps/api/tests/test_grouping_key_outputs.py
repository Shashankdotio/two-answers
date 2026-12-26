"""Multi-table plans must expose every approved grouping key, and planning must
reject exactly what verification would refuse."""

import json

import pytest

import app.plan_workflow as workflow
from app.ai_budget import DailyBudget
from app.ai_models import ApprovedRule, ExecuteRequest, PlanRequest
from app.analysis_engine import execute_plan
from app.evaluation_models import TableRequest
from app.llm import MockProvider
from app.profiling import profile_tables
from app.prompts import system_prompt

TABLES = [
    TableRequest(name="customers", csv="customer_id,customer_name\n1,Ada\n2,Grace\n3,Ada\n"),
    TableRequest(name="orders", csv="order_id,customer_id,status\n101,1,Completed\n102,2,Completed\n103,3,Completed\n104,2,Cancelled\n"),
    TableRequest(name="order_items", csv="item_id,order_id,line_total\n1,101,10.00\n2,101,5.00\n3,102,20.00\n4,103,7.00\n5,104,99.00\n"),
]
QUESTION = "What is the total value of completed orders for each customer? Show the customer name."

JOINS = (
    "FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
    "JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'Completed' "
    "GROUP BY c.customer_id, c.customer_name"
)
MISSING = f"SELECT c.customer_name, SUM(oi.line_total) AS total_revenue {JOINS}"
CORRECT = f"SELECT c.customer_id, c.customer_name, SUM(oi.line_total) AS total_revenue {JOINS}"

RULE = {
    "type": "multi_table_aggregate", "rationale": "Revenue per customer.", "unsupported_reason": "",
    "source_table": "", "group_by": ["customers.customer_id"], "aggregation": "sum",
    "measure": "order_items.line_total",
    "filters": [{"table": "orders", "column": "status", "op": "=", "value": "Completed", "values": []}],
    "result_group_columns": ["customer_id"], "result_measure": "total_revenue",
    "source_tables": ["customers", "orders", "order_items"],
    "joins": [
        {"left_table": "customers", "left_column": "customer_id", "right_table": "orders", "right_column": "customer_id", "join_type": "inner"},
        {"left_table": "orders", "left_column": "order_id", "right_table": "order_items", "right_column": "order_id", "join_type": "inner"},
    ],
    "expected_cardinality": "one_to_many",
}

PROFILE = profile_tables(PlanRequest(question=QUESTION, tables=TABLES)).profile


def answer(sql, **rule):
    return json.dumps({
        "answerable": True, "unanswerable_reason": "", "interpretation": "Revenue per customer.",
        "assumptions": [], "sql": sql, "rules": [{**RULE, **rule}],
    })


def plan(*responses):
    provider = MockProvider(list(responses))
    result = workflow.generate_plan(PlanRequest(question=QUESTION, tables=TABLES), PROFILE, provider, DailyBudget(50))
    return result, provider


def verify(plan_result, sql):
    rules = [ApprovedRule(**plan_result.rules[0].params.model_dump())]
    return execute_plan(ExecuteRequest(sql=sql, rules=rules, tables=TABLES))


def test_missing_key_is_caught_before_approval_with_the_exact_correction() -> None:
    result, provider = plan(*[answer(MISSING)] * 3)
    assert result.status == "NEEDS_ATTENTION" and len(provider.requests) == 3
    [problem] = result.rules[0].problems
    assert "`customers.customer_id`" in problem
    assert "Add `c.customer_id` to the SELECT list, and keep it in GROUP BY." in problem
    assert result.sql == MISSING                                  # never rewritten
    assert result.rules[0].params.group_by == ["customers.customer_id"]


def test_the_correction_reaches_the_repair_prompt_and_a_repaired_plan_is_ready() -> None:
    result, provider = plan(answer(MISSING), answer(CORRECT))
    assert result.status == "READY_FOR_REVIEW" and result.rules[0].problems == []
    assert "Add `c.customer_id` to the SELECT list" in provider.requests[1].messages[-1].content


def test_hand_fixing_the_sql_verifies_and_leaving_it_is_inconclusive() -> None:
    result, _ = plan(*[answer(MISSING)] * 3)
    assert result.rules[0].valid                                  # the rule itself is approvable
    unfixed = verify(result, MISSING)
    assert unfixed.status == "INCONCLUSIVE"
    evidence = unfixed.results[0].evaluation.assertions[0].evidence[0]
    assert evidence.issue == "unverifiable_result_mapping" and "Add `c.customer_id`" in evidence.message
    assert verify(result, CORRECT).status == "PASS"


@pytest.mark.parametrize("sql,rule", [
    (CORRECT, {}),
    # customer names repeat (two "Ada"), so only the key keeps the groups apart
    (f"SELECT c.customer_name AS who, c.customer_id, SUM(oi.line_total) AS total_revenue {JOINS}", {}),
    (f"SELECT c.customer_id AS id, c.customer_name, SUM(oi.line_total) AS total_revenue {JOINS}", {"result_group_columns": ["id"]}),
    (CORRECT.replace("customers c ", "customers ").replace("c.customer_", "customers.customer_"), {}),
    (CORRECT.replace(" c ", " AS cust ").replace("c.customer_", "cust.customer_"), {}),
])
def test_aliases_and_qualified_references_are_accepted_and_pass(sql, rule) -> None:
    result, _ = plan(answer(sql, **rule))
    assert result.status == "READY_FOR_REVIEW", result.rules[0].problems
    assert verify(result, sql).status == "PASS"


@pytest.mark.parametrize("sql,expected", [
    # same values through the join, but not the approved column
    (CORRECT.replace("SELECT c.customer_id,", "SELECT o.customer_id,").replace("GROUP BY ", "GROUP BY o.customer_id, "),
     "Change output column `customer_id` to `c.customer_id`"),
    (CORRECT.replace("SELECT c.customer_id,", "SELECT c.customer_id + 0 AS customer_id,"), "Change output column `customer_id`"),
    (CORRECT.replace("SELECT c.customer_id,", "SELECT c.customer_name AS customer_id,"), "Change output column `customer_id`"),
    (CORRECT.replace("SELECT c.customer_id,", "SELECT c.customer_id AS id,"), "Add `c.customer_id`"),
])
def test_unsupported_or_ambiguous_mappings_stay_inconclusive(sql, expected) -> None:
    result, _ = plan(*[answer(sql)] * 3)
    assert result.status == "NEEDS_ATTENTION"
    assert any(expected in p for p in result.rules[0].problems), result.rules[0].problems
    assert verify(result, sql).status == "INCONCLUSIVE"


def test_unqualified_key_is_refused_even_when_duckdb_can_run_it() -> None:
    sql = CORRECT.replace("c.customer_name, SUM", "customer_name, SUM")
    rule = {"group_by": ["customers.customer_name"], "result_group_columns": ["customer_name"]}
    result, _ = plan(*[answer(sql, **rule)] * 3)
    assert any("to `c.customer_name`" in p for p in result.rules[0].problems)
    assert verify(result, sql).status == "INCONCLUSIVE"


def test_ambiguous_bare_key_is_flagged_and_never_passes() -> None:
    sql = CORRECT.replace("SELECT c.customer_id,", "SELECT customer_id,")   # DuckDB cannot bind it
    result, _ = plan(*[answer(sql)] * 3)
    assert any("to `c.customer_id`" in p for p in result.rules[0].problems)
    assert verify(result, sql).status == "ERROR"


def test_unapproved_join_is_reported_before_approval() -> None:
    sql = CORRECT.replace("o.order_id = oi.order_id", "o.order_id = oi.item_id")
    result, _ = plan(*[answer(sql)] * 3)
    assert result.status == "NEEDS_ATTENTION"
    assert any("approved join keys" in p for p in result.rules[0].problems)
    assert verify(result, sql).status == "INCONCLUSIVE"


def test_missing_measure_column_is_reported_before_approval() -> None:
    result, _ = plan(*[answer(CORRECT.replace("AS total_revenue", "AS revenue"))] * 3)
    assert any("no output column `total_revenue`" in p for p in result.rules[0].problems)


def test_wrong_values_with_the_key_exposed_fail_rather_than_pass() -> None:
    result, _ = plan(answer(CORRECT))
    wrong = CORRECT.replace("SUM(oi.line_total)", "SUM(oi.line_total) * 2")
    assert verify(result, wrong).status == "FAIL"


def test_prompt_requires_every_grouping_key_in_the_output() -> None:
    assert "MUST include every group_by column" in system_prompt()


# ---------- both rule types behave the same when the grouping key is missing ----------

GROUP_RULE = {
    "type": "group_aggregate", "source_table": "orders", "group_by": ["customer_id"], "aggregation": "count",
    "measure": "", "filters": RULE["filters"], "result_group_columns": ["customer_id"], "result_measure": "orders",
    "source_tables": [], "joins": [], "expected_cardinality": "",
}
GROUP_SQL = "SELECT customer_id, COUNT(*) AS orders FROM orders WHERE status = 'Completed' GROUP BY customer_id"

BOTH = [
    pytest.param({}, CORRECT, MISSING, id="multi_table_aggregate"),
    pytest.param(GROUP_RULE, GROUP_SQL, GROUP_SQL.replace("SELECT customer_id,", "SELECT"), id="group_aggregate"),
]


@pytest.mark.parametrize("rule,good,bad", BOTH)
def test_missing_key_leaves_the_rule_approvable_and_the_sql_flagged(rule, good, bad) -> None:
    result, provider = plan(*[answer(bad, **rule)] * 3)
    assert result.status == "NEEDS_ATTENTION" and "proposed SQL needs a fix" in result.message
    assert result.rules[0].valid and result.rules[0].problems
    assert "customer_id" in result.rules[0].problems[0]
    assert result.sql == bad and len(provider.requests) == 3          # repair tried, nothing rewritten
    assert verify(result, bad).status not in ("PASS", "FAIL")         # no verdict on an unmappable query
    assert verify(result, good).status == "PASS"


@pytest.mark.parametrize("rule,good,bad", BOTH)
def test_a_missing_key_does_not_hide_a_wrong_filter_value(rule, good, bad) -> None:
    """Rule/SQL contradictions still block approval even when the key is missing too."""
    wrong = bad.replace("'Completed'", "'Cancelled'")
    result, _ = plan(*[answer(wrong, **rule)] * 3)
    assert result.rules[0].valid is False


@pytest.mark.parametrize("rule,good,bad", BOTH)
def test_a_missing_key_does_not_skip_local_value_checks(rule, good, bad) -> None:
    profiled = profile_tables(PlanRequest(question=QUESTION, tables=TABLES))
    filters = [{**RULE["filters"][0], "value": "completed"}]
    text = answer(bad.replace("'Completed'", "'completed'"), **{**rule, "filters": filters})
    result = workflow.generate_plan(
        PlanRequest(question=QUESTION, tables=TABLES), PROFILE, MockProvider([text] * 3), DailyBudget(50),
        local_values=profiled.local_values,
    )
    assert result.rules[0].valid is False
    assert any("Did you mean 'Completed'" in p for p in result.rules[0].problems)
