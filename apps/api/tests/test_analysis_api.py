"""HTTP-level tests of the AI endpoints: profiling, planning, approval-gated execution, guards."""

import asyncio
import json
import tempfile
import threading
import time

import duckdb
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.analysis_routes as routes
from app import isolation
from app.ai_budget import DailyBudget
from app.analysis_engine import aggregate_status
from app.dataset_loader import load_tables_bulk, parse_csv_table
from app.demo_example import CANNED_PLAN, CORRECT_SQL, MISTAKEN_SQL, QUESTION, TABLES, build_example
from app.llm import LlmError, MockProvider
from app.main import app as real_app
from app.profiling import ProfileResult, build_profile, profile_tables
from app.ai_models import PlanRequest
from app.evaluation_models import TableRequest
from app.protection import (
    EVALUATIONS_PATH, EXECUTE_PATH, PLAN_PATH, PROFILE_PATH, EvaluationGuardMiddleware, ProtectionConfig,
)

client = TestClient(real_app)
EXAMPLE = build_example()
RULE = EXAMPLE.plan.rules[0].params.model_dump()
TABLE_DICTS = [t.model_dump() for t in TABLES]


@pytest.fixture
def ai(monkeypatch):
    """Install a scripted provider and a fresh budget; yields the provider."""
    def install(script, budget=None, error=None):
        provider = None if error else MockProvider(script)
        runtime = routes.AiRuntime(provider, error, 1200)
        real_app.dependency_overrides[routes.get_runtime] = lambda: runtime
        real_app.dependency_overrides[routes.get_budget] = lambda: budget or DailyBudget(100)
        return provider

    yield install
    real_app.dependency_overrides.clear()


def plan_body(**changes) -> dict:
    return {"question": QUESTION, "tables": TABLE_DICTS, **changes}


def plan_json() -> str:
    return CANNED_PLAN.model_dump_json()


def multi_plan_json(sql: str, status_value: str = "Completed") -> str:
    rule = {
        **CANNED_PLAN.rules[0].model_dump(),
        "type": "multi_table_aggregate",
        "source_table": "",
        "source_tables": ["orders", "order_items"],
        "joins": [{"left_table": "orders", "left_column": "order_id", "right_table": "order_items", "right_column": "order_id", "join_type": "inner"}],
        "expected_cardinality": "one_to_many",
        "group_by": ["orders.customer_id"],
        "measure": "order_items.quantity",
        "filters": [{"table": "orders", "column": "status", "op": "=", "value": status_value, "values": []}],
        "result_group_columns": ["customer_id"],
        "result_measure": "total_items",
    }
    return json.dumps({**CANNED_PLAN.model_dump(), "sql": sql, "rules": [rule]})


def completed_tables() -> list[TableRequest]:
    return [TABLES[0], TableRequest(name="orders", csv=TABLES[1].csv.replace("paid", "Completed")), TABLES[2]]


def execute(sql=CORRECT_SQL, rules=None, tables=None) -> dict:
    body = {"sql": sql, "rules": [RULE] if rules is None else rules, "tables": tables or TABLE_DICTS}
    response = client.post(EXECUTE_PATH, json=body)
    assert response.status_code == 200
    return response.json()


# ---------- profiling ----------

def profile_of(csvs: dict, share=True):
    tables = [parse_csv_table(n, c, "t") for n, c in csvs.items()]
    connection = duckdb.connect(":memory:")
    load_tables_bulk(connection, tables, tempfile.mkdtemp())
    return build_profile(connection, tables, share)


def test_profile_statistics() -> None:
    csv = "id,amount,status,note\n1,10.5,new,\n2,20.5,paid,x\n3,,paid,y\n"
    profile = profile_of({"t": csv})
    table = profile.tables[0]
    assert table.name == "t" and table.row_count == 3
    cols = {c.name: c for c in table.columns}
    assert (cols["id"].type, cols["id"].is_unique, cols["id"].min, cols["id"].max) == ("BIGINT", True, "1", "3")
    assert (cols["amount"].type, cols["amount"].null_count, cols["amount"].min, cols["amount"].max) == ("DECIMAL", 1, "10.5", "20.5")
    assert cols["amount"].is_unique is False                      # a NULL means not unique
    assert (cols["status"].distinct_count, cols["status"].values) == (2, ["new", "paid"])
    assert cols["note"].null_count == 1 and cols["note"].values == ["x", "y"]


