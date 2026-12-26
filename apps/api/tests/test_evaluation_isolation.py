"""Engine-level tests for Phase 2: the whole pipeline runs in an isolated worker."""

import asyncio
import json
import multiprocessing
import os
import pathlib
import tempfile
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import app.evaluation_engine as engine
import app.isolation as isolation
from app.evaluation_models import EvaluationRequest
from app.main import app as real_app
from app.protection import EvaluationGuardMiddleware
from app.sql_validator import SqlValidationError, validate_select

import isolation_targets as targets

client = TestClient(real_app)
URL = "/api/v1/evaluations"
GOLDEN = json.loads((pathlib.Path(__file__).parent / "golden_evaluations.json").read_text())

OK_QUERY = (
    "SELECT order_id, SUM(revenue) AS total_revenue FROM orders "
    "GROUP BY order_id ORDER BY order_id"
)


def make_request(query=OK_QUERY, csv="order_id,revenue\n101,100\n102,50\n", tables=None, **rule) -> dict:
    request = {
        "query": query,
        "business_rule": {
            "type": "sum_once_per_entity",
            "description": "Each order's revenue is counted exactly once.",
            "source_table": "orders",
            "entity_key": "order_id",
            "source_measure": "revenue",
            "result_key": "order_id",
            "result_measure": "total_revenue",
        },
        "tables": tables or [{"name": "orders", "csv": csv}],
    }
    request["business_rule"].update(rule)
    return request


def post(request: dict) -> dict:
    return client.post(URL, json=request).json()


def no_children_left() -> bool:
    return multiprocessing.active_children() == []


