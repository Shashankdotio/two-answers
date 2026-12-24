from decimal import Decimal

from fastapi.testclient import TestClient

from app.join_fanout import (
    BUSINESS_RULE,
    CORRECT_QUERY_SQL,
    run_join_fanout_case,
)
from app.main import app

client = TestClient(app)


def test_join_fanout_case_fails_with_per_order_evidence() -> None:
    result = run_join_fanout_case()

    assert result.status == "FAIL"
    assert result.explanation == "The query result violates the order-level revenue rule."
    assert len(result.assertions) == 1
    assertion = result.assertions[0]
    assert assertion.passed is False
    assert assertion.rule == BUSINESS_RULE
    assert assertion.expected_revenue == Decimal("150.00")
    assert assertion.actual_revenue == Decimal("250.00")
    assert [(item.issue, item.order_id, item.excess_revenue) for item in result.evidence] == [
        ("revenue_mismatch", 101, Decimal("100.00")),
        ("total_mismatch", None, Decimal("100.00")),
    ]


def test_join_fanout_case_passes_with_correct_query() -> None:
    result = run_join_fanout_case(CORRECT_QUERY_SQL)

    assert result.status == "PASS"
    assert result.explanation == (
        "Each order appears exactly once and revenue matches the order-level oracle."
    )
    assert len(result.assertions) == 1
    assertion = result.assertions[0]
    assert assertion.passed is True
    assert assertion.expected_revenue == Decimal("150.00")
    assert assertion.actual_revenue == Decimal("150.00")
    assert result.evidence == []


def test_join_fanout_case_reports_missing_order() -> None:
    query = """
    SELECT
        o.order_id,
        o.revenue AS order_revenue,
        COUNT(oi.item_id) AS matched_item_count,
        MAX(o.revenue) AS counted_revenue
    FROM orders AS o
    LEFT JOIN order_items AS oi ON oi.order_id = o.order_id
    WHERE o.order_id = 101
    GROUP BY o.order_id, o.revenue
    """

    result = run_join_fanout_case(query)

    assert result.status == "FAIL"
    assert {item.issue for item in result.evidence} == {
        "missing_order",
        "total_mismatch",
    }
    missing = next(item for item in result.evidence if item.issue == "missing_order")
    assert missing.order_id == 102


def test_join_fanout_case_reports_duplicate_order() -> None:
    query = """
    SELECT
        o.order_id,
        o.revenue AS order_revenue,
        COUNT(oi.item_id) AS matched_item_count,
        MAX(o.revenue) AS counted_revenue
    FROM orders AS o
    LEFT JOIN order_items AS oi ON oi.order_id = o.order_id
    GROUP BY o.order_id, o.revenue
    UNION ALL
    SELECT 101, 100.00, 2, 100.00
    ORDER BY order_id
    """

    result = run_join_fanout_case(query)

    assert result.status == "FAIL"
    assert {item.issue for item in result.evidence} == {
        "duplicate_order",
        "total_mismatch",
    }
    duplicate = next(item for item in result.evidence if item.issue == "duplicate_order")
    assert duplicate.order_id == 101
    assert duplicate.actual_revenue == Decimal("200.00")


def test_join_fanout_case_returns_error_without_internal_details(monkeypatch) -> None:
    def fail_connect(*args, **kwargs):
        raise RuntimeError("secret database detail")

    monkeypatch.setattr("app.join_fanout.duckdb.connect", fail_connect)

    result = run_join_fanout_case()

    assert result.status == "ERROR"
    assert result.assertions == []
    assert result.evidence == []
    assert result.explanation == "The join-fanout test could not be executed."
    assert "secret database detail" not in result.model_dump_json()


def test_join_fanout_endpoint_returns_structured_fail_result() -> None:
    response = client.get("/examples/join-fanout/run")

    assert response.status_code == 200
    assert response.json() == {
        "case_id": "join_fanout_order_revenue",
        "status": "FAIL",
        "assertions": [
            {
                "rule": BUSINESS_RULE,
                "passed": False,
                "expected_revenue": "150.00",
                "actual_revenue": "250.00",
            }
        ],
        "evidence": [
            {
                "issue": "revenue_mismatch",
                "message": "Order 101 revenue was counted incorrectly.",
                "order_id": 101,
                "expected_revenue": "100.00",
                "actual_revenue": "200.00",
                "matched_item_count": 2,
                "counted_revenue": "200.00",
                "excess_revenue": "100.00",
            },
            {
                "issue": "total_mismatch",
                "message": "The total revenue in the query result does not match the orders.",
                "order_id": None,
                "expected_revenue": "150.00",
                "actual_revenue": "250.00",
                "matched_item_count": None,
                "counted_revenue": None,
                "excess_revenue": "100.00",
            },
        ],
        "explanation": "The query result violates the order-level revenue rule.",
    }
def test_join_fanout_case_reports_unexpected_order() -> None:
    query = """
    SELECT
        order_id,
        revenue AS order_revenue,
        0 AS matched_item_count,
        revenue AS counted_revenue
    FROM orders

    UNION ALL

    SELECT 999, 25.00, 0, 25.00
    ORDER BY order_id
    """

    result = run_join_fanout_case(query)

    assert result.status == "FAIL"
    unexpected = next(
        item for item in result.evidence
        if item.issue == "unexpected_order"
    )
    assert unexpected.order_id == 999