def test_samples_only_for_low_cardinality_text_and_only_when_enabled() -> None:
    rows = "".join(f"{i},user{i}@example.com,{'a' if i % 2 else 'b'}\n" for i in range(40))
    csv = "id,email,flag\n" + rows
    shared = {c.name: c for c in profile_of({"t": csv}).tables[0].columns}
    assert shared["email"].values == [] and shared["id"].values == []         # high cardinality / numeric
    assert shared["flag"].values == ["a", "b"]
    private = {c.name: c for c in profile_of({"t": csv}, share=False).tables[0].columns}
    assert all(c.values == [] for c in private.values())


def test_samples_are_capped_cleaned_and_truncated() -> None:
    values = [f"v{i:02d}" for i in range(15)]
    csv = "k,v\n" + "".join(f"{i},{v}\n" for i, v in enumerate(values)) + '16,"line1\nline2 ' + "z" * 80 + '"\n'
    column = {c.name: c for c in profile_of({"t": csv}).tables[0].columns}["v"]
    assert column.distinct_count == 16 and len(column.values) == 8          # 16 distinct <= 20, capped at 8
    csv2 = 'k,v\n1,"line1\nline2 ' + "z" * 80 + '"\n'
    sample = profile_of({"t": csv2}).tables[0].columns[1].values[0]
    assert "\n" not in sample and len(sample) <= 30


def test_empty_table_profile() -> None:
    table = profile_of({"t": "a,b\n"}).tables[0]
    assert table.row_count == 0 and all(c.distinct_count == 0 and not c.is_unique for c in table.columns)


def test_profile_tables_runs_in_a_worker_and_reports_dataset_errors() -> None:
    result = profile_tables(PlanRequest(question="how many?", tables=[{"name": "t", "csv": "a,b\n1"}]))
    assert result.profile is None and result.error.code == "INVALID_DATASET"
    good = profile_tables(PlanRequest(question="how many?", tables=TABLES))
    assert {t.name for t in good.profile.tables} == {"customers", "orders", "order_items"}


def test_profiling_failures_are_sanitised(monkeypatch) -> None:
    import app.profiling as profiling

    def timeout(*a, **k):
        raise isolation.WorkerTimeout("slow")

    monkeypatch.setattr(profiling, "run_isolated", timeout)
    assert profiling.profile_tables(PlanRequest(question="how many?", tables=TABLES)).error.code == "QUERY_TIMEOUT"
    monkeypatch.setattr(profiling, "run_isolated", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("secret")))
    result = profiling.profile_tables(PlanRequest(question="how many?", tables=TABLES))
    assert result.error.code == "EXECUTION_ERROR" and "secret" not in result.error.message


# ---------- status, example ----------

def test_status_reflects_configuration(ai) -> None:
    ai([])
    assert client.get("/api/v1/analysis/status").json() == {
        "ai_enabled": True, "provider": "mock", "model": "mock-model", "message": ""}
    ai([], error=LlmError("not_configured", "x"))
    body = client.get("/api/v1/analysis/status").json()
    assert body["ai_enabled"] is False and body["provider"] is None and "not configured" in body["message"]


def test_example_endpoint_needs_no_ai_and_is_executable(ai) -> None:
    ai([], error=LlmError("not_configured", "x"))
    body = client.get("/api/v1/analysis/example").json()
    assert body["plan"]["status"] == "READY_FOR_REVIEW" and body["plan"]["rules"][0]["valid"] is True
    assert body["plan"]["sql_check"]["valid"] and body["mistaken_sql"] == MISTAKEN_SQL
    assert {t["name"] for t in body["tables"]} == {"customers", "orders", "order_items"}


# ---------- plan endpoint ----------

def test_plan_endpoint_happy_path(ai) -> None:
    provider = ai([plan_json()])
    response = client.post(PLAN_PATH, json=plan_body())
    body = response.json()
    assert response.status_code == 200 and body["status"] == "READY_FOR_REVIEW"
    assert body["sql"] == CORRECT_SQL and body["rules"][0]["rendered_text"].startswith("Sum of `total`")
    assert body["profile"]["tables"][1]["name"] == "orders" and len(provider.requests) == 1


