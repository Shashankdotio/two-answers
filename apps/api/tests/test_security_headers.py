"""Every API response carries the security headers, however it was produced."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security_headers import SECURITY_HEADERS, SecurityHeadersMiddleware

client = TestClient(app, raise_server_exceptions=False)
EXPECTED = dict(SECURITY_HEADERS)


def _assert_headers(response):
    for name, value in EXPECTED.items():
        assert response.headers.get_list(name) == [value], name


def test_the_expected_headers():
    assert EXPECTED["x-content-type-options"] == "nosniff"
    assert set(EXPECTED) == {
        "x-content-type-options", "x-frame-options", "referrer-policy",
        "content-security-policy", "cache-control",
    }


@pytest.mark.parametrize(("method", "path", "body", "status"), [
    ("GET", "/health", None, 200),
    ("GET", "/api/v1/analysis/status", None, 200),
    ("GET", "/api/v1/nothing", None, 404),
    ("GET", "/api/v1/evaluations", None, 405),
    ("POST", "/api/v1/evaluations", b"{}", 422),
    ("POST", "/api/v1/data/profile", b"not json", 422),
])
def test_success_and_error_responses(method, path, body, status):
    response = client.request(method, path, content=body, headers={"content-type": "application/json"})

    assert response.status_code == status
    _assert_headers(response)


def test_a_rejection_by_the_request_guard():
    # A declared length over the cap is refused before the application runs.
    response = client.post(
        "/api/v1/evaluations", content=b"{}", headers={"content-length": str(64 * 1024 * 1024)}
    )

    assert response.status_code == 413
    _assert_headers(response)


def test_an_unhandled_error(monkeypatch):
    def fail(_request):
        raise RuntimeError("secret detail")

    monkeypatch.setattr("app.main.evaluate", fail)
    response = client.post("/api/v1/evaluations", json={
        "query": "SELECT 1", "tables": [{"name": "t", "csv": "k\n1\n"}],
        "business_rule": {
            "type": "sum_once_per_entity", "description": "x", "source_table": "t",
            "entity_key": "k", "source_measure": "k", "result_key": "k", "result_measure": "m",
        },
    })

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    _assert_headers(response)


def test_a_header_set_by_the_application_is_kept():
    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": [(b"cache-control", b"max-age=60")]})
        await send({"type": "http.response.body", "body": b""})

    response = TestClient(SecurityHeadersMiddleware(inner)).get("/")

    assert response.headers.get_list("cache-control") == ["max-age=60"]
    assert response.headers["x-content-type-options"] == "nosniff"
