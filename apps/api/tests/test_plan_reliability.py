"""Planning reliability: output columns, named SQL errors, local value checks,
SQL/rule consistency, temperature, truncation and bounded repair."""

import json

import pytest
from fastapi.testclient import TestClient

import app.analysis_routes as routes
import app.plan_workflow as workflow
from app.ai_budget import DailyBudget
from app.ai_models import PlanRequest
from app.demo_example import CANNED_PLAN, CORRECT_SQL, QUESTION, TABLES, build_example
from app.group_rules import SchemaIndex
from app.llm import MockProvider
from app.llm.base import LlmConfig, LlmRequest, LlmResponse, Message
from app.llm.openai_compat import OpenAICompatProvider
from app.main import app as real_app
from app.plan_validation import check_sql, validate_plan
from app.profiling import profile_tables
from app.sql_validator import SqlValidationError, validate_select

EXAMPLE = build_example()
PROFILE = EXAMPLE.plan.profile
SCHEMA = SchemaIndex({t.name: {c.name: c.type for c in t.columns} for t in PROFILE.tables})
LOCAL = {"orders": {"status": ["cancelled", "paid", "pending", "refunded"]}}


def plan_json(**changes) -> str:
    data = CANNED_PLAN.model_dump()
    data.update(changes)
    return json.dumps(data)


def rule_json(**changes) -> dict:
    data = CANNED_PLAN.rules[0].model_dump()
    data.update(changes)
    return data


def filt(value: str, op: str = "=", values=None) -> dict:
    return {"column": "status", "op": op, "value": value if op != "in" else "", "values": values or []}


def validated(sql=CORRECT_SQL, rules=None, local=None, share=False):
    plan = CANNED_PLAN.model_copy(update={"sql": sql, "rules": [__import__("app.ai_models", fromlist=["LlmRule"]).LlmRule(**r) for r in (rules or [rule_json()])]})
    return validate_plan(plan, SCHEMA, local, share)


def run(script, request=None, local=None, provider=None):
    provider = provider or MockProvider(script)
    result = workflow.generate_plan(
        request or PlanRequest(question=QUESTION, tables=TABLES), PROFILE, provider, DailyBudget(50), local_values=local,
    )
    return result, provider


# ---------- 1. required output columns ----------

def test_valid_sql_passes_all_consistency_checks() -> None:
    v = validated()
    assert v.problems == [] and v.rules[0].valid and v.warnings == []


def test_structured_plan_keeps_sql_and_rules_in_their_own_fields() -> None:
    from app.ai_models import parse_llm_plan

    parsed = parse_llm_plan(plan_json(sql=CORRECT_SQL, rules=[rule_json(rationale="The rule is independent of SQL prose.")]))
    assert parsed.sql == CORRECT_SQL
    assert parsed.rules[0].rationale == "The rule is independent of SQL prose."


@pytest.mark.parametrize("sql", [
    "SELECT o.customer_id AS customer_id, SUM(o.total) AS paid_revenue FROM orders o WHERE o.status='paid' GROUP BY o.customer_id",
    "SELECT customer_id, SUM(total) AS PAID_REVENUE FROM orders WHERE status = 'paid' GROUP BY customer_id",
    "SELECT c.name, o.customer_id, SUM(o.total) paid_revenue FROM orders o JOIN customers c ON c.customer_id=o.customer_id WHERE o.status='paid' GROUP BY o.customer_id, c.name",
])
def test_aliases_case_and_extra_descriptive_columns_are_accepted(sql) -> None:
    v = validated(sql)
    assert v.problems == [], v.problems


def test_missing_group_column_is_specific_and_goes_to_repair() -> None:
    sql = "SELECT SUM(total) AS paid_revenue FROM orders WHERE status = 'paid'"
    v = validated(sql)
    message = next(p for p in v.problems if "group column named `customer_id`" in p)
    assert "paid_revenue" in message and "Select the group column as `customer_id`" in message
    # the rule is sound, so it stays approvable; the SQL is what needs the fix
    assert message in v.repair_problems and v.rules[0].valid is True
    assert any("group column named `customer_id`" in p for p in v.rules[0].problems)


def test_missing_measure_alias_is_specific() -> None:
    sql = "SELECT customer_id, SUM(total) AS revenue FROM orders WHERE status = 'paid' GROUP BY customer_id"
    v = validated(sql)
    assert any("`paid_revenue`" in p and "Alias the aggregate `AS paid_revenue`" in p for p in v.repair_problems)


def test_select_star_cannot_be_checked_statically_so_it_warns() -> None:
    v = validated("SELECT * FROM orders")
    assert any("SELECT *" in w for w in v.warnings)


