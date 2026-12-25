from fastapi.testclient import TestClient

import app.evaluation_engine as evaluation_engine
from app.main import app


client = TestClient(app)


def make_request(
    query: str,
    *,
    rule_type: str = "sum_once_per_entity",
    csv: str = "order_id,revenue\n101,100\n102,50\n",
) -> dict:
    return {
        "query": query,
        "business_rule": {
            "type": rule_type,
            "description": "Each order's revenue is counted exactly once.",
            "source_table": "orders",
            "entity_key": "order_id",
            "source_measure": "revenue",
            "result_key": "order_id",
            "result_measure": "total_revenue",
        },
        "tables": [
            {"name": "orders", "csv": csv},
        ],
    }


CORRECT_QUERY = """
SELECT order_id, SUM(revenue) AS total_revenue
FROM orders
GROUP BY order_id
ORDER BY order_id
"""

FAULTY_QUERY = """
SELECT o.order_id, SUM(o.revenue) AS total_revenue
FROM orders AS o
JOIN order_items AS oi ON oi.order_id = o.order_id
GROUP BY o.order_id
ORDER BY o.order_id
"""


def test_evaluation_correct_query_returns_pass() -> None:
    response = client.post("/api/v1/evaluations", json=make_request(CORRECT_QUERY))

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "PASS"
    assert body["assertions"][0]["status"] == "PASS"
    assert body["assertions"][0]["expected"] == "150"
    assert body["assertions"][0]["actual"] == "150"
    assert body["counterexamples"]["rows"] == []
    assert body["error"] is None


def test_evaluation_join_fanout_returns_fail() -> None:
    request = make_request(FAULTY_QUERY)
    request["tables"].append(
        {
            "name": "order_items",
            "csv": "item_id,order_id\n1,101\n2,101\n3,102\n",
        }
    )

    response = client.post("/api/v1/evaluations", json=request)

    body = response.json()
    assert body["status"] == "FAIL"
    assert body["assertions"][0]["status"] == "FAIL"
    assert any(
        evidence["issue"] == "measure_mismatch"
        for evidence in body["assertions"][0]["evidence"]
    )
    assert body["error"] is None


def test_evaluation_detects_missing_entity() -> None:
    query = "SELECT 101 AS order_id, 100 AS total_revenue"

    body = client.post("/api/v1/evaluations", json=make_request(query)).json()

    assert body["status"] == "FAIL"
    assert any(
        evidence["issue"] == "missing_entity"
        for evidence in body["assertions"][0]["evidence"]
    )


def test_evaluation_detects_unexpected_entity() -> None:
    query = """
    SELECT order_id, revenue AS total_revenue FROM orders
    UNION ALL
    SELECT 999, 25
    """

    body = client.post("/api/v1/evaluations", json=make_request(query)).json()

    assert body["status"] == "FAIL"
    assert any(
        evidence["issue"] == "unexpected_entity"
        for evidence in body["assertions"][0]["evidence"]
    )


def test_evaluation_detects_duplicate_result_rows() -> None:
    query = """
    SELECT order_id, revenue AS total_revenue FROM orders
    UNION ALL
    SELECT 101, 100
    """

    body = client.post("/api/v1/evaluations", json=make_request(query)).json()

    assert body["status"] == "FAIL"
    assert any(
        evidence["issue"] == "duplicate_result_row"
        for evidence in body["assertions"][0]["evidence"]
    )


def test_evaluation_detects_measure_mismatch() -> None:
    query = "SELECT order_id, revenue + 1 AS total_revenue FROM orders"

    body = client.post("/api/v1/evaluations", json=make_request(query)).json()

    assert body["status"] == "FAIL"
    assert any(
        evidence["issue"] == "measure_mismatch"
        for evidence in body["assertions"][0]["evidence"]
    )


