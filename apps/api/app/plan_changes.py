"""What a repair round changed, computed from the two validated drafts. Display only."""

import json

from app.ai_models import PlanChange, PlanResponse, RepairRecord

MAX_CHANGES = 30


def _squash(text: str | None) -> str:
    return " ".join((text or "").split())


def _params(rule) -> dict:
    data = rule.params.model_dump(mode="json") if rule.params else {}
    return {k: v for k, v in data.items() if k not in ("id", "rationale")}


def _show(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value)


def plan_changes(first: PlanResponse, last: PlanResponse) -> list[PlanChange]:
    changes: list[PlanChange] = []
    if _squash(first.interpretation) != _squash(last.interpretation):
        changes.append(PlanChange(area="interpretation", kind="changed", before=first.interpretation, after=last.interpretation))
    before, after = [_squash(a) for a in first.assumptions], [_squash(a) for a in last.assumptions]
    changes += [PlanChange(area="assumption", kind="removed", before=a) for a in before if a not in after]
    changes += [PlanChange(area="assumption", kind="added", after=a) for a in after if a not in before]
    if _squash(first.sql) != _squash(last.sql):
        changes.append(PlanChange(area="sql", kind="changed", before=first.sql, after=last.sql))
    for index in range(max(len(first.rules), len(last.rules))):
        old = first.rules[index] if index < len(first.rules) else None
        new = last.rules[index] if index < len(last.rules) else None
        label = f"Rule {index + 1}"
        if old is None:
            changes.append(PlanChange(area="rule", kind="added", label=label, after=new.rendered_text))
        elif new is None:
            changes.append(PlanChange(area="rule", kind="removed", label=label, before=old.rendered_text))
        elif old.rendered_text != new.rendered_text:
            changes.append(PlanChange(area="rule", kind="changed", label=label, before=old.rendered_text, after=new.rendered_text))
        else:   # same sentence, different parameters: show exactly which
            a, b = _params(old), _params(new)
            changes += [PlanChange(area="rule", kind="changed", label=f"{label}: {key}", before=_show(a.get(key)), after=_show(b.get(key)))
                        for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)]
    return changes[:MAX_CHANGES]


def repair_record(rounds: int, first: PlanResponse | None, reasons: list[str], last: PlanResponse) -> RepairRecord:
    if first is None:
        return RepairRecord(rounds=rounds, reasons=reasons[:6], compared=False)
    return RepairRecord(rounds=rounds, reasons=reasons[:6], changes=plan_changes(first, last))
