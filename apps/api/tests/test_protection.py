import asyncio
import json
import threading

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.main as main_module
from app.evaluation_models import EvaluationResponse
from app.main import app as real_app
from app.protection import (
    EVALUATIONS_PATH,
    ConcurrencyLimiter,
    EvaluationGuardMiddleware,
    ProtectionConfig,
    SlidingWindowRateLimiter,
)


def valid_payload(csv: str = "order_id,revenue\n101,100\n") -> dict:
    return {
        "query": "SELECT order_id, SUM(revenue) AS total_revenue FROM orders GROUP BY order_id",
        "business_rule": {
            "type": "sum_once_per_entity",
            "description": "Each order's revenue is counted exactly once.",
            "source_table": "orders",
            "entity_key": "order_id",
            "source_measure": "revenue",
            "result_key": "order_id",
            "result_measure": "total_revenue",
        },
        "tables": [{"name": "orders", "csv": csv}],
    }


def make_app(**overrides) -> FastAPI:
    """Small app with the real middleware and a trivial echo endpoint."""
    config = ProtectionConfig(**overrides)
    test_app = FastAPI()
    test_app.add_middleware(EvaluationGuardMiddleware, config=config)

    @test_app.post(EVALUATIONS_PATH)
    async def echo(payload: dict) -> dict:
        return {"size": len(json.dumps(payload))}

    @test_app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    return test_app