def test_multi_table_plan_is_reviewable_and_only_approved_params_execute(ai) -> None:
    multi_rule = {
        **CANNED_PLAN.rules[0].model_dump(),
        "type": "multi_table_aggregate",
        "source_table": "",
        "source_tables": ["customers", "orders", "order_items"],
        "joins": [
            {"left_table": "customers", "left_column": "customer_id", "right_table": "orders", "right_column": "customer_id", "join_type": "inner"},
            {"left_table": "orders", "left_column": "order_id", "right_table": "order_items", "right_column": "order_id", "join_type": "inner"},
        ],
        "expected_cardinality": "one_to_many",
        "group_by": ["customers.customer_id"],
        "measure": "order_items.quantity",
        "filters": [{"table": "orders", "column": "status", "op": "=", "value": "paid", "values": []}],
        "result_group_columns": ["customer_id"],
        "result_measure": "total_items",
    }
    sql = ("SELECT c.customer_id, SUM(oi.quantity) AS total_items FROM customers c "
           "JOIN orders o ON c.customer_id = o.customer_id JOIN order_items oi ON o.order_id = oi.order_id "
           "WHERE o.status = 'paid' GROUP BY c.customer_id")
    provider = ai([json.dumps({**CANNED_PLAN.model_dump(), "sql": sql, "rules": [multi_rule]})])
    body = client.post(PLAN_PATH, json=plan_body()).json()
    assert body["status"] == "READY_FOR_REVIEW"
    assert body["rules"][0]["type"] == "multi_table_aggregate"
    assert body["rules"][0]["valid"] is True
    assert body["rules"][0]["params"]["source_tables"] == ["customers", "orders", "order_items"]
    assert body["rules"][0]["params"]["joins"][1]["right_column"] == "order_id"
    assert len(provider.requests) == 1

    execution = execute(sql=sql, rules=[body["rules"][0]["params"]])
    assert execution["status"] == "PASS"


def test_multi_table_categorical_case_mismatch_is_blocked_before_approval(ai) -> None:
    sql = ("SELECT o.customer_id, SUM(oi.quantity) AS total_items FROM orders o "
           "JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'completed' "
           "GROUP BY o.customer_id")
    provider = ai([multi_plan_json(sql, "completed")] * 3)
    response = client.post(PLAN_PATH, json=plan_body(tables=[t.model_dump() for t in completed_tables()]))
    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "NEEDS_ATTENTION"
    assert body["rules"][0]["valid"] is False
    assert any("was not found" in problem and "Completed" in problem for problem in body["rules"][0]["problems"])
    assert "completed" in body["sql"] and body["sql_check"]["valid"] is True
    assert "Completed" not in "\n".join(message.content for request in provider.requests for message in request.messages)


def test_multi_table_categorical_exact_case_can_be_reviewed(ai) -> None:
    sql = ("SELECT o.customer_id, SUM(oi.quantity) AS total_items FROM orders o "
           "JOIN order_items oi ON o.order_id = oi.order_id WHERE o.status = 'Completed' "
           "GROUP BY o.customer_id")
    provider = ai([multi_plan_json(sql, "Completed")])
    response = client.post(PLAN_PATH, json=plan_body(tables=[t.model_dump() for t in completed_tables()]))
    body = response.json()
    assert response.status_code == 200 and body["status"] == "READY_FOR_REVIEW"
    assert body["rules"][0]["valid"] is True and len(provider.requests) == 1


def test_plan_without_configuration_is_unavailable_and_profiles_nothing(ai, monkeypatch) -> None:
    ai([], error=LlmError("not_configured", "x"))
    monkeypatch.setattr(routes, "profile_tables", lambda r: (_ for _ in ()).throw(AssertionError("no worker needed")))
    body = client.post(PLAN_PATH, json=plan_body()).json()
    assert body["status"] == "UNAVAILABLE" and body["error"]["code"] == "AI_NOT_CONFIGURED"


def test_invalid_dataset_stops_before_any_llm_call(ai) -> None:
    provider = ai([plan_json()])
    body = client.post(PLAN_PATH, json=plan_body(tables=[{"name": "t", "csv": "a,b\n1"}])).json()
    assert body["status"] == "ERROR" and body["error"]["code"] == "INVALID_DATASET" and not provider.requests


