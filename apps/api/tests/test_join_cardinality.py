"""Cardinality is declared per join, read left -> right, and checked against the data."""

import json
import tempfile

import duckdb
import pytest

import app.plan_workflow as workflow
from app import evaluation_engine as engine
from app.ai_budget import DailyBudget
from app.ai_models import ApprovedRule, ExecuteRequest, PlanRequest
from app.analysis_engine import execute_plan
from app.dataset_loader import load_tables_bulk, parse_csv_table
from app.evaluation_models import TableRequest
from app.group_rules import JoinSpec, MultiTableAggregateRule, SchemaIndex, evaluate_multi_table_rule
from app.llm import MockProvider
from app.profiling import profile_tables

# Same shape as the three-file dataset that exposed the bug: customers repeat in orders,
# orders repeat in order_items, and order_items is listed after orders.
TABLES = [
    TableRequest(name="customers", csv="customer_id,customer_name\n1,Avery\n2,Jordan\n3,Morgan\n"),
    TableRequest(name="orders", csv="order_id,customer_id,status,order_total\n1001,1,Completed,60\n1002,1,Completed,40\n1003,2,Completed,50\n1004,2,Cancelled,9\n"),
    TableRequest(name="order_items", csv="order_item_id,order_id,line_total\n1,1001,24.0\n2,1001,36.0\n3,1002,40.0\n4,1003,50.0\n5,1004,9.0\n"),
]
SQL = (
    "SELECT c.customer_id, c.customer_name, SUM(oi.line_total) AS total_revenue FROM orders o "
    "JOIN order_items oi ON o.order_id = oi.order_id JOIN customers c ON o.customer_id = c.customer_id "
    "WHERE o.status = 'Completed' GROUP BY c.customer_id, c.customer_name ORDER BY total_revenue DESC"
)


def join(left, right, column, cardinality=None):
    return JoinSpec(left_table=left, left_column=column, right_table=right, right_column=column, cardinality=cardinality)


def rule(items="one_to_many", customers="many_to_one", default=None, **changes):
    data = dict(
        id="r1", source_tables=["orders", "order_items", "customers"],
        joins=[join("orders", "order_items", "order_id", items), join("orders", "customers", "customer_id", customers)],
        expected_cardinality=default, group_by=["customers.customer_id"], aggregation="sum",
        measure="order_items.line_total", filters=[{"table": "orders", "column": "status", "op": "=", "value": "Completed"}],
        result_group_columns=["customer_id"], result_measure="total_revenue",
    )
    data.update(changes)
    return MultiTableAggregateRule(**data)


def check(approved, sql=SQL, tables=TABLES):
    parsed = [parse_csv_table(t.name, t.csv, "tables") for t in tables]
    connection = duckdb.connect(":memory:")
    load_tables_bulk(connection, parsed, tempfile.mkdtemp())
    columns, rows = engine._run_user_query(connection, sql)
    return evaluate_multi_table_rule(connection, approved, SchemaIndex.from_csv_tables(parsed), sql, columns, rows)


def message(response):
    return response.assertions[0].evidence[0].message


def test_each_join_validates_in_its_own_direction_end_to_end() -> None:
    result = execute_plan(ExecuteRequest(sql=SQL, rules=[ApprovedRule(**rule().model_dump())], tables=TABLES))
    assert result.status == "PASS", result.results[0].evaluation.summary
    assert "(many_to_one)" in result.results[0].rendered_text and "(one_to_many)" in result.results[0].rendered_text


def test_the_same_relationship_validates_written_from_either_end() -> None:
    forward = rule()
    backward = rule(source_tables=["customers", "orders", "order_items"],
                    joins=[join("customers", "orders", "customer_id", "one_to_many"),
                           join("orders", "order_items", "order_id", "one_to_many")])
    assert check(forward).status == check(backward).status == "PASS"