def test_missing_output_column_is_repaired_before_any_execution() -> None:
    bad = plan_json(sql="SELECT SUM(total) AS paid_revenue FROM orders WHERE status = 'paid'")
    result, provider = run([bad, plan_json()])
    assert result.status == "READY_FOR_REVIEW" and result.attempts == 2
    assert "group column named `customer_id`" in provider.requests[1].messages[-1].content


# ---------- 2. named unsupported functions ----------

@pytest.mark.parametrize("call, name", [
    ("TRY_CAST(total AS DOUBLE)", "TRY_CAST"), ("TRIM(status)", "TRIM"), ("STRFTIME(status, '%Y')", "STRFTIME"),
    ("ANY_VALUE(status)", "ANY_VALUE"), ("MADE_UP_FN(total)", "MADE_UP_FN"),
])
def test_unsupported_function_is_named(call, name) -> None:
    with pytest.raises(SqlValidationError) as caught:
        validate_select(f"SELECT {call} FROM orders", {"orders"})
    assert caught.value.function_name == name
    assert str(caught.value) == "The query uses an unsupported function."   # evaluation-endpoint contract is unchanged


def test_coalesce_remains_supported() -> None:
    validate_select("SELECT COALESCE(SUM(total), 0) AS t FROM orders", {"orders"})
    sql = "SELECT customer_id, COALESCE(SUM(total), 0) AS paid_revenue FROM orders WHERE status = 'paid' GROUP BY customer_id"
    assert validated(sql).problems == []


def test_plan_check_and_repair_prompt_name_the_function() -> None:
    check, problems = check_sql("SELECT TRY_CAST(total AS DOUBLE) AS paid_revenue FROM orders", SCHEMA)
    assert check.error == "Unsupported SQL function: TRY_CAST." and problems == ["SQL rejected: Unsupported SQL function: TRY_CAST."]
    bad = plan_json(sql="SELECT customer_id, SUM(TRY_CAST(total AS DOUBLE)) AS paid_revenue FROM orders WHERE status='paid' GROUP BY customer_id")
    result, provider = run([bad, plan_json()])
    assert result.status == "READY_FOR_REVIEW"
    assert "Unsupported SQL function: TRY_CAST." in provider.requests[1].messages[-1].content


def test_function_allow_list_was_not_widened() -> None:
    from app.sql_validator import ALLOWED_FUNCTIONS
    assert not {"try_cast", "trim", "strftime", "any_value", "list", "string_agg", "first"} & ALLOWED_FUNCTIONS


# ---------- 3. local categorical-value validation ----------

def test_exact_value_matches() -> None:
    v = validated(local=LOCAL)
    assert v.problems == [] and v.warnings == []


def test_case_difference_gets_a_single_suggestion_and_is_not_rewritten() -> None:
    sql = CORRECT_SQL.replace("'paid'", "'PAID'")
    v = validated(sql, [rule_json(filters=[filt("PAID")])], LOCAL)
    assert any("Value 'PAID' was not found in `orders.status`. Did you mean 'paid'?" in p for p in v.problems)
    assert v.rules[0].params.filters[0].value == "PAID"          # never silently rewritten
    assert v.sql == sql


def test_missing_value_is_reported() -> None:
    v = validated(CORRECT_SQL.replace("'paid'", "'shipped'"), [rule_json(filters=[filt("shipped")])], LOCAL)
    assert any("Value 'shipped' was not found in `orders.status`." in p and "Did you mean" not in p for p in v.problems)


def test_ambiguous_match_asks_for_clarification_and_is_not_sent_to_the_model() -> None:
    local = {"orders": {"status": ["Paid", "paid", "PAID"]}}
    v = validated(CORRECT_SQL.replace("'paid'", "'pAid'"), [rule_json(filters=[filt("pAid")])], local)
    assert any("ambiguous" in p for p in v.problems)
    assert v.repair_problems == []                                  # only the user can settle it


def test_not_equal_with_unknown_value_is_only_a_warning() -> None:
    sql = CORRECT_SQL.replace("status = 'paid'", "status <> 'shipped'")
    v = validated(sql, [rule_json(filters=[filt("shipped", "!=")])], LOCAL)
    assert v.problems == [] and any("'shipped' was not found" in w for w in v.warnings)


def test_in_filter_checks_every_value() -> None:
    sql = CORRECT_SQL.replace("status = 'paid'", "status IN ('paid', 'shipped')")
    v = validated(sql, [rule_json(filters=[filt("", "in", ["paid", "shipped"])])], LOCAL)
    assert len([p for p in v.problems if "was not found" in p]) == 1


def test_unknown_columns_without_local_values_are_not_checked() -> None:
    assert validated(local={}).problems == [] and validated(local=None).problems == []