def assert_error_contract(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status
    body = response.json()
    assert body["status"] == "ERROR"
    assert body["error"]["code"] == code
    assert body["assertions"] == []
    assert set(body["counterexamples"]) == {"columns", "rows", "truncated", "total_affected"}


# ---------- body size ----------

def test_oversized_content_length_rejected_with_413() -> None:
    client = TestClient(make_app(max_body_bytes=1024))
    response = client.post(EVALUATIONS_PATH, content=b"{" + b" " * 2048 + b"}",
                           headers={"content-type": "application/json"})
    assert_error_contract(response, 413, "REQUEST_TOO_LARGE")


def test_streamed_body_without_content_length_is_cut_off() -> None:
    sent = 0
    received_by_app = 0

    async def inner(scope, receive, send):  # would read forever if not limited
        nonlocal received_by_app
        received_by_app += 1

    middleware = EvaluationGuardMiddleware(inner, ProtectionConfig(max_body_bytes=1024))
    chunks = [b"x" * 400] * 100  # 40 KB, no content-length, chunked
    responses: list[dict] = []

    async def receive():
        nonlocal sent
        if sent < len(chunks):
            sent += 1
            return {"type": "http.request", "body": chunks[sent - 1], "more_body": True}
        return {"type": "http.disconnect"}

    async def send(message):
        responses.append(message)

    scope = {"type": "http", "method": "POST", "path": EVALUATIONS_PATH,
             "headers": [], "client": ("1.2.3.4", 1)}
    asyncio.run(middleware(scope, receive, send))
    assert responses[0]["status"] == 413
    assert received_by_app == 0  # the app never saw the request
    assert sent <= 4  # stopped reading right after the limit was crossed


def test_body_within_limit_reaches_app() -> None:
    client = TestClient(make_app(max_body_bytes=1024))
    response = client.post(EVALUATIONS_PATH, json={"a": 1})
    assert response.status_code == 200


def test_slow_body_times_out_with_408() -> None:
    async def inner(scope, receive, send):
        raise AssertionError("app must not be called")

    middleware = EvaluationGuardMiddleware(
        inner, ProtectionConfig(body_read_timeout_seconds=0.2)
    )
    responses: list[dict] = []

    async def receive():
        await asyncio.sleep(5)
        return {"type": "http.disconnect"}

    async def send(message):
        responses.append(message)

    scope = {"type": "http", "method": "POST", "path": EVALUATIONS_PATH,
             "headers": [], "client": ("1.2.3.4", 1)}
    asyncio.run(middleware(scope, receive, send))
    assert responses[0]["status"] == 408
    assert middleware.concurrency.active == 0  # slot released


def test_pydantic_rejects_csv_over_limit_and_too_many_tables() -> None:
    client = TestClient(real_app)
    too_big = valid_payload("a\n" + "1" * (5 * 1024 * 1024))
    response = client.post(EVALUATIONS_PATH, json=too_big)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"

    many = valid_payload()
    many["tables"] = [{"name": f"t{i}", "csv": "a\n1\n"} for i in range(21)]
    assert client.post(EVALUATIONS_PATH, json=many).status_code == 422


def test_real_app_still_evaluates_normally() -> None:
    response = TestClient(real_app).post(EVALUATIONS_PATH, json=valid_payload())
    assert response.status_code == 200
    assert response.json()["status"] == "PASS"


# ---------- rate limiting ----------

def test_rate_limiter_unit_sliding_window() -> None:
    now = [0.0]
    limiter = SlidingWindowRateLimiter(2, 10, clock=lambda: now[0])
    assert limiter.check("a") is None
    assert limiter.check("a") is None
    wait = limiter.check("a")
    assert wait is not None and 0 < wait <= 10
    assert limiter.check("b") is None  # other clients unaffected
    now[0] = 10.5
    assert limiter.check("a") is None  # window slid


def test_rate_limiter_memory_is_bounded() -> None:
    limiter = SlidingWindowRateLimiter(5, 60, clock=lambda: 0.0, max_clients=50)
    for i in range(500):
        limiter.check(f"ip{i}")
    assert len(limiter._hits) <= 50


def test_endpoint_returns_429_with_retry_after() -> None:
    # TestClient's default client host ("testclient") is not an IP address, so
    # give it a real one to be rate limited.
    client = TestClient(
        make_app(rate_limit_requests=3, rate_limit_window_seconds=60),
        client=("10.0.0.9", 5000),
    )
    for _ in range(3):
        assert client.post(EVALUATIONS_PATH, json={"a": 1}).status_code == 200
    response = client.post(EVALUATIONS_PATH, json={"a": 1})
    assert_error_contract(response, 429, "RATE_LIMITED")
    assert int(response.headers["retry-after"]) >= 1
    # Health is not rate limited.
    assert client.get("/health").status_code == 200


def test_rate_limit_is_per_client_ip() -> None:
    test_app = make_app(rate_limit_requests=1)
    first = TestClient(test_app, client=("10.0.0.1", 5000))
    second = TestClient(test_app, client=("10.0.0.2", 5000))
    assert first.post(EVALUATIONS_PATH, json={}).status_code == 200
    assert first.post(EVALUATIONS_PATH, json={}).status_code == 429
    assert second.post(EVALUATIONS_PATH, json={}).status_code == 200


# ---------- concurrency ----------

def test_concurrency_limiter_unit() -> None:
    limiter = ConcurrencyLimiter(2)
    assert limiter.try_acquire() and limiter.try_acquire()
    assert not limiter.try_acquire()
    limiter.release()
    assert limiter.try_acquire()


def test_real_app_concurrency_cap_and_health_stay_responsive(monkeypatch) -> None:
    """Block real evaluations in the threadpool, saturate capacity, then check
    that extra evaluations get 503 while /health still answers immediately."""
    release = threading.Event()
    started = threading.Semaphore(0)

    def blocking_evaluate(_request):
        started.release()
        release.wait(timeout=10)
        return EvaluationResponse(status="PASS", title="t", summary="s", detail="d")

    monkeypatch.setattr(main_module, "evaluate", blocking_evaluate)
    # Fresh middleware stack so earlier tests' rate-limit state cannot interfere.
    test_app = FastAPI()
    test_app.add_middleware(
        EvaluationGuardMiddleware,
        config=ProtectionConfig(max_concurrent=2, rate_limit_requests=1000),
    )
    test_app.add_api_route(
        EVALUATIONS_PATH, main_module.create_evaluation, methods=["POST"],
        response_model=EvaluationResponse,
    )
    test_app.add_api_route("/health", main_module.health, methods=["GET"])

    async def scenario() -> None:
        transport = httpx.ASGITransport(app=test_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            blocked = [
                asyncio.create_task(client.post(EVALUATIONS_PATH, json=valid_payload()))
                for _ in range(2)
            ]
            for _ in range(2):
                await asyncio.get_running_loop().run_in_executor(
                    None, lambda: started.acquire(timeout=5)
                )
            rejected = await client.post(EVALUATIONS_PATH, json=valid_payload())
            assert_error_contract(rejected, 503, "SERVER_BUSY")
            assert "retry-after" in rejected.headers

            health = await asyncio.wait_for(client.get("/health"), timeout=5)
            assert health.status_code == 200

            release.set()
            results = await asyncio.gather(*blocked)
            assert [r.status_code for r in results] == [200, 200]

            # Capacity is released afterwards.
            after = await client.post(EVALUATIONS_PATH, json=valid_payload())
            assert after.status_code == 200

    try:
        asyncio.run(scenario())
    finally:
        release.set()


def test_slot_released_when_app_raises() -> None:
    test_app = FastAPI()
    test_app.add_middleware(EvaluationGuardMiddleware, config=ProtectionConfig(max_concurrent=1))

    @test_app.post(EVALUATIONS_PATH)
    async def boom() -> dict:
        raise RuntimeError("boom")

    client = TestClient(test_app, raise_server_exceptions=False)
    assert client.post(EVALUATIONS_PATH, json={}).status_code == 500
    assert client.post(EVALUATIONS_PATH, json={}).status_code == 500  # not 503


def test_health_unaffected_by_default_app_state() -> None:
    assert TestClient(real_app).get("/health").json()["status"] == "ok"


def test_config_from_env_falls_back_on_invalid_values(monkeypatch) -> None:
    monkeypatch.setenv("TWOANSWERS_MAX_CONCURRENT_EVALUATIONS", "abc")
    monkeypatch.setenv("TWOANSWERS_RATE_LIMIT_REQUESTS", "0")
    monkeypatch.setenv("TWOANSWERS_MAX_BODY_BYTES", "2048")
    config = ProtectionConfig.from_env()
    assert config.max_concurrent == 3
    assert config.rate_limit_requests == 20
    assert config.max_body_bytes == 2048


def test_default_limits_match_documented_values() -> None:
    config = ProtectionConfig()
    assert config.max_concurrent == 3
    assert config.rate_limit_requests == 20
    assert config.rate_limit_window_seconds == 60
    assert config.max_body_bytes == 32 * 1024 * 1024
