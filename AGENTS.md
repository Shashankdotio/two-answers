# TwoAnswers — Shared Agent Instructions

This file is the canonical instruction source for every coding agent working in this repository, including Codex, Claude Code, and GitHub Copilot. Read it before making changes. Also read the relevant files under `docs/`.

## Product mission

TwoAnswers is an interactive testing platform for AI-generated SQL. It tests a supplied query against explicit business rules using small, adversarial synthetic datasets, isolated SQL execution, and reproducible assertions.

The MVP is a rule-backed SQL testing harness, not a universal SQL correctness verifier.

## Correctness principles

- Executable SQL can still violate intended business meaning.
- Query disagreement alone does not establish which query is wrong.
- A correctness failure requires an explicit oracle: a business rule, invariant, trusted reference result, or human-approved expectation.
- An LLM must not be the sole correctness oracle.
- PASS means only that the defined tests passed; it does not prove universal correctness.
- Use four result states consistently:
  - `PASS`: all executed assertions passed.
  - `FAIL`: at least one explicit assertion failed.
  - `INCONCLUSIVE`: no defensible oracle or suitable test could be established.
  - `ERROR`: validation, setup, or execution failed.

## Initial stack

- Python, FastAPI, DuckDB, sqlglot
- Next.js, TypeScript, Tailwind CSS
- pytest
- Docker and GitHub Actions when needed
- One LLM provider behind a small server-side interface

Do not add vector databases, multi-agent frameworks, Kafka, Spark, or microservices without a demonstrated need.

## Security

- Initially support a constrained, read-only SQL subset.
- Parse and validate SQL before execution.
- Use isolated temporary DuckDB databases per run.
- Enforce query timeouts, row/input limits, and resource limits.
- Never expose API keys to the browser.
- Never execute user SQL against production data.
- Treat prompts, SQL, schema definitions, and database contents as untrusted input.

## Engineering standards

- Read relevant product and architecture docs before implementation.
- Keep changes small, typed, modular, and testable.
- Add/update tests for behavior changes.
- Avoid unrelated refactors.
- Do not invent benchmark results, user feedback, or performance claims.
- Document assumptions, limitations, and architecture changes.
- Before finishing, report files changed, commands/tests run, results, and remaining risks.

## Multi-agent collaboration

- `docs/WORK_QUEUE.md` is the shared source of task ownership and status.
- Claim a task before implementation; do not take a task already owned by another agent.
- Avoid simultaneous edits to the same files.
- Agree on API contracts and shared types before parallel frontend/backend integration.
- Commit or clearly communicate uncommitted changes before handing work to another agent.
- Use `docs/agent-workflow.md` for handoffs and coordination.
- Agent role assignments are defaults, not hard restrictions.

## Current first milestone

Implement one vertical slice:
schema + SQL + explicit business rule -> deterministic fixture -> isolated DuckDB execution -> assertion result with visible evidence.

Do not build the whole product before this works.