def test_plan_provider_outage_is_graceful(ai) -> None:
    ai([LlmError("quota_exhausted", "raw provider text")])
    body = client.post(PLAN_PATH, json=plan_body()).json()
    assert body["status"] == "UNAVAILABLE" and body["error"]["code"] == "AI_QUOTA_EXHAUSTED"
    assert "raw provider text" not in json.dumps(body)


@pytest.mark.parametrize("sql", [
    CORRECT_SQL + " The rule is grouped by key and label. Sort is allowed.",
    'SELECT c.customer_id, c.customer_name ORDER BY total_revenue DESC;"',
])
def test_plan_malformed_model_sql_returns_safe_non_500_response(ai, sql) -> None:
    provider = ai([json.dumps({**CANNED_PLAN.model_dump(), "sql": sql})] * 3)
    response = client.post(PLAN_PATH, json=plan_body())
    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "NEEDS_ATTENTION"
    assert body["sql_check"]["valid"] is False
    assert body["attempts"] == 3
    assert "could not be parsed" in body["sql_check"]["error"].lower()


@pytest.mark.parametrize("sql", [
    CORRECT_SQL + " The rule is grouped by key and label. Sort is allowed.",
    'SELECT c.customer_id, c.customer_name ORDER BY total_revenue DESC;"',
])
def test_malformed_sql_cannot_be_verified(ai, sql) -> None:
    ai([])
    body = execute(sql=sql)
    assert body["status"] == "ERROR"
    assert body["error"]["code"] == "INVALID_SQL"


def test_plan_validates_the_request_shape(ai) -> None:
    ai([plan_json()])
    assert client.post(PLAN_PATH, json=plan_body(question="hi")).status_code == 422
    assert client.post(PLAN_PATH, json={"question": QUESTION, "tables": []}).status_code == 422


# ---------- execute: user-approved plans, deterministic verdicts ----------

def test_execute_pass_and_fail_with_evidence() -> None:
    passed = execute()
    assert passed["status"] == "PASS" and passed["results"][0]["evaluation"]["status"] == "PASS"
    assert "Sum of `total`" in passed["results"][0]["rendered_text"]

    failed = execute(sql=MISTAKEN_SQL)
    assert failed["status"] == "FAIL"
    evaluation = failed["results"][0]["evaluation"]
    mismatches = [e for e in evaluation["assertions"][0]["evidence"] if e["issue"] == "measure_mismatch"]
    assert {e["entity"]: (e["expected"], e["actual"]) for e in mismatches} == {1: ("200", "440"), 2: ("200", "400"), 3: ("100", "140")}
    assert evaluation["counterexamples"]["columns"] == ["customer_id", "expected", "actual"]


def test_execute_without_approved_rules_is_inconclusive_never_pass() -> None:
    body = execute(rules=[])
    assert body["status"] == "INCONCLUSIVE" and body["results"] == []


def test_unsupported_or_unknown_rule_types_are_inconclusive() -> None:
    unknown = {"id": "u1", "type": "average_per_group", "anything": 1}
    body = execute(rules=[unknown])
    assert body["status"] == "INCONCLUSIVE"
    assert body["results"][0]["evaluation"]["assertions"][0]["evidence"][0]["issue"] == "unsupported_rule"


def test_one_unsupported_rule_prevents_an_overall_pass() -> None:
    body = execute(rules=[RULE, {"id": "u1", "type": "unsupported"}])
    assert [r["evaluation"]["status"] for r in body["results"]] == ["PASS", "INCONCLUSIVE"]
    assert body["status"] == "INCONCLUSIVE"


def test_a_failing_rule_outweighs_an_unsupported_one() -> None:
    body = execute(sql=MISTAKEN_SQL, rules=[RULE, {"id": "u1", "type": "unsupported"}])
    assert body["status"] == "FAIL"


def test_several_rules_share_one_query_run() -> None:
    count_rule = {**RULE, "id": "r2", "aggregation": "count", "measure": None, "result_measure": "orders_paid"}
    sql = ("SELECT customer_id, SUM(total) AS paid_revenue, COUNT(*) AS orders_paid FROM orders "
           "WHERE status = 'paid' GROUP BY customer_id")
    body = execute(sql=sql, rules=[RULE, count_rule])
    assert body["status"] == "PASS" and len(body["results"]) == 2


