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
| T005 | Fix custom-data AI plan SQL extraction and malformed SQL handling | Codex | DONE | `apps/api/app/ai_models.py`, `apps/api/app/plan_workflow.py`, `apps/api/app/plan_validation.py`, `apps/api/app/prompts.py`, `apps/api/app/sql_validator.py`, `apps/api/tests/test_plan_reliability.py`, `apps/api/tests/test_analysis_api.py`; focused planner/API tests: 124 passed. Full backend: 442 passed, 2 skipped, 5 unrelated localhost socket-binding failures due sandbox permissions. Frontend `npm run build`: passed. |
| T006 | Implement multi-table deterministic verification and review contracts | Codex | DONE | Added `multi_table_aggregate` contracts, bounded join/cardinality validation, independent joined-table DuckDB oracle, planner/API/frontend type support, and `apps/api/tests/test_multi_table_rules.py` coverage including the Completed/line_total query shape. Full backend: 452 passed, 2 skipped, 5 unrelated localhost socket-binding failures due sandbox permissions. Frontend `npm run build`: passed. |
| T007 | Fix multi-table categorical filter validation and case-sensitive source matching | Codex | DONE | Extended local-value and SQL-literal validation to qualified multi-table filters with alias resolution; case-only mismatches now block review and suggest the exact source value without rewriting. Focused tests: 95 passed. Full backend: 454 passed, 2 skipped, 5 unrelated localhost socket-binding failures due sandbox permissions. Frontend `npm run build`: passed. |
| T008 | UI redesign stage 1: design tokens, light/dark themes, app shell, separate Demo and My data workspaces | Claude Code | IN REVIEW | `apps/web/` only; no API or backend changes. Relationship diagram, verification trace and history are later stages. |
| T009 | UI modernization brief, stage 1: visual foundation, landing page, workspace shell | Claude Code | IN REVIEW | `apps/web/` only; no API or backend changes. Stages 2-5 (data workspace, planning, results, trace and history) wait for review. |
| T010 | UI stage 2: AI-free `POST /api/v1/data/profile`, column profiles, previews, relationship diagram, data-quality warnings | Claude Code | IN REVIEW | `apps/api/app/data_*.py`, guard route, `apps/web/`. Verification engine unchanged. Stage 3 waits for review. |
| T011 | UI stage 3: question composer, typed planning errors, plan review sections, repair changes; profiler ambiguity and blank-key fixes | Claude Code | IN REVIEW | Additive `repair` field on the plan response. Verification engine unchanged. Stage 4 waits for review. |
| T012 | UI stage 4: verification report, mismatch table, stale-result tracking, optional server trace | Claude Code | IN REVIEW | Additive `trace` on `/api/v1/analysis/execute`. Oracle, validation and verdict logic unchanged. Stage 5 waits for review. |
| T013 | Stage 5: responsive and accessibility fixes, session-only history, recovery screens, README | Claude Code | IN REVIEW | Frontend and docs only. Next: release-readiness review. |
| T014 | Release preparation: env template, proxy body limit, pinned ranges, docs, screenshots, deployment safeguards | Claude Code | IN REVIEW | See `docs/deployment.md` checklist. |
| T015 | Final UI polish: brand palette, landing backdrop, demo tour, visible Ask AI / Manual rule choice, provider quota message | Claude Code | IN REVIEW | `apps/web/` only; no API, engine or configuration changes. |

## Completed work

_No tasks completed yet._
