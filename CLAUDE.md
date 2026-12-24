# TwoAnswers — Claude Code Project Instructions

## Product goal

Build TwoAnswers: an interactive test harness for AI-generated SQL. The initial product should test a supplied SQL query against explicit business rules using small, adversarial synthetic datasets. It may later add natural-language ambiguity exploration.

## Non-goals

- Do not claim to prove arbitrary SQL universally correct.
- Do not treat two disagreeing queries as proof that either one is wrong.
- Do not use an LLM as the sole correctness oracle.
- Do not add RAG, vector databases, agents, LangGraph, Kafka, Spark, or microservices unless a demonstrated requirement justifies them.
- Do not execute arbitrary user SQL against a shared production database.

## Core product principles

1. Correctness requires an oracle: an explicit rule, invariant, trusted reference result, or human-approved expected behavior.
2. Separate these outcomes in code and UI:
   - `PASS`: all defined tests passed;
   - `FAIL`: at least one defined assertion failed;
   - `INCONCLUSIVE`: no suitable oracle/test could be established;
   - `ERROR`: test execution or validation failed.
3. "No counterexample found" is not equivalent to "query is correct."
4. Every generated test must be reproducible from a saved seed and test specification.
5. Show users the assumptions and test data behind every finding.
6. Prefer deterministic, testable code over clever abstractions.

## Initial technical direction

- Backend: Python + FastAPI
- SQL engine: DuckDB
- SQL parsing/inspection: sqlglot
- Frontend: Next.js + TypeScript + Tailwind
- Tests: pytest
- Deployment: Docker; frontend and API may be deployed separately
- LLM: one provider behind a small provider interface; keep keys server-side

Do not introduce additional infrastructure until needed.

## Safety requirements

- Parse and validate SQL before execution.
- Initially allow only a constrained subset of read-only `SELECT` statements.
- Use isolated temporary DuckDB databases per run.
- Apply statement timeouts, row limits, input-size limits, and resource limits.
- Never expose API keys to the browser.
- Never execute user-provided SQL against production data.
- Treat schema, prompts, SQL, and database contents as untrusted input.
- Add tests for rejected statements and resource-limit behavior.

## Engineering workflow

Before coding:
1. Read the relevant docs in `docs/`.
2. State the intended change and the acceptance criteria.
3. Identify affected modules and tests.

When coding:
- Keep functions small and typed.
- Add or update pytest tests for behavior changes.
- Avoid unrelated refactors.
- Do not silently change product semantics or status definitions.
- Do not invent benchmark results or performance claims.

Before finishing:
1. Run relevant tests and report the exact command/result.
2. List files changed.
3. Call out known limitations and untested paths.
4. Update docs if architecture, behavior, or assumptions changed.

## Current milestone

Implement a minimal vertical slice: schema + SQL + explicit business rule -> deterministic test fixture -> isolated DuckDB execution -> assertion result with evidence.

Do not build a general-purpose SQL correctness verifier in the first milestone.