def test_repair_text_hides_source_values_unless_sharing_is_enabled() -> None:
    sql = CORRECT_SQL.replace("'paid'", "'PAID'")
    rules = [rule_json(filters=[filt("PAID")])]
    private = validated(sql, rules, LOCAL, share=False).repair_problems
    shared = validated(sql, rules, LOCAL, share=True).repair_problems
    assert not any("'paid'" in p or "Did you mean" in p for p in private)
    assert any("differs only in letter case" in p for p in private)
    assert any("Did you mean 'paid'?" in p for p in shared)


def test_profiling_collects_local_values_but_never_returns_them_to_the_client() -> None:
    request = PlanRequest(question=QUESTION, tables=TABLES)           # share_samples defaults to False
    assert request.share_samples is False
    result = profile_tables(request)
    assert result.local_values["orders"]["status"] == ["cancelled", "paid", "pending", "refunded"]
    assert result.profile.samples_included is False
    assert all(not c.values for t in result.profile.tables for c in t.columns)
    assert "refunded" not in result.profile.model_dump_json()


def test_end_to_end_values_never_reach_the_provider_when_sharing_is_off() -> None:
    provider = MockProvider([plan_json(sql=CORRECT_SQL.replace("'paid'", "'PAID'"),
                                       rules=[rule_json(filters=[filt("PAID")])]), plan_json()])
    runtime = routes.AiRuntime(provider, None, 1200)
    real_app.dependency_overrides[routes.get_runtime] = lambda: runtime
    real_app.dependency_overrides[routes.get_budget] = lambda: DailyBudget(50)
    try:
        body = {"question": QUESTION, "tables": [t.model_dump() for t in TABLES]}
        response = TestClient(real_app).post("/api/v1/analysis/plan", json=body)
    finally:
        real_app.dependency_overrides.clear()
    assert response.status_code == 200 and len(provider.requests) == 2        # the case error triggered a repair
    sent = "\n".join(m.content for r in provider.requests for m in r.messages)
    # (status words such as "refunded" also appear in the model's own canned text, so use values only the data has)
    for private_value in ("enterprise", "Margaret", "Linus", "Grace", "120.00", "retail"):
        assert private_value not in sent
    assert "Did you mean" not in sent
    assert "Margaret" not in response.text and "enterprise" not in response.text


# ---------- 4. SQL <-> rule consistency ----------

def test_rule_and_query_with_different_value_casing_block() -> None:
    sql = CORRECT_SQL.replace("'paid'", "'Paid'")
    v = validated(sql)       # no local values: the contradiction is found statically
    assert any("compares `status` to 'Paid'" in p for p in v.repair_problems)


def test_aggregation_contradiction_blocks_but_equivalents_do_not() -> None:
    bad = "SELECT customer_id, COUNT(*) AS paid_revenue FROM orders WHERE status='paid' GROUP BY customer_id"
    assert any("SUM aggregate" in p for p in validated(bad).problems)
    for good in [
        "SELECT customer_id, SUM(CASE WHEN status='paid' THEN total ELSE 0 END) AS paid_revenue FROM orders WHERE status IN ('paid') GROUP BY customer_id",
        "WITH p AS (SELECT customer_id, total FROM orders WHERE status = 'paid') SELECT customer_id, SUM(total) AS paid_revenue FROM p GROUP BY customer_id",
        "SELECT customer_id, ROUND(SUM(total), 2) AS paid_revenue FROM orders WHERE 'paid' = status GROUP BY customer_id",
    ]:
        assert validated(good).problems == [], good


def test_query_that_never_applies_the_filter_or_measure_blocks() -> None:
    no_filter = "SELECT customer_id, SUM(total) AS paid_revenue FROM orders GROUP BY customer_id"
    assert any("never references that column" in p for p in validated(no_filter).problems)
    no_measure = "SELECT customer_id, SUM(order_id) AS paid_revenue FROM orders WHERE status='paid' GROUP BY customer_id"
    assert any("never references the measure column `total`" in p for p in validated(no_measure).problems)


def test_opposite_polarity_is_not_judged() -> None:
    sql = CORRECT_SQL.replace("status = 'paid'", "status NOT IN ('refunded', 'pending', 'cancelled')")
    v = validated(sql)
    assert v.problems == [] and any("could not confirm statically" in w for w in v.warnings)


def test_filter_through_a_function_is_a_warning_not_a_rejection() -> None:
    sql = CORRECT_SQL.replace("status = 'paid'", "LOWER(status) = 'paid'")
    v = validated(sql)
    assert v.problems == [] and v.warnings


# ---------- 5. generation parameters ----------

def test_planning_requests_temperature_zero() -> None:
    _, provider = run([plan_json()])
    assert provider.requests[0].temperature == 0.0