@pytest.mark.parametrize("approved", [
    rule(customers="one_to_many"),                       # reversed second join
    rule(items="many_to_one"),                           # reversed first join
    rule(items=None, customers=None, default="one_to_many"),  # the failing plan, as approved
    rule(customers="one_to_one"),
])
def test_a_wrong_declaration_is_inconclusive_and_names_the_join(approved) -> None:
    response = check(approved)
    assert response.status == "INCONCLUSIVE"
    assert "does not satisfy" in message(response) and "->" in message(response)


@pytest.mark.parametrize("changes", [
    {"items": None, "customers": None},                               # nothing declared
    {"customers": "many_to_many"},
    {"default": "one_to_one"},                                        # contradicts both joins
])
def test_undeclared_or_contradictory_cardinality_is_inconclusive(changes) -> None:
    response = check(rule(**changes))
    assert response.status == "INCONCLUSIVE"
    assert response.assertions[0].evidence[0].issue == "invalid_multi_table_rule"


def test_orphan_keys_are_inconclusive() -> None:
    tables = [TableRequest(name="customers", csv="customer_id,customer_name\n1,Avery\n3,Morgan\n"), *TABLES[1:]]
    response = check(rule(), tables=tables)
    assert response.status == "INCONCLUSIVE" and "no match" in message(response)


def test_summing_the_one_side_is_refused_even_when_every_declaration_is_true() -> None:
    """orders.order_total repeats once per item; the oracle would double-count and agree with the bad query."""
    sql = SQL.replace("oi.line_total", "o.order_total")
    response = check(rule(measure="orders.order_total"), sql=sql)
    assert response.status == "INCONCLUSIVE" and "more than once" in message(response)
    backwards = rule(source_tables=["order_items", "orders"], measure="orders.order_total",
                     joins=[join("order_items", "orders", "order_id", "many_to_one")],
                     group_by=["orders.customer_id"])
    sql = ("SELECT o.customer_id, SUM(o.order_total) AS total_revenue FROM order_items i "
           "JOIN orders o ON i.order_id = o.order_id WHERE o.status = 'Completed' GROUP BY o.customer_id")
    assert check(backwards, sql=sql).status == "INCONCLUSIVE"


def test_wrong_amounts_still_fail() -> None:
    assert check(rule(), sql=SQL.replace("SUM(oi.line_total)", "SUM(oi.line_total) + 1")).status == "FAIL"


def llm_plan(*cardinalities):
    approved = rule()
    joins = [{**j.model_dump(), "cardinality": c} for j, c in zip(approved.joins, cardinalities)]
    return json.dumps({"answerable": True, "unanswerable_reason": "", "interpretation": "Revenue per customer.",
                       "assumptions": [], "sql": SQL, "rules": [{
                           "type": "multi_table_aggregate", "rationale": "r", "unsupported_reason": "", "source_table": "",
                           "group_by": approved.group_by, "aggregation": "sum", "measure": approved.measure,
                           "filters": [{"table": "orders", "column": "status", "op": "=", "value": "Completed", "values": []}],
                           "result_group_columns": ["customer_id"], "result_measure": "total_revenue",
                           "source_tables": approved.source_tables, "joins": joins, "expected_cardinality": ""}]})


def plan(*responses):
    request = PlanRequest(question="Total completed order value per customer?", tables=TABLES)
    provider = MockProvider(list(responses))
    return workflow.generate_plan(request, profile_tables(request).profile, provider, DailyBudget(50)), provider


def test_a_reversed_plan_is_caught_before_approval_and_repaired_by_the_model_not_rewritten() -> None:
    result, _ = plan(*[llm_plan("one_to_many", "one_to_many")] * 3)
    assert result.status == "NEEDS_ATTENTION" and result.rules[0].valid is False
    assert result.rules[0].params.joins[1].cardinality == "one_to_many"      # left as proposed
    assert "many-to-one in that direction" in result.rules[0].problems[0]

    repaired, provider = plan(llm_plan("one_to_many", "one_to_many"), llm_plan("one_to_many", "many_to_one"))
    assert repaired.status == "READY_FOR_REVIEW" and len(provider.requests) == 2
    assert "many-to-one in that direction" in provider.requests[1].messages[-1].content