def test_evaluation_loads_multiple_csv_tables_and_joins_them() -> None:
    query = """
    SELECT o.order_id, SUM(o.revenue) AS total_revenue
    FROM orders AS o
    JOIN order_items AS oi ON oi.order_id = o.order_id
    GROUP BY o.order_id
    ORDER BY o.order_id
    """
    request = make_request(query)
    request["tables"].append(
        {"name": "order_items", "csv": "item_id,order_id\n1,101\n2,102\n"}
    )

    body = client.post("/api/v1/evaluations", json=request).json()

    assert body["status"] == "PASS"


def test_evaluation_rejects_malformed_csv_safely() -> None:
    request = make_request(CORRECT_QUERY)
    request["tables"][0]["csv"] = "order_id,revenue\n101"

    response = client.post("/api/v1/evaluations", json=request)

    assert response.status_code == 200
    assert response.json()["status"] == "ERROR"
    assert response.json()["error"]["code"] == "INVALID_DATASET"
    assert "row 2" in response.json()["error"]["message"]


def test_evaluation_unsupported_rule_returns_inconclusive() -> None:
    response = client.post(
        "/api/v1/evaluations",
        json=make_request(CORRECT_QUERY, rule_type="unknown_rule"),
    )

    body = response.json()
    assert body["status"] == "INCONCLUSIVE"
    assert body["assertions"][0]["status"] == "INCONCLUSIVE"
    assert body["error"] is None


def test_evaluation_rejects_modifying_sql() -> None:
    body = client.post(
        "/api/v1/evaluations",
        json=make_request("DELETE FROM orders"),
    ).json()

    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "INVALID_SQL"


def test_evaluation_rejects_unsupported_functions_and_external_access() -> None:
    for query in (
        "SELECT 1 AS order_id, current_query() AS total_revenue",
        "SELECT 1 AS order_id, read_text('/etc/passwd') AS total_revenue",
        "SELECT * FROM read_csv_auto('/etc/passwd')",
    ):
        body = client.post(
            "/api/v1/evaluations", json=make_request(query)
        ).json()

        assert body["status"] == "ERROR"
        assert body["error"]["code"] == "INVALID_SQL"


def test_evaluation_rejects_recursive_ctes() -> None:
    query = """
    WITH RECURSIVE entities(n) AS (
        SELECT 101
        UNION ALL
        SELECT n + 1 FROM entities WHERE n < 102
    )
    SELECT n AS order_id, 100 AS total_revenue FROM entities
    """

    body = client.post(
        "/api/v1/evaluations", json=make_request(query)
    ).json()

    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "INVALID_SQL"


def test_evaluation_rejects_multiple_sql_statements() -> None:
    body = client.post(
        "/api/v1/evaluations",
        json=make_request("SELECT order_id, revenue AS total_revenue FROM orders; SELECT 1"),
    ).json()

    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "INVALID_SQL"


def test_evaluation_rejects_external_table_references() -> None:
    body = client.post(
        "/api/v1/evaluations",
        json=make_request("SELECT order_id, revenue AS total_revenue FROM other.orders"),
    ).json()

    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "INVALID_SQL"


def test_evaluation_returns_sanitized_execution_error() -> None:
    body = client.post(
        "/api/v1/evaluations",
        json=make_request("SELECT missing_column AS order_id, 1 AS total_revenue FROM orders"),
    ).json()

    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "EXECUTION_ERROR"
    assert "missing_column" not in body["error"]["message"]


def test_evaluation_timeout_terminates_isolated_query(monkeypatch) -> None:
    rows = "".join(f"{index},{index}\n" for index in range(2_000))
    request = make_request(
        """
        SELECT left_order.order_id, SUM(right_order.revenue) AS total_revenue
        FROM orders AS left_order
        CROSS JOIN orders AS right_order
        GROUP BY left_order.order_id
        """,
        csv=f"order_id,revenue\n{rows}",
    )
    monkeypatch.setattr(evaluation_engine, "QUERY_TIMEOUT_SECONDS", 0.05)

    body = client.post("/api/v1/evaluations", json=request).json()

    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "QUERY_TIMEOUT"