def test_rules_are_revalidated_and_never_trusted() -> None:
    cases = [
        ({**RULE, "source_table": "ghost"}, "ERROR", "INVALID_RULE"),
        ({**RULE, "measure": "status"}, "ERROR", "INVALID_RULE"),
        ({**RULE, "filters": [{"column": "status", "op": ">", "value": "x", "values": []}]}, "ERROR", "INVALID_RULE"),
        ({**RULE, "aggregation": "median"}, "ERROR", "INVALID_RULE"),
        ({**RULE, "smuggled": "field"}, "ERROR", "INVALID_RULE"),
    ]
    for rule, status, code in cases:
        body = execute(rules=[rule])
        assert body["status"] == status and body["results"][0]["evaluation"]["error"]["code"] == code, rule


def test_label_instead_of_key_is_inconclusive_not_a_misleading_fail() -> None:
    sql = ("SELECT c.name AS customer_id, SUM(o.total) AS paid_revenue FROM orders o "
           "JOIN customers c ON c.customer_id = o.customer_id WHERE o.status = 'paid' GROUP BY c.name")
    body = execute(sql=sql)
    assert body["status"] == "INCONCLUSIVE"
    assert body["results"][0]["evaluation"]["assertions"][0]["evidence"][0]["issue"] == "unverifiable_result_mapping"


def test_user_edits_are_what_gets_verified() -> None:
    """The approved rules and the (possibly edited) SQL in the request are the
    only inputs: approving a stricter rule changes the verdict for the same SQL."""
    stricter = {**RULE, "filters": [{"column": "status", "op": "in", "value": "", "values": ["paid", "refunded"]}]}
    assert execute()["status"] == "PASS"
    assert execute(rules=[stricter])["status"] == "FAIL"


@pytest.mark.parametrize("sql, code", [
    ("DROP TABLE orders", "INVALID_SQL"),
    ("SELECT * FROM read_csv('/etc/passwd')", "INVALID_SQL"),
    ("SELECT 1; SELECT 2", "INVALID_SQL"),
    ("SELECT x FROM ghost", "INVALID_SQL"),
])
def test_execute_revalidates_the_sql(sql, code) -> None:
    body = execute(sql=sql)
    assert body["status"] == "ERROR" and body["error"]["code"] == code


def test_execute_dataset_and_runtime_errors() -> None:
    assert execute(tables=[{"name": "orders", "csv": "a,b\n1"}])["error"]["code"] == "INVALID_DATASET"
    body = execute(sql="SELECT customer_id, CAST(status AS DATE) AS paid_revenue FROM orders")
    assert body["status"] == "ERROR" and body["error"]["code"] == "EXECUTION_ERROR"
    assert "Conversion" not in json.dumps(body)


def test_aggregate_verdict_precedence() -> None:
    assert aggregate_status([]) == "INCONCLUSIVE"
    assert aggregate_status(["PASS"]) == "PASS"
    assert aggregate_status(["PASS", "INCONCLUSIVE"]) == "INCONCLUSIVE"
    assert aggregate_status(["PASS", "ERROR", "INCONCLUSIVE"]) == "ERROR"
    assert aggregate_status(["ERROR", "FAIL", "PASS"]) == "FAIL"


def test_execute_has_no_llm_dependency(ai) -> None:
    ai([], error=LlmError("auth", "x"))      # even a broken provider cannot affect verification
    assert execute()["status"] == "PASS"


# ---------- guards ----------

def test_real_app_has_separate_guards_for_plan_and_evaluation_routes() -> None:
    client.get("/health")
    layers = []
    layer = real_app.middleware_stack
    while hasattr(layer, "app"):
        if isinstance(layer, EvaluationGuardMiddleware):
            layers.append(layer)
        layer = layer.app
    paths = sorted(layer.paths for layer in layers)
    assert paths == sorted([(PLAN_PATH,), (PROFILE_PATH,), (EVALUATIONS_PATH, EXECUTE_PATH)])
    plan_layer = next(l for l in layers if l.paths == (PLAN_PATH,))
    assert plan_layer.config.max_concurrent == 1


