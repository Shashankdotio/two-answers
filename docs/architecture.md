# TwoAnswers — Architecture

## Shape

```text
Browser (Next.js)
  |  /api/* forwarded by the Next.js server (API_URL)
  v
FastAPI
  |  guard middleware: body size, read timeout, per-IP rate, concurrency
  +-- POST /api/v1/data/profile       profiling, no AI ----------+
  +-- POST /api/v1/analysis/plan      profile -> LLM -> checks --+--> isolated worker
  +-- POST /api/v1/analysis/execute   approved rules ------------+    (spawned process,
  +-- POST /api/v1/evaluations        manual rule ---------------+     DuckDB, limits)
  +-- GET  /api/v1/analysis/status, /example, GET /health
```

No database. Nothing about a request is stored; rate limits and the daily AI budget are in memory.

## The correctness boundary

1. The model receives a schema profile and the question, and proposes SQL and structured rules.
2. Deterministic checks validate both, send problems back for at most two repairs, and report any
   change between drafts.
3. **The user approves rules.** Nothing is approved or executed automatically.
4. The oracle computes the expected answer from the source tables and the approved rule parameters.
   It never reads the model's SQL to build that answer.
5. A verdict is `PASS` only if every approved rule passes. Precedence is
   `FAIL` > `ERROR` > `INCONCLUSIVE` > `PASS`; no rules means `INCONCLUSIVE`.

## Execution isolation

Every operation on uploaded data runs in a short-lived spawned process: CSV parsing, loading, SQL
validation, the query, the oracle and evidence. DuckDB has external access disabled before user SQL
runs, with memory and temp-disk limits. The worker has a wall-clock deadline and CPU, file-size,
open-file and core-dump limits, returns bounded JSON, and its job directory is deleted. An
address-space limit is opt-in on Linux only. Container memory limits remain the outer guard.

SQL must be one read-only `SELECT` using an allow-list of functions (`app/sql_validator.py`). Parsing
is one layer; the isolation above is the other.

## Backend modules (`apps/api/app`)

| Area | Modules |
|---|---|
| HTTP and limits | `main.py`, `analysis_routes.py`, `data_routes.py`, `protection.py` |
| Isolation | `isolation.py`, `dataset_loader.py` |
| SQL safety | `sql_validator.py` |
| Verification | `evaluation_engine.py`, `group_rules.py`, `analysis_engine.py` |
| Planning | `plan_workflow.py`, `plan_validation.py`, `plan_changes.py`, `prompts.py`, `profiling.py` |
| LLM providers | `llm/` (small provider interface; OpenAI-compatible adapter and a mock) |
| Data profile | `data_profile.py`, `data_models.py` |
| Contracts | `ai_models.py`, `evaluation_models.py` |

Two profiles exist on purpose: `profiling.py` builds what planning may send to a model;
`data_profile.py` describes data to its owner and never calls a model.

## Frontend (`apps/web/app`)

- `demo/` and `data/` are separate workspaces with separate state (`state/`).
- A shown result remembers the SQL, approvals, mapping and data it was computed from, and is marked
  out of date when any of them change.
- The frontend presents verdicts; it never computes one.

## API contract notes

Request and response types are the Pydantic models. `repair` on the plan response and `trace` on the
execute response are optional. `trace` lists only steps that happened and carries counts and codes,
not data.
