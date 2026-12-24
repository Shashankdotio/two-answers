# Shared Work Queue

Update this file when claiming, completing, or handing off a task. Use agent names exactly as they appear in your editor.

## Rules

- Claim a task before starting.
- Do not work on a task marked `IN PROGRESS` by another agent.
- Keep tasks small and define acceptance criteria.
- Record changed files and test results when completing a task.
- If blocked, record the blocker rather than silently changing scope.

## Initial tasks

| ID | Task | Owner | Status | Files / notes |
|---|---|---|---|---|
| T001 | Inspect API scaffold, run health endpoint and pytest, report setup gaps | Codex | OPEN | `apps/api/` |
| T002 | Design first deterministic join-fan-out test case: schema, seeded data, explicit assertion, expected output | Claude Code | OPEN | `examples/`, `docs/` |
| T003 | Inspect frontend placeholder and propose first demo-screen layout and API needs; do not implement backend | GitHub Copilot | OPEN | `apps/web/`, proposal in `docs/` |
| T004 | Implement deterministic join-fan-out case and structured API result | GitHub Copilot | DONE | `apps/api/app/join_fanout.py`, `apps/api/app/main.py`, `apps/api/tests/test_join_fanout.py`, `README.md`; `cd apps/api && python3 -m pytest -q` (3 passed). The referenced PRD/architecture/evaluation docs are absent in this checkout; implementation stayed API-scoped and left T002's design deliverable untouched. |

## Completed work

_No tasks completed yet._
