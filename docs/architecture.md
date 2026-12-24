# Architecture (initial)

## High-level flow

```text
Next.js UI
   |
   v
FastAPI request validation
   |
   +--> SQL parse / allowlist validation (sqlglot)
   |
   +--> Test specification validation
   |
   v
Fixture builder
   |
   v
Isolated temporary DuckDB database
   |
   v
Query execution + assertion evaluator
   |
   v
Structured result + evidence
   |
   v
Next.js results view
```

## Core backend modules (suggested)

```text
apps/api/app/
├── main.py
├── schemas/          # Pydantic request/response models
├── sql/              # Parsing and read-only validation
├── fixtures/         # Deterministic synthetic data builders
├── execution/        # Isolated DuckDB execution
├── assertions/       # Explicit expected-behavior checks
└── services/         # Orchestration
```

## Important design boundary

The LLM may suggest test ideas or translate user-approved requirements into candidate assertions. It must not silently define ground truth. A test becomes authoritative only after it is derived from an explicit structured rule, trusted reference, or user approval.

## Result payload (conceptual)

```json
{
  "status": "FAIL",
  "test_id": "join_fanout_001",
  "assumption": "Each order may contain multiple order_items; order-level revenue is counted once.",
  "fixture": {},
  "query_output": [],
  "assertion": "Total revenue equals the sum of distinct order totals.",
  "evidence": "The join duplicated an order-level amount across its item rows."
}
```
