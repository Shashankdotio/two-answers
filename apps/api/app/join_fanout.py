from decimal import Decimal
from collections import defaultdict
from typing import Literal

import duckdb
from pydantic import BaseModel

BUSINESS_RULE = (
    "Each order's revenue must be counted exactly once, regardless of how many "
    "order_items rows match it."
)

SCHEMA_SQL = """
CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    revenue DECIMAL(10, 2) NOT NULL CHECK (revenue >= 0)
);

CREATE TABLE order_items (
    item_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(order_id),
    item_name VARCHAR NOT NULL
);
"""

FAULTY_QUERY_SQL = """
SELECT
    o.order_id,
    o.revenue AS order_revenue,
    COUNT(oi.item_id) AS matched_item_count,
    SUM(o.revenue) AS counted_revenue
FROM orders AS o
JOIN order_items AS oi ON oi.order_id = o.order_id
GROUP BY o.order_id, o.revenue
ORDER BY o.order_id
"""

CORRECT_QUERY_SQL = """
SELECT
    o.order_id,
    o.revenue AS order_revenue,
    COUNT(oi.item_id) AS matched_item_count,
    MAX(o.revenue) AS counted_revenue
FROM orders AS o
LEFT JOIN order_items AS oi ON oi.order_id = o.order_id
GROUP BY o.order_id, o.revenue
ORDER BY o.order_id
"""


class RevenueEvidence(BaseModel):
    issue: Literal[
        "missing_order",
        "duplicate_order",
        "unexpected_order",
        "revenue_mismatch",
        "total_mismatch",
    ]
    message: str
    order_id: int | None = None
    expected_revenue: Decimal | None = None
    actual_revenue: Decimal | None = None
    matched_item_count: int | None = None
    counted_revenue: Decimal | None = None
    excess_revenue: Decimal | None = None


class RevenueAssertion(BaseModel):
    rule: str
    passed: bool
    expected_revenue: Decimal
    actual_revenue: Decimal


class JoinFanoutResult(BaseModel):
    case_id: Literal["join_fanout_order_revenue"]
    status: Literal["PASS", "FAIL", "INCONCLUSIVE", "ERROR"]
    assertions: list[RevenueAssertion]
    evidence: list[RevenueEvidence]
    explanation: str


def _error_result() -> JoinFanoutResult:
    return JoinFanoutResult(
        case_id="join_fanout_order_revenue",
        status="ERROR",
        assertions=[],
        evidence=[],
        explanation="The join-fanout test could not be executed.",
    )


def _evaluate_revenue(
    expected_orders: dict[int, Decimal], query_rows: list[tuple],
) -> tuple[RevenueAssertion, list[RevenueEvidence], str]:
    rows_by_order: dict[int, list[tuple]] = defaultdict(list)
    for row in query_rows:
        rows_by_order[row[0]].append(row)

    evidence: list[RevenueEvidence] = []
    for order_id, expected_revenue in expected_orders.items():
        matching_rows = rows_by_order.pop(order_id, [])
        if not matching_rows:
            evidence.append(
                RevenueEvidence(
                    issue="missing_order",
                    message=f"Order {order_id} is missing from the query result.",
                    order_id=order_id,
                    expected_revenue=expected_revenue,
                    actual_revenue=Decimal("0.00"),
                )
            )
            continue

        actual_order_revenue = sum(
            (row[3] for row in matching_rows), start=Decimal("0.00")
        )
        if len(matching_rows) > 1:
            evidence.append(
                RevenueEvidence(
                    issue="duplicate_order",
                    message=(
                        f"Order {order_id} appears {len(matching_rows)} times "
                        "in the query result."
                    ),
                    order_id=order_id,
                    expected_revenue=expected_revenue,
                    actual_revenue=actual_order_revenue,
                    matched_item_count=sum(row[2] for row in matching_rows),
                    counted_revenue=actual_order_revenue,
                    excess_revenue=actual_order_revenue - expected_revenue,
                )
            )
        elif matching_rows[0][3] != expected_revenue:
            row = matching_rows[0]
            evidence.append(
                RevenueEvidence(
                    issue="revenue_mismatch",
                    message=f"Order {order_id} revenue was counted incorrectly.",
                    order_id=order_id,
                    expected_revenue=expected_revenue,
                    actual_revenue=row[3],
                    matched_item_count=row[2],
                    counted_revenue=row[3],
                    excess_revenue=row[3] - expected_revenue,
                )
            )

    for order_id, rows in rows_by_order.items():
        evidence.append(
            RevenueEvidence(
                issue="unexpected_order",
                message=f"Unexpected order {order_id} appears in the query result.",
                order_id=order_id,
                actual_revenue=sum(
                    (row[3] for row in rows), start=Decimal("0.00")
                ),
            )
        )

    expected_revenue = sum(expected_orders.values(), start=Decimal("0.00"))
    actual_revenue = sum(
        (row[3] for row in query_rows), start=Decimal("0.00")
    )
    if actual_revenue != expected_revenue:
        evidence.append(
            RevenueEvidence(
                issue="total_mismatch",
                message="The total revenue in the query result does not match the orders.",
                expected_revenue=expected_revenue,
                actual_revenue=actual_revenue,
                excess_revenue=actual_revenue - expected_revenue,
            )
        )

    passed = not evidence
    explanation = (
        "Each order appears exactly once and revenue matches the order-level oracle."
        if passed
        else "The query result violates the order-level revenue rule."
    )
    return (
        RevenueAssertion(
            rule=BUSINESS_RULE,
            passed=passed,
            expected_revenue=expected_revenue,
            actual_revenue=actual_revenue,
        ),
        evidence,
        explanation,
    )


def run_join_fanout_case(query_sql: str = FAULTY_QUERY_SQL) -> JoinFanoutResult:
    connection = None
    try:
        connection = duckdb.connect(":memory:")
        connection.execute(SCHEMA_SQL)
        connection.executemany(
            "INSERT INTO orders (order_id, revenue) VALUES (?, ?)",
            [(101, Decimal("100.00")), (102, Decimal("50.00"))],
        )
        connection.executemany(
            "INSERT INTO order_items (item_id, order_id, item_name) VALUES (?, ?, ?)",
            [
                (1, 101, "Widget"),
                (2, 101, "Gadget"),
                (3, 102, "Cable"),
            ],
        )

        expected_orders = {
            row[0]: row[1]
            for row in connection.execute(
                "SELECT order_id, revenue FROM orders ORDER BY order_id"
            ).fetchall()
        }
        query_rows = connection.execute(query_sql).fetchall()
        assertion, evidence, explanation = _evaluate_revenue(
            expected_orders, query_rows
        )

        return JoinFanoutResult(
            case_id="join_fanout_order_revenue",
            status="PASS" if assertion.passed else "FAIL",
            assertions=[assertion],
            evidence=evidence,
            explanation=explanation,
        )
    except Exception:
        return _error_result()
    finally:
        if connection is not None:
            connection.close()
