"""sum_once_per_entity matches result_key values against entity_key values.

Reported as every expected group being "missing" although the totals agreed: the
rule declared orders by order_id while the query returned one row per customer.
"""

from app.evaluation_engine import evaluate
from app.evaluation_models import EvaluationRequest

ORDERS = "order_id,customer_id,order_total\n1001,1,120\n1002,1,80\n1003,2,150\n"


def _evaluate(key: str):
    return evaluate(EvaluationRequest(
        query=f"SELECT {key}, SUM(order_total) AS total_revenue FROM orders GROUP BY {key}",
        tables=[{"name": "orders", "csv": ORDERS}],
        business_rule={
            "type": "sum_once_per_entity", "description": "Each order counts once.",
            "source_table": "orders", "entity_key": "order_id", "source_measure": "order_total",
            "result_key": key, "result_measure": "total_revenue",
        },
    ))


def test_result_grouped_by_a_different_column_does_not_match_the_entity():
    response = _evaluate("customer_id")

    assert response.status == "FAIL"
    assertion = response.assertions[0]
    assert (assertion.expected, assertion.actual) == ("350", "350")
    assert [(item.issue, item.entity) for item in assertion.evidence] == [
        ("missing_entity", 1001), ("missing_entity", 1002), ("missing_entity", 1003),
        ("unexpected_entity", 1), ("unexpected_entity", 2),
    ]


def test_result_grouped_by_the_entity_key_passes():
    response = _evaluate("order_id")

    assert response.status == "PASS"
    assert response.assertions[0].evidence == []
