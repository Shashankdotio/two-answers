# TwoAnswers — Product Requirements (working draft)

## 1. Product summary

TwoAnswers helps developers and analysts test AI-generated SQL against explicit business rules. It creates small, targeted datasets that exercise edge cases, runs the query in an isolated SQL engine, and shows the evidence behind each result.

## 2. Problem

A SQL query can parse and execute successfully while violating the intended business meaning. Examples include duplicated aggregates caused by joins, incorrect treatment of NULL values, date-boundary mistakes, and incorrect assumptions about row uniqueness.

A natural-language prompt alone is not always a reliable correctness oracle. TwoAnswers therefore requires an explicit rule, invariant, trusted expected result, or human-approved test expectation before it reports a correctness failure.

## 3. Target user

- Developers building text-to-SQL applications.
- Data analysts reviewing AI-generated SQL.
- Small teams that need to inspect SQL behavior before using it in a report or workflow.

## 4. Initial workflow

1. User provides a schema (or chooses a built-in example).
2. User provides a SQL query.
3. User selects or writes a business rule / expected behavior.
4. System proposes a targeted test case and explains why it matters.
5. System creates a tiny synthetic dataset.
6. System executes the query in isolated DuckDB.
7. System evaluates an explicit assertion.
8. UI displays PASS / FAIL / INCONCLUSIVE, the test data, SQL output, expected behavior, and explanation.

## 5. MVP scope

### P0
- One built-in demo schema.
- SQL input and schema display.
- A small set of deterministic test patterns: join fan-out / duplicated aggregation, NULL handling, date boundaries, and duplicate rows.
- Explicit, user-visible assertions for each test.
- DuckDB execution in an isolated temporary database.
- Evidence view: generated rows, executed SQL, actual output, expected property, and result.
- Unit tests and a reproducible demo.

### P1
- User-provided schema and SQL.
- LLM-assisted suggestion of relevant test cases, with user approval.
- Multiple test runs and saved run metadata.
- Query comparison / interpretation exploration as a separate mode.

### Out of scope for MVP
- Universal proof of SQL correctness.
- Automatic understanding of every business definition.
- Production database connections.
- Arbitrary multi-dialect SQL support.
- Autonomous agents or multi-agent orchestration.
- User accounts, teams, billing, and enterprise integrations.

## 6. Result semantics

- **PASS:** the query satisfied all assertions in the executed test suite.
- **FAIL:** at least one explicit assertion was violated; show the smallest available counterexample.
- **INCONCLUSIVE:** no defensible assertion or oracle could be established, or the tested cases do not cover the relevant behavior.
- **ERROR:** parsing, validation, setup, or execution failed.

Never present PASS as universal correctness.

## 7. MVP success criteria

- A new user can complete the built-in demo without an account.
- At least one seeded SQL bug is reliably caught by a deterministic test.
- Every failure is reproducible from saved inputs and seed.
- A reviewer can inspect the fixture, query output, assertion, and reason for the result.
- The team has a small manually audited evaluation set and reports limitations honestly.

## 8. Open questions

- Which SQL dialect will the MVP explicitly support? Initial proposal: DuckDB SQL.
- What is the canonical input format for business rules: plain language converted to reviewed assertions, or structured assertions only?
- Which test patterns are reliable enough to include in the first demo?
- How will user-provided schema and SQL be size-limited and validated?
