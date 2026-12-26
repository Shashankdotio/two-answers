"""Deterministic data profiling: types, keys, relationships and quality warnings."""

import json
import sys

import pytest
from fastapi.testclient import TestClient

from app import evaluation_engine as engine
from app.data_models import DataProfileRequest
from app.data_profile import profile_data
from app.evaluation_models import TableRequest
from app.main import app as real_app
from app.protection import EvaluationGuardMiddleware, PROFILE_PATH, ProtectionConfig

URL = "/api/v1/data/profile"
CUSTOMERS = "customer_id,customer_name,region,signup_date,ssn_number\n1,Avery Chen,East,2025-01-04,111223333\n2,Jordan Patel,west,2025-02-10,222334444\n3,Morgan Rivera,West,2025-03-22,333445555\n"
ORDERS = "order_id,customer_id,status,order_total\n1001,1,Completed,60.50\n1002,1,Completed,40\n1003,2,Cancelled,50\n"
ITEMS = "order_item_id,order_id,line_total\n1,1001,24\n2,1001,36.50\n3,1002,40\n4,1003,50\n"


def profile(**csvs):
    return profile_data(DataProfileRequest(tables=[TableRequest(name=n, csv=c) for n, c in csvs.items()]))


@pytest.fixture(scope="module")
def shop():
    engine_timeout = engine.QUERY_TIMEOUT_SECONDS
    engine.QUERY_TIMEOUT_SECONDS = 30
    try:
        return profile(customers=CUSTOMERS, orders=ORDERS, order_items=ITEMS)
    finally:
        engine.QUERY_TIMEOUT_SECONDS = engine_timeout


def table(result, name):
    return next(t for t in result.tables if t.name == name)


def column(result, name, column_name):
    return next(c for c in table(result, name).columns if c.name == column_name)


def relationship(result, child, parent):
    return next(r for r in result.relationships if r.child_table == child and r.parent_table == parent)


def warning_codes(result):
    return [(w.code, w.table, w.column, w.count) for w in result.warnings]


def test_types_counts_and_ranges(shop) -> None:
    assert shop.status == "OK"
    assert column(shop, "orders", "order_total").detected_type == "decimal"
    date = column(shop, "customers", "signup_date")
    assert (date.detected_type, date.engine_type, date.min, date.max) == ("date", "VARCHAR", "2025-01-04", "2025-03-22")
    status = column(shop, "orders", "status")
    assert (status.detected_type, status.distinct_count, status.null_count, status.min) == ("text", 2, 0, None)


def test_sensitive_looking_ranges_are_withheld_and_no_text_values_are_returned(shop) -> None:
    number = column(shop, "customers", "ssn_number")
    assert number.range_withheld and number.min is None and number.max is None
    body = shop.model_dump_json()
    for value in ("Avery", "Morgan", "Completed", "Cancelled", "East", "111223333"):
        assert value not in body


def test_key_candidates_prefer_named_keys_and_skip_amounts(shop) -> None:
    keys = table(shop, "orders").key_candidates
    assert keys[0].column == "order_id" and keys[0].name_matches
    assert "order_total" not in [k.column for k in keys]


def test_relationships_are_checked_against_the_data_and_directed_child_to_parent(shop) -> None:
    pairs = {(r.child_table, r.child_column, r.parent_table, r.status, r.cardinality) for r in shop.relationships}
    assert pairs == {
        ("orders", "customer_id", "customers", "validated", "many_to_one"),
        ("order_items", "order_id", "orders", "validated", "many_to_one"),
    }
    assert relationship(shop, "orders", "customers").unreferenced_parents == 1


def test_case_variants_are_counted_without_quoting_them(shop) -> None:
    assert ("inconsistent_text", "customers", "region", 1) in warning_codes(shop)


def test_unmatched_rows_make_a_relationship_partial() -> None:
    result = profile(customers="customer_id\n1\n", orders="order_id,customer_id\n1,1\n2,9\n3,\n")
    link = relationship(result, "orders", "customers")
    assert (link.status, link.matched_rows, link.unmatched_rows, link.missing_rows) == ("partial", 1, 1, 1)
    assert ("unmatched_keys", "orders", "customer_id", 1) in warning_codes(result)
    assert ("missing_values", "orders", "customer_id", 1) in warning_codes(result)


def test_repeated_parent_key_gives_no_cardinality() -> None:
    result = profile(customers="customer_id,name\n1,a\n1,b\n", orders="order_id,customer_id\n1,1\n2,1\n")
    link = relationship(result, "orders", "customers")
    assert (link.status, link.cardinality, link.repeated_parent_keys) == ("unverified", None, 1)
    assert [w for w in warning_codes(result) if w[0] == "duplicate_key"] == [("duplicate_key", "customers", "customer_id", 1)]


