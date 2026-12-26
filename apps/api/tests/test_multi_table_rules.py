"""Deterministic multi-table oracle tests using the built-in CSV fixtures."""

import duckdb

from app import evaluation_engine as engine
from app.dataset_loader import load_tables_bulk, parse_csv_table
from app.demo_example import TABLES
from app.evaluation_models import TableRequest
from app.group_rules import (
    JoinSpec,
    MultiTableAggregateRule,
    RuleFilter,
    SchemaIndex,
    evaluate_multi_table_rule,
    multi_table_rule_problems,
)


def setup(tmp_path, tables=TABLES):
    parsed = [parse_csv_table(t.name, t.csv, "tables") for t in tables]
    connection = duckdb.connect(":memory:")
    load_tables_bulk(connection, parsed, str(tmp_path))
    return connection, SchemaIndex.from_csv_tables(parsed), parsed


def rule(**overrides) -> MultiTableAggregateRule:
    base = dict(
        id="r1",
        source_tables=["customers", "orders", "order_items"],
        joins=[
            JoinSpec(left_table="customers", left_column="customer_id", right_table="orders", right_column="customer_id"),
            JoinSpec(left_table="orders", left_column="order_id", right_table="order_items", right_column="order_id"),
        ],
        expected_cardinality="one_to_many",
        group_by=["customers.customer_id"],
        aggregation="sum",
        measure="order_items.quantity",
        filters=[RuleFilter(table="orders", column="status", op="=", value="paid")],
        result_group_columns=["customer_id"],
        result_measure="total_items",
    )
    base.update(overrides)
    return MultiTableAggregateRule(**base)


def check(tmp_path, sql, **overrides):
    connection, schema, _ = setup(tmp_path)
    columns, rows = engine._run_user_query(connection, sql)
    return evaluate_multi_table_rule(connection, rule(**overrides), schema, sql, columns, rows)


CORRECT = (
    "SELECT c.customer_id, SUM(oi.quantity) AS total_items "
    "FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
    "JOIN order_items oi ON o.order_id = oi.order_id "
    "WHERE o.status = 'paid' GROUP BY c.customer_id"
)


def test_valid_three_table_join_filters_one_table_groups_another_and_measures_third(tmp_path) -> None:
    response = check(tmp_path, CORRECT)
    assert response.status == "PASS"
    assert response.assertions[0].expected == "13"


def test_completed_order_line_total_query_shape_passes(tmp_path) -> None:
    orders = TableRequest(name="orders", csv=TABLES[1].csv.replace("paid", "Completed").replace("refunded", "Cancelled").replace("pending", "Pending").replace("cancelled", "Cancelled"))
    items = TableRequest(name="order_items", csv=(
        "item_id,order_id,sku,quantity,line_total\n"
        "1,101,A,1,10.00\n2,101,B,2,20.00\n3,101,C,1,15.00\n"
        "4,102,A,1,10.00\n5,104,B,1,25.00\n6,104,C,3,30.00\n"
        "7,106,A,1,12.00\n8,107,B,1,8.00\n9,107,C,2,16.00\n"
    ))
    tables = [TABLES[0], orders, items]
    sql = ("SELECT o.customer_id, SUM(oi.line_total) AS total_revenue FROM orders o "
           "JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'Completed' "
           "GROUP BY o.customer_id ORDER BY total_revenue DESC")
    custom_rule = rule(
        source_tables=["orders", "order_items"],
        joins=[JoinSpec(left_table="orders", left_column="order_id", right_table="order_items", right_column="order_id")],
        group_by=["orders.customer_id"], measure="order_items.line_total", result_measure="total_revenue",
        filters=[RuleFilter(table="orders", column="status", op="=", value="Completed")],
    )
    connection, schema, _ = setup(tmp_path, tables)
    columns, rows = engine._run_user_query(connection, sql)
    response = evaluate_multi_table_rule(connection, custom_rule, schema, sql, columns, rows)
    assert response.status == "PASS"


def test_wrong_join_key_is_inconclusive_and_never_passes(tmp_path) -> None:
    sql = CORRECT.replace("o.order_id = oi.order_id", "o.customer_id = oi.order_id")
    response = check(tmp_path, sql)
    assert response.status == "INCONCLUSIVE"
    assert response.assertions[0].evidence[0].issue == "unapproved_join"


def test_duplicate_join_multiplication_is_not_accepted(tmp_path) -> None:
    sql = CORRECT.replace(
        "WHERE o.status",
        "JOIN order_items oi2 ON o.order_id = oi2.order_id WHERE o.status",
    )
    response = check(tmp_path, sql)
    assert response.status == "INCONCLUSIVE"
    assert response.assertions[0].evidence[0].issue == "unapproved_join"


def test_missing_foreign_key_is_inconclusive(tmp_path) -> None:
    tables = [
        TABLES[0], TABLES[1],
        type(TABLES[2])(name="order_items", csv="item_id,order_id,sku,quantity\n1,999,A,1\n"),
    ]
    connection, schema, _ = setup(tmp_path, tables)
    columns, rows = engine._run_user_query(connection, CORRECT)
    response = evaluate_multi_table_rule(connection, rule(), schema, CORRECT, columns, rows)
    assert response.status == "INCONCLUSIVE"
    assert response.assertions[0].evidence[0].issue == "relationship_not_verified"


def test_ambiguous_one_side_cardinality_is_inconclusive(tmp_path) -> None:
    tables = [
        type(TABLES[0])(name="customers", csv="customer_id,name,segment\n1,Ada,retail\n1,Ada2,retail\n"),
        TABLES[1], TABLES[2],
    ]
    connection, schema, _ = setup(tmp_path, tables)
    columns, rows = engine._run_user_query(connection, CORRECT)
    response = evaluate_multi_table_rule(connection, rule(), schema, CORRECT, columns, rows)
    assert response.status == "INCONCLUSIVE"
    assert response.assertions[0].evidence[0].issue == "relationship_not_verified"


def test_outer_and_many_to_many_relationships_are_not_supported(tmp_path) -> None:
    response = check(tmp_path, CORRECT.replace("JOIN orders", "LEFT JOIN orders"))
    assert response.status == "INCONCLUSIVE"
    assert response.assertions[0].evidence[0].issue == "unapproved_join"
    many = check(tmp_path, CORRECT, expected_cardinality="many_to_many")
    assert many.status == "INCONCLUSIVE"
    assert many.assertions[0].evidence[0].issue == "invalid_multi_table_rule"


def test_measure_on_one_side_of_one_to_many_is_rejected_to_prevent_fanout(tmp_path) -> None:
    response = check(tmp_path, CORRECT.replace("SUM(oi.quantity)", "SUM(o.total)"), measure="orders.total")
    assert response.status == "INCONCLUSIVE"
    assert response.assertions[0].evidence[0].issue == "relationship_not_verified"


def test_static_rule_rejects_unknown_keys_and_unqualified_columns(tmp_path) -> None:
    _, schema, _ = setup(tmp_path)
    invalid = rule(group_by=["customer_id"], joins=[JoinSpec(left_table="orders", left_column="missing", right_table="order_items", right_column="order_id"), rule().joins[1]])
    problems = multi_table_rule_problems(invalid, schema)
    assert any("qualified" in p for p in problems)
    assert any("join key" in p for p in problems)
