"""The verification trace records what happened and nothing else, and changes no verdict."""

from app.ai_models import ApprovedRule, ExecuteRequest
from app.analysis_engine import execute_plan
from app.demo_example import CORRECT_SQL, MISTAKEN_SQL, TABLES, build_example
from app.evaluation_models import TableRequest

RULE = ApprovedRule(**build_example().plan.rules[0].params.model_dump())
UNSUPPORTED = ApprovedRule(id="r9", type="ranking")


def run(sql=CORRECT_SQL, rules=(RULE,), tables=TABLES):
    return execute_plan(ExecuteRequest(sql=sql, rules=list(rules), tables=tables))


def steps(response):
    return [(s.step, s.ok) for s in response.trace]


def test_a_full_run_records_each_step_with_counts() -> None:
    response = run()
    assert steps(response) == [("tables_loaded", True), ("sql_validated", True), ("query_executed", True), ("rule_checked", True)]
    loaded, _, executed, checked = response.trace
    assert (loaded.tables, loaded.rows, executed.rows) == (3, 21, 3)
    assert (checked.rule_id, checked.verdict, checked.reason) == (RULE.id, "PASS", None)


def test_verdicts_are_reported_as_they_are() -> None:
    assert run(MISTAKEN_SQL).trace[-1].verdict == "FAIL"
    response = run(rules=(RULE, UNSUPPORTED))
    assert response.status == "INCONCLUSIVE"
    assert [(s.rule_id, s.verdict, s.reason) for s in response.trace if s.step == "rule_checked"] == [
        (RULE.id, "PASS", None), ("r9", "INCONCLUSIVE", "unsupported_rule")]


def test_later_steps_are_absent_when_an_earlier_one_stops() -> None:
    rejected = run("DELETE FROM orders")
    assert steps(rejected) == [("tables_loaded", True), ("sql_validated", False)] and rejected.trace[-1].reason == "INVALID_SQL"
    crashed = run("SELECT nope FROM orders")
    assert steps(crashed)[-1] == ("query_executed", False) and crashed.status == "ERROR"
    bad = run(tables=[TableRequest(name="orders", csv="a,b\n1\n")])
    assert steps(bad) == [("tables_loaded", False)]


def test_a_rule_that_errors_is_recorded_as_not_finished() -> None:
    response = run("SELECT customer_id FROM orders")
    assert response.trace[-1].ok is False and response.trace[-1].reason == "RESULT_COLUMN_NOT_FOUND"


def test_the_trace_holds_no_data_or_names_from_the_tables() -> None:
    text = "".join(s.model_dump_json() for s in run(MISTAKEN_SQL).trace)
    for value in ("Ada", "Grace", "orders", "order_items", "paid", "120"):
        assert value not in text


def test_no_trace_when_there_is_nothing_to_report(monkeypatch) -> None:
    import app.evaluation_engine as engine

    assert run(rules=()).trace is None
    monkeypatch.setattr(engine, "QUERY_TIMEOUT_SECONDS", 0.001)
    assert run().trace is None