def test_type_mismatch_is_not_validated() -> None:
    result = profile(customers="customer_id\nC1\nC2\n", orders="order_id,customer_id\n1,1\n")
    link = relationship(result, "orders", "customers")
    assert (link.status, link.cardinality) == ("unverified", None)
    assert any(w.code == "type_mismatch" for w in result.warnings)


def test_generic_id_columns_and_value_overlap_alone_are_not_relationships() -> None:
    result = profile(a="id,quantity\n1,1\n2,2\n", b="id,quantity\n1,1\n2,2\n")
    assert result.relationships == []


def test_bare_id_parent_and_one_to_one() -> None:
    result = profile(users="id,name\n1,a\n2,b\n", profiles="profile_id,user_id\n5,1\n6,2\n")
    link = relationship(result, "profiles", "users")
    assert (link.child_column, link.parent_column, link.cardinality) == ("user_id", "id", "one_to_one")


def test_duplicate_and_empty_tables() -> None:
    result = profile(t="a,b\n1,x\n1,x\n", empty="c\n")
    assert table(result, "t").duplicate_row_count == 1
    assert {"duplicate_rows", "empty_table"} <= {w.code for w in result.warnings}
    assert table(result, "empty").key_candidates == []


def test_invalid_csv_is_an_error_without_values() -> None:
    result = profile(t="a,b\nsecret-value\n")
    assert result.status == "ERROR" and result.error.code == "INVALID_DATASET"
    assert "secret-value" not in result.model_dump_json()


def test_profiling_runs_in_the_worker_and_needs_no_llm(monkeypatch) -> None:
    import duckdb

    def forbidden(*_args, **_kwargs):
        raise AssertionError("must not run in the API process")

    monkeypatch.setattr(duckdb, "connect", forbidden)
    monkeypatch.setattr(engine, "parse_and_limit_tables", forbidden)
    monkeypatch.setattr("app.llm.create_provider", forbidden)
    assert profile(t="a\n1\n").status == "OK"


def test_timeout_is_reported_not_raised(monkeypatch) -> None:
    monkeypatch.setattr(engine, "QUERY_TIMEOUT_SECONDS", 0.001)
    result = profile(t="a\n1\n")
    assert result.status == "ERROR" and result.error.code == "QUERY_TIMEOUT"


def test_http_route_and_its_own_guard() -> None:
    client = TestClient(real_app)
    body = client.post(URL, json={"tables": [{"name": "t", "csv": "a\n1\n"}]}).json()
    assert body["status"] == "OK" and body["tables"][0]["row_count"] == 1
    assert client.post(URL, json={"tables": []}).status_code == 422
    huge = client.post(URL, content=b"x", headers={"content-type": "application/json", "content-length": str(10**9)})
    assert huge.status_code == 413
    layers, layer = [], real_app.middleware_stack
    while layer is not None:
        if isinstance(layer, EvaluationGuardMiddleware):
            layers.append(layer)
        layer = getattr(layer, "app", None)
    own = next(g for g in layers if PROFILE_PATH in g.paths)
    assert own.paths == (PROFILE_PATH,)                      # shares no counters with verification
    assert all(own.rate_limiter is not g.rate_limiter for g in layers if g is not own)
    assert ProtectionConfig.from_env_profile().max_concurrent == 2


# ---------- ambiguity and agreement with the verifier ----------

def test_blank_foreign_key_is_not_reported_as_confirmed() -> None:
    result = profile(customers="customer_id\n1\n", orders="order_id,customer_id\n1,1\n2,\n")
    link = relationship(result, "orders", "customers")
    assert (link.status, link.missing_rows, link.ambiguous) == ("partial", 1, False)
    assert next(w for w in result.warnings if w.code == "missing_values").severity == "warning"


def test_a_second_candidate_parent_is_flagged_and_claims_nothing() -> None:
    result = profile(customers="customer_id\n1\n2\n", orders="order_id,customer_id\n1,1\n2,1\n",
                     customer_profiles="customer_id,tier\n1,a\n2,b\n")
    named, other = relationship(result, "orders", "customers"), relationship(result, "orders", "customer_profiles")
    assert (named.status, named.cardinality, named.ambiguous) == ("validated", "many_to_one", False)
    assert (other.status, other.cardinality, other.ambiguous) == ("unverified", None, True)
    assert any(w.code == "ambiguous_relationship" and w.table == "orders" for w in result.warnings)


def test_no_named_owner_means_every_candidate_is_ambiguous() -> None:
    result = profile(north="region_id,a\n1,x\n2,y\n", south="region_id,b\n1,x\n2,y\n", sales="sale_id,region_id\n1,1\n2,1\n")
    assert result.relationships and all(r.ambiguous and r.status == "unverified" and r.cardinality is None for r in result.relationships)
    assert {(w.table, w.column) for w in result.warnings if w.code == "ambiguous_relationship"} == {("sales", "region_id"), ("south", "region_id")}