@pytest.fixture
def job_root(tmp_path, monkeypatch):
    """Redirect job directories so tests can prove they are removed."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


# ---------- contract: responses identical to the pre-Phase-2 engine ----------

@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_response_matches_pre_phase2_baseline(name) -> None:
    """Golden responses were captured from the old engine before it changed."""
    entry = GOLDEN[name]
    response = client.post(URL, json=entry["request"])
    assert response.status_code == entry["http_status"]
    assert response.json() == entry["response"]


def test_baseline_covers_all_four_statuses_and_precedence_cases() -> None:
    statuses = {entry["response"]["status"] for entry in GOLDEN.values()}
    assert statuses == {"PASS", "FAIL", "INCONCLUSIVE", "ERROR"}
    code = lambda key: GOLDEN[key]["response"]["error"]["code"]  # noqa: E731
    # Error precedence, pinned explicitly (these also match the baseline above).
    assert GOLDEN["inconclusive_wins_over_garbage"]["response"]["status"] == "INCONCLUSIVE"
    assert code("err_bad_identifier_vs_csv") == "INVALID_DATASET"
    assert code("err_csv_before_sql") == "INVALID_DATASET"
    assert code("err_dataset_before_sql") == "DUPLICATE_SOURCE_ENTITY"
    assert code("err_null_key_before_sql") == "NULL_ENTITY_KEY"
    assert code("err_sql_before_result_cols") == "INVALID_SQL"


# ---------- the parent no longer does the expensive work ----------

def test_parent_process_does_no_parsing_loading_or_sql(monkeypatch) -> None:
    def forbidden(*_args, **_kwargs):
        raise AssertionError("expensive work ran in the API process")

    monkeypatch.setattr(engine, "parse_csv_table", forbidden)
    monkeypatch.setattr(engine, "load_tables_bulk", forbidden)
    monkeypatch.setattr(engine, "validate_select", forbidden)
    monkeypatch.setattr(engine.duckdb, "connect", forbidden)
    monkeypatch.setattr(engine, "_evaluate_in_process", forbidden)
    assert post(make_request())["status"] == "PASS"


def test_inconclusive_short_circuit_does_not_spawn_a_worker(monkeypatch) -> None:
    def forbidden(*_args, **_kwargs):
        raise AssertionError("worker spawned")

    monkeypatch.setattr(engine, "run_isolated", forbidden)
    body = post(make_request(**{"type": "something_else"}))
    assert body["status"] == "INCONCLUSIVE"


# ---------- deadline ----------

SLOW_QUERY = (
    "SELECT a.order_id, SUM(d.revenue) AS total_revenue "
    "FROM orders a, orders b, orders c, orders d GROUP BY a.order_id"
)


def slow_csv(rows=2000) -> str:
    return "order_id,revenue\n" + "".join(f"{i},{i}\n" for i in range(rows))


def test_slow_sql_hits_the_overall_deadline_and_is_cleaned_up(monkeypatch, job_root) -> None:
    monkeypatch.setattr(engine, "QUERY_TIMEOUT_SECONDS", 3)
    started = time.monotonic()
    body = post(make_request(SLOW_QUERY, csv=slow_csv()))
    elapsed = time.monotonic() - started
    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "QUERY_TIMEOUT"
    assert elapsed < 3 + isolation.TERMINATE_GRACE_SECONDS + 5
    assert os.listdir(job_root) == []
    assert no_children_left()


def big_csv(rows: int, columns: int = 10) -> str:
    header = "c0," + ",".join(f"c{j}" for j in range(1, columns))
    lines = (
        ",".join([str(i)] + [str((i * 7 + j) % 90) for j in range(1, columns)])
        for i in range(rows)
    )
    return header + "\n" + "\n".join(lines) + "\n"


def big_request(rows=100_000, columns=10, query=None) -> dict:
    return make_request(
        query or "SELECT c0 AS order_id, SUM(c1) AS total_revenue FROM big GROUP BY c0",
        tables=[{"name": "big", "csv": big_csv(rows, columns)}],
        source_table="big", entity_key="c0", source_measure="c1",
    )


def test_slow_csv_parsing_and_loading_are_covered_by_the_deadline(monkeypatch, job_root) -> None:
    """Parsing/loading 100k x 10 takes seconds; it used to run in the API
    process with no deadline. Now a short deadline cuts it off."""
    monkeypatch.setattr(engine, "QUERY_TIMEOUT_SECONDS", 0.6)
    started = time.monotonic()
    body = post(big_request())
    assert body["error"]["code"] == "QUERY_TIMEOUT"
    assert time.monotonic() - started < 0.6 + isolation.TERMINATE_GRACE_SECONDS + 5
    assert os.listdir(job_root) == []
    assert no_children_left()


def test_query_timeout_setting_is_read_at_call_time_and_defaults_to_ten_seconds(monkeypatch) -> None:
    monkeypatch.delenv("TWOANSWERS_QUERY_TIMEOUT_SECONDS", raising=False)
    assert engine._env_seconds("TWOANSWERS_QUERY_TIMEOUT_SECONDS", 10) == 10
    monkeypatch.setenv("TWOANSWERS_QUERY_TIMEOUT_SECONDS", "4")
    assert engine._env_seconds("TWOANSWERS_QUERY_TIMEOUT_SECONDS", 10) == 4
    monkeypatch.setenv("TWOANSWERS_QUERY_TIMEOUT_SECONDS", "-1")
    assert engine._env_seconds("TWOANSWERS_QUERY_TIMEOUT_SECONDS", 10) == 10


# ---------- worker failure modes end to end ----------

@pytest.mark.parametrize(
    "target",
    [targets.exit_immediately, targets.kill_self, targets.raise_error,
     targets.return_garbage, targets.return_wrong_shape],
)
def test_worker_failures_become_sanitized_error_responses(monkeypatch, job_root, target) -> None:
    monkeypatch.setattr(engine, "_evaluation_worker", target)
    body = post(make_request())
    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "EXECUTION_ERROR"
    assert body["error"]["message"] == "The evaluation could not be executed safely."
    assert "secret" not in json.dumps(body)
    assert os.listdir(job_root) == []
    assert no_children_left()


def test_cpu_limit_kill_is_reported_as_a_timeout(monkeypatch, job_root) -> None:
    monkeypatch.setattr(engine, "_evaluation_worker", targets.spin_forever)
    monkeypatch.setenv("TWOANSWERS_WORKER_CPU_SECONDS", "1")
    monkeypatch.setattr(engine, "QUERY_TIMEOUT_SECONDS", 20)
    started = time.monotonic()
    body = post(make_request())
    assert body["error"]["code"] == "QUERY_TIMEOUT"
    assert time.monotonic() - started < 10
    assert no_children_left()


def test_oversized_worker_message_is_rejected(monkeypatch, job_root) -> None:
    monkeypatch.setattr(engine, "_evaluation_worker", targets.return_oversized)
    monkeypatch.setattr(engine, "_worker_options", lambda: {"size": 5000})
    monkeypatch.setattr(engine, "MAX_RESPONSE_BYTES", 1000)
    body = post(make_request())
    assert body["error"]["code"] == "EXECUTION_ERROR"
    assert no_children_left()


# ---------- temp directory / disk ----------

def test_job_directory_removed_for_every_outcome(job_root) -> None:
    post(make_request())  # PASS
    post(make_request("SELECT order_id, revenue + 1 AS total_revenue FROM orders"))  # FAIL
    post(make_request("DROP TABLE orders"))  # ERROR (invalid SQL)
    post(make_request(**{"type": "x"}))  # INCONCLUSIVE
    assert os.listdir(job_root) == []
    assert no_children_left()


SPILL_QUERY = (
    "SELECT order_id, total_revenue FROM ("
    "SELECT a.order_id AS order_id, a.revenue AS total_revenue, "
    "CONCAT(a.label, b.label, CAST(b.order_id AS VARCHAR)) AS q "
    "FROM orders a, orders b ORDER BY q)"
)


def spill_csv() -> str:
    return "order_id,revenue,label\n" + "".join(f"{i},{i},{'x' * 50}\n" for i in range(3000))


def test_duckdb_temp_usage_is_capped_and_stays_out_of_the_working_directory(monkeypatch, job_root) -> None:
    monkeypatch.setattr(engine, "DUCKDB_MAX_TEMP_SIZE", "1MB")
    cwd_before = set(os.listdir("."))
    body = post(make_request(SPILL_QUERY, csv=spill_csv()))
    # Without the cap this query would spill and then fail with RESULT_LIMIT_EXCEEDED.
    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "EXECUTION_ERROR"
    assert set(os.listdir(".")) == cwd_before  # no stray .tmp directory
    assert os.listdir(job_root) == []


def test_default_temp_cap_stops_a_runaway_spill(job_root) -> None:
    assert engine.DUCKDB_MAX_TEMP_SIZE == "256MB"
    assert engine.DUCKDB_MEMORY_LIMIT == "128MB"
    body = post(make_request(SPILL_QUERY, csv=spill_csv()))
    assert body["error"]["code"] == "EXECUTION_ERROR"
    assert os.listdir(job_root) == []


# ---------- large cells and bounded output ----------

def test_wide_row_over_duckdb_default_line_limit_loads_and_passes() -> None:
    """One row of ~2.6 MB (22 cells x 120,000 chars) exceeds DuckDB's default
    2 MiB CSV line limit, which the old executemany loader never had."""
    cell = "n" * 120_000
    notes = [f"note{i}" for i in range(22)]
    header = "order_id,revenue," + ",".join(notes)
    csv = f"{header}\n101,100," + ",".join([cell] * 22) + "\n102,50," + ",".join(["x"] * 22) + "\n"
    assert len(csv) > 2 * 1024 * 1024
    assert post(make_request(csv=csv))["status"] == "PASS"


def test_cell_over_python_csv_field_limit_is_still_rejected_as_before() -> None:
    csv = "order_id,revenue,note\n101,100," + "n" * 200_000 + "\n"
    body = post(make_request(csv=csv))
    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "INVALID_DATASET"


def test_long_entity_values_are_shortened_for_display_only() -> None:
    prefix = "K" * 1000
    keys = [prefix + "1", prefix + "2"]
    csv = f"order_id,revenue\n{keys[0]},100\n{keys[1]},50\n"
    # Wrong measure for the first key; the second key is omitted entirely.
    query = f"SELECT order_id, revenue + 1 AS total_revenue FROM orders WHERE order_id = '{keys[0]}'"
    body = post(make_request(query, csv=csv))
    assert body["status"] == "FAIL"
    issues = sorted(item["issue"] for item in body["assertions"][0]["evidence"])
    # Keys differ only after character 256, so shortened values would have collided.
    assert issues == ["measure_mismatch", "missing_entity", "total_mismatch"]
    for item in body["assertions"][0]["evidence"]:
        entity = item.get("entity")
        if entity:
            assert len(entity) < 300 and "[truncated, 1001 characters]" in entity
    for row in body["counterexamples"]["rows"]:
        assert len(row[0]) < 300


def test_maximum_size_keys_do_not_blow_up_the_response() -> None:
    keys = ["A" * 130_000, "B" * 130_000]  # just under the 131,072-char cell limit
    csv = f"order_id,revenue\n{keys[0]},100\n{keys[1]},50\n"
    query = "SELECT order_id, revenue * 2 AS total_revenue FROM orders"
    response = client.post(URL, json=make_request(query, csv=csv))
    assert response.status_code == 200
    assert response.json()["status"] == "FAIL"
    assert len(response.content) < engine.MAX_RESPONSE_BYTES


def test_oversized_response_becomes_a_bounded_error(monkeypatch) -> None:
    monkeypatch.setattr(engine, "MAX_RESPONSE_BYTES", 3000)
    rows = "".join(f"{i},{i}\n" for i in range(150))
    query = "SELECT order_id, revenue + 1 AS total_revenue FROM orders"
    response = client.post(URL, json=make_request(query, csv=f"order_id,revenue\n{rows}"))
    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "RESPONSE_TOO_LARGE"
    assert body["assertions"] == []
    assert len(response.content) < 3000


def test_serialize_bounded_unit() -> None:
    small = engine._error("X", "y")
    assert engine._serialize_bounded(small, 10_000) == small.model_dump_json().encode()
    replaced = json.loads(engine._serialize_bounded(small, 10))
    assert replaced["error"]["code"] == "RESPONSE_TOO_LARGE"


# ---------- maximum supported dataset sizes ----------

def test_maximum_single_table_100k_rows_by_10_columns_passes_within_default_deadline(monkeypatch, job_root) -> None:
    monkeypatch.setattr(engine, "QUERY_TIMEOUT_SECONDS", 10)  # the production default
    started = time.monotonic()
    body = post(big_request())
    assert body["status"] == "PASS", body
    assert body["assertions"][0]["status"] == "PASS"
    assert time.monotonic() - started < 10
    assert os.listdir(job_root) == []


def test_maximum_total_rows_columns_and_cells_across_20_tables(monkeypatch) -> None:
    monkeypatch.setattr(engine, "QUERY_TIMEOUT_SECONDS", 10)
    tables = [{"name": f"t{i}", "csv": big_csv(5000)} for i in range(20)]
    request = make_request(
        "SELECT c0 AS order_id, SUM(c1) AS total_revenue FROM t0 GROUP BY c0",
        tables=tables, source_table="t0", entity_key="c0", source_measure="c1",
    )
    assert post(request)["status"] == "PASS"


def test_one_row_over_the_per_table_limit_is_rejected() -> None:
    body = post(big_request(rows=100_001, columns=2))
    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "INVALID_DATASET"


def test_result_row_cap_is_exactly_100k() -> None:
    body = post(big_request(rows=100_001 - 1, columns=2))  # 99,999 groups
    assert body["status"] == "PASS"


# ---------- cancellation and concurrency slot ----------

def guard_layer(app):
    """The guard that protects /api/v1/evaluations (the app has one per route group)."""
    layer = app.middleware_stack
    while not (isinstance(layer, EvaluationGuardMiddleware) and URL in layer.paths):
        layer = layer.app
    return layer


def test_cancelled_request_releases_slot_and_worker_is_cleaned_up(monkeypatch, job_root) -> None:
    monkeypatch.setattr(engine, "QUERY_TIMEOUT_SECONDS", 3)
    layer_ref = {}

    async def scenario():
        transport = httpx.ASGITransport(app=real_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            await http.get("/health")  # builds the middleware stack
            layer = layer_ref["layer"] = guard_layer(real_app)
            task = asyncio.create_task(http.post(URL, json=make_request(SLOW_QUERY, csv=slow_csv())))
            for _ in range(100):
                if layer.concurrency.active == 1:
                    break
                await asyncio.sleep(0.05)
            assert layer.concurrency.active == 1
            await asyncio.sleep(0.5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert layer.concurrency.active == 0
            # The abandoned worker thread ends at the deadline and cleans up.
            for _ in range(200):
                if no_children_left() and os.listdir(job_root) == []:
                    return
                await asyncio.sleep(0.1)
            raise AssertionError("worker or job directory still present after the deadline")

    asyncio.run(scenario())
    assert layer_ref["layer"].concurrency.active == 0


# ---------- event loop responsiveness ----------

def test_health_stays_responsive_while_a_worker_runs(monkeypatch) -> None:
    monkeypatch.setattr(engine, "QUERY_TIMEOUT_SECONDS", 3)

    async def scenario():
        transport = httpx.ASGITransport(app=real_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            slow = asyncio.create_task(http.post(URL, json=make_request(SLOW_QUERY, csv=slow_csv())))
            await asyncio.sleep(0.5)
            worst = 0.0
            for _ in range(10):
                started = time.monotonic()
                assert (await http.get("/health")).status_code == 200
                worst = max(worst, time.monotonic() - started)
                await asyncio.sleep(0.1)
            assert not slow.done()  # evaluation really was running meanwhile
            assert (await slow).json()["error"]["code"] == "QUERY_TIMEOUT"
            return worst

    assert asyncio.run(scenario()) < 1.0


def test_health_latency_while_a_large_body_is_parsed_is_bounded() -> None:
    """Documents the known limitation: FastAPI parses the body on the event
    loop. This only checks the stall stays bounded for a near-maximum body."""
    # ~4.2 MB CSV (under the 5 MiB per-table cap); rejected by the row limit after parsing, which is fine here:
    # the point is the cost of decoding and validating the body.
    request = make_request(
        csv="order_id,revenue\n" + "".join(f"{i},{i}\n" for i in range(300_000))
    )

    async def scenario():
        transport = httpx.ASGITransport(app=real_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            big = asyncio.create_task(http.post(URL, json=request))
            worst = 0.0
            while not big.done():
                started = time.monotonic()
                assert (await http.get("/health")).status_code == 200
                worst = max(worst, time.monotonic() - started)
                await asyncio.sleep(0.01)
            assert (await big).status_code == 200
            return worst

    assert asyncio.run(scenario()) < 3.0


# ---------- hostile SQL regression corpus ----------

REJECTED = {
    "recursive": "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r) SELECT n FROM r",
    "read_csv": "SELECT * FROM read_csv('/etc/passwd')",
    "file literal": "SELECT * FROM '/etc/passwd'",
    "range": "SELECT * FROM range(100000000)",
    "unnest range": "SELECT * FROM unnest(range(100000000))",
    "generate_series": "SELECT * FROM generate_series(1,100000000)",
    "list comprehension": "SELECT [x for x in [1,2,3]] FROM orders",
    "lambda": "SELECT list_transform([1,2],x->x) FROM orders",
    "getenv": "SELECT getenv('HOME')",
    "current_setting": "SELECT current_setting('home_directory')",
    "pivot": "PIVOT orders ON a USING sum(b)",
    "copy": "COPY orders TO '/tmp/x.csv'",
    "attach": "ATTACH '/tmp/x.db'",
    "summarize": "SUMMARIZE orders",
    "nested read_text": "SELECT * FROM orders, (SELECT * FROM read_text('/etc/passwd'))",
    "duckdb_settings": "SELECT * FROM duckdb_settings",
    "information_schema": "SELECT * FROM information_schema.tables",
    "sqlite_master": "SELECT * FROM sqlite_master",
    "pragma fn": "SELECT * FROM pragma_database_list",
    "repeat": "SELECT repeat('a',1000000000)",
    "lpad": "SELECT lpad('a',1000000000,'b')",
    "top-level subquery": "(SELECT 1)",
    "query_table": "SELECT * FROM query_table('orders')",
    "glob": "SELECT * FROM glob('/*')",
    "columns": "SELECT COLUMNS('.*') FROM orders",
    "typeof": "SELECT typeof(1)",
    "lateral read_csv": "SELECT * FROM orders, LATERAL (SELECT * FROM read_csv('x'))",
    "struct": "SELECT {'a':1}",
    "window fn": "SELECT row_number() OVER () FROM orders",
    "multiple statements": "SELECT 1; SELECT 2",
    "insert": "INSERT INTO orders VALUES (1,1)",
    "delete": "DELETE FROM orders",
}


@pytest.mark.parametrize("name", sorted(REJECTED))
def test_hostile_sql_corpus_is_still_rejected(name) -> None:
    with pytest.raises(SqlValidationError):
        validate_select(REJECTED[name], {"orders", "items"})


def test_hostile_sql_is_rejected_through_the_worker_path() -> None:
    for sql in (REJECTED["read_csv"], REJECTED["copy"], REJECTED["attach"]):
        body = post(make_request(sql))
        assert body["error"]["code"] == "INVALID_SQL"


@pytest.mark.parametrize("sql", [
    "SELECT * FROM read_csv('/etc/hosts')",
    "SELECT * FROM read_text('/etc/hosts')",
    "SELECT * FROM glob('/*')",
    "SELECT * FROM '/etc/hosts'",
    "COPY orders TO '{out}'",
    "ATTACH '{out}.db' AS other",
    "INSTALL httpfs",
    "SELECT * FROM read_csv('https://example.invalid/x.csv')",
])
def test_connection_is_locked_down_even_if_the_validator_were_bypassed(sql, tmp_path, monkeypatch) -> None:
    """Loading now happens with external access ON, so verify it is switched
    off before any user SQL runs by skipping the validator entirely."""
    monkeypatch.setattr(engine, "validate_select", lambda *_a, **_k: None)
    out = tmp_path / "exfil"
    request = EvaluationRequest.model_validate(make_request(sql.format(out=out)))
    workdir = tmp_path / "job"
    workdir.mkdir()
    options = engine._worker_options()
    response = engine._evaluate_in_process(request, str(workdir), options)
    assert response.status == "ERROR"
    assert response.error.code == "EXECUTION_ERROR"
    assert not out.exists() and not (tmp_path / "exfil.db").exists()
