"""The repair record says what the model changed between drafts. It changes nothing."""

from test_grouping_key_outputs import CORRECT, MISSING, answer, plan


def test_a_plan_accepted_first_time_has_no_repair_record() -> None:
    result, _ = plan(answer(CORRECT))
    assert result.repair is None


def test_repair_lists_the_reason_and_the_sql_change_only() -> None:
    result, _ = plan(answer(MISSING), answer(CORRECT))
    assert result.repair.rounds == 1 and result.repair.compared
    assert any("Add `c.customer_id`" in reason for reason in result.repair.reasons)
    assert [(c.area, c.kind) for c in result.repair.changes] == [("sql", "changed")]
    assert result.repair.changes[0].before == MISSING and result.repair.changes[0].after == CORRECT


def test_a_changed_rule_and_assumption_are_shown_before_and_after() -> None:
    import json

    second = json.loads(answer(CORRECT, filters=[{"table": "orders", "column": "status", "op": "!=", "value": "Cancelled", "values": []}]))
    second["assumptions"] = ["Cancelled orders are excluded."]
    result, _ = plan(answer(MISSING), json.dumps(second))
    rule_change = next(c for c in result.repair.changes if c.area == "rule")
    assert "= 'Completed'" in rule_change.before and "!= 'Cancelled'" in rule_change.after
    assert [(c.kind, c.after) for c in result.repair.changes if c.area == "assumption"] == [("added", "Cancelled orders are excluded.")]
    assert result.rules[0].params.filters[0].value == "Cancelled"      # reported, never reverted


def test_an_unreadable_first_answer_is_reported_without_inventing_a_comparison() -> None:
    result, _ = plan("not json", answer(CORRECT))
    assert result.repair.rounds == 1 and not result.repair.compared and result.repair.changes == []
    assert "did not match the required format" in result.repair.reasons[0]
