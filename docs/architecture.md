# TwoAnswers — System Architecture

**Version:** 1.0  
**Status:** Initial Development

## 1. Architecture Overview

TwoAnswers follows a modular client-server architecture.

The frontend provides the SQL testing workspace. The backend handles SQL validation, synthetic data generation, query execution, and assertion evaluation.

The initial architecture prioritizes simplicity, reproducibility, and safe execution.

## 2. Technology Stack

### Backend

| Technology | Purpose |
|---|---|
| Python | Core application logic |
| FastAPI | REST API |
| DuckDB | Isolated SQL execution |
| sqlglot | SQL parsing and inspection |
| Pydantic | Request and response validation |
| pytest | Automated testing |

### Frontend

| Technology | Purpose |
|---|---|
| Next.js | Web application |
| React | UI components |
| TypeScript | Type safety |
| Tailwind CSS | Styling |
| SQL editor library | SQL editing and syntax highlighting |

### Infrastructure

| Technology | Purpose |
|---|---|
| GitHub | Version control |
| Docker | Application packaging |
| GitHub Actions | CI and automated checks |
| Vercel | Potential frontend hosting |
| FastAPI-compatible hosting | Potential backend hosting |

Additional infrastructure will be introduced only when justified.

## 3. High-Level Architecture

```text
                  USER
                   |
                   v
          NEXT.JS FRONTEND
                   |
                   v
             FASTAPI API
                   |
                   v
          REQUEST VALIDATION
                   |
                   v
           SQL PARSER / CHECKS
                   |
                   v
          TEST CASE GENERATION
                   |
                   v
           SYNTHETIC FIXTURES
                   |
                   v
          ISOLATED DUCKDB DB
                   |
                   v
             SQL EXECUTION
                   |
                   v
          ASSERTION EVALUATION
                   |
                   v
           STRUCTURED RESULTS
                   |
                   v
          FRONTEND RESULTS VIEW
```

## 4. Backend Module Responsibilities

The backend should eventually be organized into independent modules.

Suggested structure:

```text
apps/api/
├── app/
│   ├── main.py
│   ├── schemas/
│   │   ├── requests.py
│   │   └── responses.py
│   ├── sql/
│   │   ├── parser.py
│   │   └── validator.py
│   ├── fixtures/
│   │   └── generators.py
│   ├── execution/
│   │   └── duckdb_runner.py
│   ├── assertions/
│   │   └── evaluator.py
│   └── services/
│       └── test_service.py
└── tests/
```

This is the intended direction, not a requirement to create every module immediately.

### SQL Parser and Validator

Responsibilities:

- Parse SQL statements.
- Identify supported SQL constructs.
- Reject unsupported or unsafe operations.
- Validate query structure before execution.

### Fixture Generator

Responsibilities:

- Create synthetic database records.
- Generate targeted edge cases.
- Produce deterministic datasets.
- Preserve test reproducibility.

### DuckDB Execution Engine

Responsibilities:

- Create an isolated database for each test run.
- Load the synthetic schema and data.
- Execute validated queries.
- Capture query outputs.
- Clean up resources.

### Assertion Engine

Responsibilities:

- Evaluate explicit business rules.
- Compare actual and expected behavior.
- Identify failed assertions.
- Return structured evidence.

### Test Service

Coordinates the overall execution workflow.

## 5. Frontend Responsibilities

The frontend should provide:

- SQL editor.
- Database schema explorer.
- Business rule input.
- Test execution controls.
- Test status indicators.
- Expected versus actual result comparison.
- Counterexample data viewer.
- Error and execution feedback.

The frontend must not independently determine whether a query is correct.

The backend is responsible for executing tests and evaluating assertions.

## 6. API Design Principles

The API should use consistent JSON request and response structures.

Conceptual request:

```json
{
  "schema": "CREATE TABLE ...",
  "sql": "SELECT ...",
  "business_rule": "Each order's revenue must be counted once."
}
```

Conceptual response:

```json
{
  "status": "FAIL",
  "assertions": [
    {
      "name": "revenue_counted_once",
      "passed": false,
      "expected": 150,
      "actual": 250
    }
  ],
  "evidence": [],
  "explanation": "An order was counted more than once."
}
```

These examples are illustrative. Final API contracts must be defined using Pydantic models and coordinated with the frontend developer.

HTTP success and application test status are separate concepts. For example, a successfully executed test that detects incorrect SQL can return HTTP 200 with application status FAIL.

## 7. Security and Isolation

SQL execution must be treated as an untrusted operation.

Requirements:

- Initially allow only a constrained read-only SQL subset.
- Parse and validate statements before execution.
- Use isolated temporary DuckDB databases.
- Apply execution timeouts and resource limits.
- Limit input sizes and returned rows.
- Never expose API keys to the frontend.
- Never execute arbitrary user SQL against production data.
- Clean up temporary resources after execution.

A SQL parser alone is not a complete security boundary.

## 8. AI Integration — Future Phase

LLM integration will be introduced only after deterministic testing works reliably.

Potential responsibilities:

- Suggest relevant SQL edge cases.
- Interpret user-provided business rules into candidate assertions.
- Suggest synthetic test data patterns.
- Explain detected failures.

LLM-generated assertions must be reviewed or grounded in explicit user-approved requirements.

The deterministic execution and assertion engine remains responsible for validating outcomes.

## 9. Architectural Principles

1. Keep modules independent and testable.
2. Prefer deterministic behavior wherever possible.
3. Preserve reproducibility through recorded inputs and seeds.
4. Avoid unnecessary infrastructure.
5. Keep correctness claims limited to executed tests.
6. Maintain a clear separation between AI suggestions and authoritative assertions.
7. Document significant architectural decisions.