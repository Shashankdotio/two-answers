"""A CTE name allows a table reference only where that CTE is in scope.

Previously any CTE anywhere in the query did, so declaring one in a nested
subquery let the outer query read a DuckDB catalog view of the same name.
"""

import pytest

from app.evaluation_engine import evaluate
from app.evaluation_models import EvaluationRequest
from app.sql_validator import SqlValidationError, validate_select

TABLES = {"orders", "customers"}
ORDERS = "order_id,customer_id,total\n1,10,5\n2,10,7\n3,20,4\n"
CUSTOMERS = "customer_id,name\n10,Ada\n20,Grace\n"

# The reported bypass: the CTE exists only inside the subquery ``x``.
BYPASS = (
    "SELECT * FROM duckdb_columns, "
    "(WITH duckdb_columns AS (SELECT 1) SELECT * FROM duckdb_columns) x"
)


@pytest.mark.parametrize("query", [
    BYPASS,
    BYPASS.replace("duckdb_columns", "sqlite_master"),
    BYPASS.replace("duckdb_columns", "DUCKDB_TABLES"),
    # A subquery in WHERE, a sibling branch of a UNION, a CTE nested in a CTE.
    "SELECT * FROM duckdb_columns WHERE EXISTS (WITH duckdb_columns AS (SELECT 1) SELECT * FROM duckdb_columns)",
    "(WITH secret AS (SELECT 1) SELECT * FROM secret) UNION ALL SELECT * FROM secret",
    "WITH a AS (WITH duckdb_views AS (SELECT 1) SELECT * FROM duckdb_views) SELECT * FROM a, duckdb_views",
    # Declared later in the same WITH clause, or only by itself.
    "WITH a AS (SELECT * FROM duckdb_columns), duckdb_columns AS (SELECT 1) SELECT * FROM a",
    "WITH sqlite_master AS (SELECT * FROM sqlite_master) SELECT * FROM sqlite_master",
])
def test_cte_names_do_not_leak_out_of_their_scope(query):
    with pytest.raises(SqlValidationError, match="unavailable table"):
        validate_select(query, TABLES)


def _recursive(name, keyword="WITH RECURSIVE"):
    return f"{keyword} {name} AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM {name} WHERE n < 3) SELECT n FROM {name}"


# ``orders`` is an uploaded table, so scope resolution alone would accept the self-reference.
@pytest.mark.parametrize("name", ["r", "orders", "ORDERS"])
@pytest.mark.parametrize("wrap", [
    "{}",
    "SELECT * FROM ({}) x",
    "SELECT * FROM customers WHERE customer_id IN ({})",
    "SELECT * FROM customers WHERE EXISTS ({})",
    "WITH a AS ({}) SELECT * FROM a",
    "WITH a AS (SELECT * FROM ({}) y) SELECT * FROM a",
    "({}) UNION ALL SELECT customer_id FROM customers",
    "SELECT customer_id FROM customers UNION ALL SELECT * FROM ({}) x",
])
def test_recursive_ctes_are_rejected_at_every_depth(wrap, name):
    for keyword in ("WITH RECURSIVE", "with recursive"):
        with pytest.raises(SqlValidationError, match="Recursive CTEs are not allowed"):
            validate_select(wrap.format(_recursive(name, keyword)), TABLES)


def test_a_nested_recursive_cte_named_after_an_upload_is_rejected_by_the_pipeline():
    response = _evaluate(f"SELECT n AS order_id, n AS total FROM ({_recursive('orders')}) x")

    assert response.status == "ERROR"
    assert response.error.code == "INVALID_SQL"


def _evaluate(query):
    return evaluate(EvaluationRequest(
        query=query,
        tables=[{"name": "orders", "csv": ORDERS}, {"name": "customers", "csv": CUSTOMERS}],
        business_rule={
            "type": "sum_once_per_entity", "description": "Each order counts once.",
            "source_table": "orders", "entity_key": "order_id", "source_measure": "total",
            "result_key": "order_id", "result_measure": "total",
        },
    ))


def test_the_reported_bypass_is_rejected_by_the_evaluation_pipeline():
    response = _evaluate(BYPASS)

    assert response.status == "ERROR"
    assert response.error.code == "INVALID_SQL"


@pytest.mark.parametrize("query", [
    "WITH o AS (SELECT * FROM orders) SELECT order_id, total FROM o",
    "WITH a AS (SELECT * FROM orders), b AS (SELECT * FROM a) SELECT order_id, total FROM b",
    "WITH a AS (WITH b AS (SELECT * FROM orders) SELECT * FROM b) SELECT order_id, total FROM a",
    "SELECT order_id, total FROM (WITH o AS (SELECT * FROM orders) SELECT * FROM o) x",
    # An outer CTE used from nested subqueries and from a later CTE's own WITH.
    "WITH o AS (SELECT * FROM orders) SELECT order_id, total FROM (SELECT * FROM o) x "
    "WHERE order_id IN (SELECT order_id FROM o)",
    "WITH a AS (SELECT * FROM orders), b AS (WITH c AS (SELECT * FROM a) SELECT * FROM c) "
    "SELECT order_id, total FROM b",
    # A CTE may take an uploaded table's name; names are case-insensitive.
    "WITH orders AS (SELECT * FROM orders) SELECT order_id, total FROM orders",
    'WITH "Recent" AS (SELECT * FROM orders) SELECT order_id, total FROM recent',
    "WITH o AS (SELECT * FROM orders) SELECT order_id, total FROM o WHERE order_id < 3 "
    "UNION ALL SELECT order_id, total FROM o WHERE order_id >= 3",
    "SELECT o.order_id, o.total FROM orders o JOIN customers c ON c.customer_id = o.customer_id",
])
def test_legitimate_queries_still_pass(query):
    response = _evaluate(query)

    assert response.error is None
    assert response.status == "PASS"