def test_evaluation_rejects_null_entity_keys() -> None:
    body = client.post(
        "/api/v1/evaluations",
        json=make_request(CORRECT_QUERY, csv="order_id,revenue\n,100\n"),
    ).json()

    assert body["error"]["code"] == "NULL_ENTITY_KEY"


def test_evaluation_rejects_null_source_measures() -> None:
    body = client.post(
        "/api/v1/evaluations",
        json=make_request(CORRECT_QUERY, csv="order_id,revenue\n101,\n"),
    ).json()

    assert body["error"]["code"] == "NULL_SOURCE_MEASURE"


def test_evaluation_accepts_empty_source_table_with_zero_total() -> None:
    body = client.post(
        "/api/v1/evaluations",
        json=make_request(CORRECT_QUERY, csv="order_id,revenue\n"),
    ).json()

    assert body["status"] == "PASS"
    assert body["assertions"][0]["expected"] == "0"
    assert body["assertions"][0]["actual"] == "0"


def test_evaluation_rejects_duplicate_source_entities() -> None:
    body = client.post(
        "/api/v1/evaluations",
        json=make_request(CORRECT_QUERY, csv="order_id,revenue\n101,100\n101,50\n"),
    ).json()

    assert body["error"]["code"] == "DUPLICATE_SOURCE_ENTITY"


def test_evaluation_rejects_unsupported_decimal_precision() -> None:
    body = client.post(
        "/api/v1/evaluations",
        json=make_request(
            CORRECT_QUERY,
            csv="order_id,revenue\n101,0.1234567890123456789\n",
        ),
    ).json()

    assert body["error"]["code"] == "INVALID_DATASET"


def test_evaluation_rejects_ambiguous_result_columns() -> None:
    query = """
    SELECT order_id, revenue AS total_revenue, 99 AS total_revenue
    FROM orders
    """

    body = client.post(
        "/api/v1/evaluations", json=make_request(query)
    ).json()

    assert body["error"]["code"] == "RESULT_COLUMNS_AMBIGUOUS"


def test_evaluation_enforces_aggregate_request_limits() -> None:
    rows = "".join(f"{index},{index}\n" for index in range(60_000))
    request = make_request(CORRECT_QUERY, csv=f"order_id,revenue\n{rows}")
    request["tables"].append(
        {"name": "other", "csv": f"id,value\n{rows.replace(',', ',') }"}
    )

    body = client.post("/api/v1/evaluations", json=request).json()

    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "REQUEST_LIMIT_EXCEEDED"


def test_evaluation_enforces_query_result_row_limit() -> None:
    rows = "".join(f"{index},{index}\n" for index in range(400))
    query = """
    SELECT left_order.order_id, right_order.revenue AS total_revenue
    FROM orders AS left_order
    CROSS JOIN orders AS right_order
    """

    body = client.post(
        "/api/v1/evaluations",
        json=make_request(query, csv=f"order_id,revenue\n{rows}"),
    ).json()

    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "RESULT_LIMIT_EXCEEDED"


def test_evaluation_caps_evidence_and_reports_truncation() -> None:
    rows = "".join(f"{index},{index}\n" for index in range(101))
    query = "SELECT order_id, revenue + 1 AS total_revenue FROM orders"

    body = client.post(
        "/api/v1/evaluations",
        json=make_request(query, csv=f"order_id,revenue\n{rows}"),
    ).json()

    assertion = body["assertions"][0]
    assert body["status"] == "FAIL"
    assert assertion["truncated"] is True
    assert assertion["total_affected"] == 102
    assert len(assertion["evidence"]) == 100
    assert body["counterexamples"]["truncated"] is True
    assert body["counterexamples"]["total_affected"] == 101


def test_invalid_request_uses_structured_error_response() -> None:
    response = client.post("/api/v1/evaluations", json={"query": "SELECT 1"})

    assert response.status_code == 422
    body = response.json()
    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "INVALID_REQUEST"
