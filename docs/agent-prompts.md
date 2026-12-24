# Agent task prompts

Use these prompts after assigning the corresponding task in `WORK_QUEUE.md`.

## Codex — T001: backend scaffold verification

Read `AGENTS.md`, `docs/PRD.md`, and `docs/architecture.md`. Inspect the existing API scaffold. Run the FastAPI health endpoint and pytest. Report exact commands, results, setup gaps, and a proposed backend module structure. Do not implement product features yet. Update `WORK_QUEUE.md` with your findings.

## Claude Code — T002: first test-case design

Read `AGENTS.md`, `docs/PRD.md`, `docs/architecture.md`, and `docs/evaluation-plan.md`. Design one deterministic join-fan-out test case. Include schema, fixture rows, deliberately faulty SQL, explicit business rule, expected result, actual faulty result, and a clear assertion. Explain why the assertion is a legitimate oracle. Do not implement the execution engine. Save the proposal under `examples/` or `docs/` and update `WORK_QUEUE.md`.

## GitHub Copilot — T003: frontend discovery

Read `AGENTS.md`, `docs/PRD.md`, and `docs/architecture.md`. Inspect `apps/web/`. Propose the first demo screen and the API request/response data it needs. Do not implement backend code or invent API endpoints as if already agreed. Save the proposal in `docs/` and update `WORK_QUEUE.md`.