def test_temperature_reaches_the_http_body_and_config_is_the_fallback() -> None:
    config = LlmConfig(provider="groq", model="m", api_key="k", base_url="https://x/v1", temperature=0.7)
    provider = OpenAICompatProvider(
        name="groq", config=config, base_url="https://x/v1", structured_mode="json_schema_strict",
        max_tokens_param="max_completion_tokens",
    )
    base = dict(messages=[Message("user", "hi")], json_schema={"type": "object", "properties": {}, "required": [], "additionalProperties": False})
    assert provider._body(LlmRequest(**base, temperature=0.0))["temperature"] == 0.0
    assert provider._body(LlmRequest(**base))["temperature"] == 0.7
    assert "seed" not in provider._body(LlmRequest(**base))


# ---------- 6. truncated responses ----------

class Scripted(MockProvider):
    """Mock whose items are (text, finish_reason)."""
    def generate(self, request):
        self.requests.append(request)
        text, reason = self.script.pop(0)
        return LlmResponse(text=text, model=self.model, finish_reason=reason)


def test_truncated_response_is_repaired_with_an_explicit_message() -> None:
    provider = Scripted([('{"answerable": tr', "length"), (plan_json(), "stop")])
    result, _ = run(None, provider=provider)
    assert result.status == "READY_FOR_REVIEW" and result.attempts == 2
    repair = provider.requests[1].messages
    assert "cut off at the output-token limit" in repair[-1].content
    assert not any(m.role == "assistant" for m in repair)          # the broken JSON is not re-sent


def test_truncation_is_bounded_and_never_a_parse_error() -> None:
    provider = Scripted([('{"answ', "length")] * 5)
    result, _ = run(None, provider=provider)
    assert result.status == "NEEDS_ATTENTION" and result.attempts == 3 and len(provider.requests) == 3
    assert "cut off" in result.message and result.error is None


# ---------- 7. bounded repair ----------

def test_first_repair_succeeds() -> None:
    result, provider = run([plan_json(sql="SELECT customer_id FROM orders"), plan_json()])
    assert result.status == "READY_FOR_REVIEW" and result.attempts == 2


def test_second_repair_can_succeed() -> None:
    bad = plan_json(sql="SELECT customer_id FROM orders")
    result, provider = run([bad, bad, plan_json()])
    assert result.status == "READY_FOR_REVIEW" and result.attempts == 3


def test_both_repairs_fail_gives_needs_attention_with_reasons() -> None:
    bad = plan_json(sql="SELECT customer_id FROM orders")
    result, provider = run([bad, bad, bad, plan_json()])
    assert result.status == "NEEDS_ATTENTION" and result.attempts == 3 and len(provider.requests) == 3
    assert provider.script == [plan_json()]
    assert any("Unresolved" in w and "paid_revenue" in w for w in result.warnings)
    assert "needs attention" in result.message


@pytest.mark.parametrize("sql", [
    CORRECT_SQL + " The rule is grouped by key and label. Sort is allowed.",
    'SELECT c.customer_id, c.customer_name ORDER BY total_revenue DESC;"',
])
def test_malformed_sql_is_a_bounded_validation_problem_not_an_endpoint_crash(sql) -> None:
    result, provider = run([plan_json(sql=sql)] * 4)
    assert result.status == "NEEDS_ATTENTION"
    assert result.sql_check.valid is False
    assert result.attempts == workflow.MAX_REPAIRS + 1
    assert len(provider.requests) == workflow.MAX_REPAIRS + 1
    assert any("could not be parsed" in warning.lower() for warning in result.warnings)


def test_no_repair_when_only_the_user_can_settle_the_problem() -> None:
    local = {"orders": {"status": ["Paid", "paid", "PAID"]}}
    plan = plan_json(sql=CORRECT_SQL.replace("'paid'", "'pAid'"), rules=[rule_json(filters=[filt("pAid")])])
    result, provider = run([plan, plan_json()], local=local)
    assert result.status == "NEEDS_ATTENTION" and len(provider.requests) == 1
    assert any("ambiguous" in w for w in result.warnings)


def test_repair_prompt_protects_the_business_meaning() -> None:
    _, provider = run([plan_json(sql="SELECT customer_id FROM orders"), plan_json()])
    text = provider.requests[1].messages[-1].content
    assert "unchanged unless a listed problem requires" in text


def test_repair_that_changes_rule_definitions_is_flagged() -> None:
    changed = rule_json(filters=[filt("refunded")], )
    first = plan_json(sql="SELECT customer_id FROM orders")                 # invalid SQL triggers repair
    second = plan_json(sql=CORRECT_SQL.replace("'paid'", "'refunded'"), rules=[changed])
    result, _ = run([first, second], local=LOCAL)
    assert any("changed the proposed rules while repairing" in w for w in result.warnings)


def test_repaired_plans_are_never_auto_approved() -> None:
    result, _ = run([plan_json(sql="SELECT customer_id FROM orders"), plan_json()])
    assert result.status == "READY_FOR_REVIEW"
    assert all(r.params is not None for r in result.rules)          # proposals only; execution needs /execute