def make_guarded_app(config, paths, handler_delay=None):
    app = FastAPI()
    app.add_middleware(EvaluationGuardMiddleware, config=config, paths=paths)
    for path in (EVALUATIONS_PATH, EXECUTE_PATH, PLAN_PATH):
        @app.post(path)
        async def ok() -> dict:
            if handler_delay:
                await handler_delay()
            return {"ok": True}
    return app


def test_guard_state_is_shared_within_a_route_group_and_separate_between_groups() -> None:
    config = ProtectionConfig(rate_limit_requests=2)
    app = FastAPI()
    for paths in ((EVALUATIONS_PATH, EXECUTE_PATH), (PLAN_PATH,)):
        app.add_middleware(EvaluationGuardMiddleware, config=config, paths=paths)

    for path in (EVALUATIONS_PATH, EXECUTE_PATH, PLAN_PATH):
        app.post(path)(lambda: {"ok": True})
    web = TestClient(app, client=("10.1.1.1", 1))
    assert web.post(EVALUATIONS_PATH, json={}).status_code == 200
    assert web.post(EXECUTE_PATH, json={}).status_code == 200          # second request in the shared group
    assert web.post(EVALUATIONS_PATH, json={}).status_code == 429      # shared limiter is now full
    assert web.post(PLAN_PATH, json={}).status_code == 200             # the plan group is untouched
    assert web.post(PLAN_PATH, json={}).status_code == 200
    assert web.post(PLAN_PATH, json={}).status_code == 429


def test_plan_route_enforces_body_size_rate_limit_and_concurrency() -> None:
    config = ProtectionConfig.from_env_ai()
    assert (config.max_concurrent, config.rate_limit_requests, config.rate_limit_window_seconds) == (1, 100000, 3600)

    small = ProtectionConfig(max_body_bytes=2048)
    web = TestClient(make_guarded_app(small, (PLAN_PATH,)), client=("10.2.2.2", 1))
    too_big = web.post(PLAN_PATH, content=b"{" + b" " * 4096 + b"}", headers={"content-type": "application/json"})
    assert too_big.status_code == 413 and too_big.json()["error"]["code"] == "REQUEST_TOO_LARGE"

    async def scenario():
        gate = asyncio.Event()

        async def slow():
            await gate.wait()

        app = make_guarded_app(ProtectionConfig(max_concurrent=1), (PLAN_PATH,), slow)
        transport = httpx.ASGITransport(app=app, client=("10.3.3.3", 1))
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            first = asyncio.create_task(http.post(PLAN_PATH, json={}))
            await asyncio.sleep(0.2)
            busy = await http.post(PLAN_PATH, json={})
            gate.set()
            assert (await first).status_code == 200
            return busy

    busy = asyncio.run(scenario())
    assert busy.status_code == 503 and busy.json()["error"]["code"] == "SERVER_BUSY"


def test_ai_guard_defaults_are_tighter_than_evaluation(monkeypatch) -> None:
    for name in ("TWOANSWERS_AI_RATE_LIMIT_REQUESTS", "TWOANSWERS_AI_RATE_LIMIT_WINDOW_SECONDS", "TWOANSWERS_AI_MAX_CONCURRENT"):
        monkeypatch.delenv(name, raising=False)
    ai_config = ProtectionConfig.from_env_ai()
    assert (ai_config.max_concurrent, ai_config.rate_limit_requests, ai_config.rate_limit_window_seconds) == (1, 20, 3600)


def test_health_stays_responsive_while_a_plan_is_pending(ai) -> None:
    release = threading.Event()
    started = threading.Event()

    def slow_provider(request):
        started.set()
        release.wait(timeout=10)
        return plan_json()

    ai([slow_provider])

    async def scenario():
        transport = httpx.ASGITransport(app=real_app, client=("10.4.4.4", 1))
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            pending = asyncio.create_task(http.post(PLAN_PATH, json=plan_body()))
            for _ in range(100):
                if started.is_set():
                    break
                await asyncio.sleep(0.1)
            began = time.monotonic()
            assert (await http.get("/health")).status_code == 200
            latency = time.monotonic() - began
            release.set()
            assert (await pending).json()["status"] == "READY_FOR_REVIEW"
            return latency

    try:
        assert asyncio.run(scenario()) < 1.0
    finally:
        release.set()
