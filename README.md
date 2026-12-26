# TwoAnswers

**Your SQL runs. But is it right?**

TwoAnswers checks SQL against business rules you approve. It computes the expected answer itself,
from your source tables, and compares it with what the query returns. A language model can *propose*
SQL and rules, but it never decides the verdict.

![The demo catching a join that double-counts revenue](docs/screenshots/demo-fail.png)

| Verdict | Meaning |
|---|---|
| `PASS` | Every approved check matched the independently computed answer. |
| `FAIL` | At least one approved check was violated; evidence shows where. |
| `INCONCLUSIVE` | No defensible way to decide. Never counted as a pass. |
| `ERROR` | Validation, setup or execution did not complete. |

A `PASS` means the SQL matches the rules you approved. It is not proof that the rules capture what
you meant, or that the query is correct on other data.

**Status:** runs locally. It is not deployed and not yet hardened for public use.

## Quick start

Needs **Python 3.13 or later** (tested on 3.13 and 3.15) and **Node.js 20 or later** (tested on 25).

```bash
# terminal 1: API on http://localhost:8000
cd apps/api
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn app.main:app --reload

# terminal 2: web app on http://localhost:3000
cd apps/web
npm ci
npm run dev
```

Open <http://localhost:3000> and choose **Explore with a demo**. No API key is needed.

### Turning on AI planning (bring your own key)

```bash
cp .env.example apps/api/.env      # then set LLM_API_KEY in apps/api/.env
cd apps/api
python3 -m app.llm_check --full    # verifies provider, model and structured output
python -m uvicorn app.main:app --reload --env-file .env
```

The default is Groq with `qwen/qwen3.8-27b`. Any OpenAI-compatible provider can be configured; see
[docs/llm-providers.md](docs/llm-providers.md). Keep comments in `.env` on their own lines.

## Demo walkthrough

1. **Explore with a demo**, tick the rule, **Run verification**: `PASS`.
2. **Try a common mistake**, then run again: a join repeats each order once per item, so the query
   returns 980 where 500 is expected, and the verdict is `FAIL`.
3. Open **Relationships and data quality** to see how the tables link.

In **My data**, upload your own CSV files. They are profiled without AI (types, key candidates,
relationships, data-quality warnings), and you can either ask a question or test your own SQL against
a manual rule. Runs are listed under **History**, held in the tab's memory only.

![Suggested relationships, checked against the data](docs/screenshots/relationships.png)

## What can be verified

- `group_aggregate`: `sum`, `count` or `count_distinct` of one column per 1-2 group columns of one
  table, with up to 5 AND-ed filters.
- `multi_table_aggregate`: the same across 2-3 tables joined by direct inner equalities. Each join
  declares a cardinality, which is checked against the data.
- `sum_once_per_entity` (manual rule): each entity's amount counted exactly once.

Not supported, and reported as `INCONCLUSIVE`: averages, min/max, medians, ranking, percentages,
`HAVING`, window functions, date bucketing, computed measures such as `price * quantity`, outer
joins and zero-filled groups.

## Privacy

- **Sent to the AI provider** (planning only): your question, table and column names, types, counts
  and numeric ranges. Example text values are sent only if you tick the box. Full rows never are.
- **Sent to your own API**: the CSV files, processed in an isolated worker and not kept.
- **Kept in the browser**: nothing on disk except your sidebar preference and whether the demo tour was shown.

## Tests

```bash
cd apps/api && python3 -m pytest           # backend
cd apps/web && npx playwright install chromium && npm run test:e2e
```

Browser tests mock every API call, so they need no key and no backend. To use an installed Chromium
browser instead of downloading one, set `E2E_BROWSER` to its path.

## Production build

```bash
cd apps/web && API_URL=https://your-api.example npm run build && npm start
```

`API_URL` is read at **build** time. Before exposing an instance, read
[docs/deployment.md](docs/deployment.md): there is no authentication, and rate limits are per process.

## Repository layout

```text
apps/api/    FastAPI, DuckDB, SQLGlot: validation, isolated execution, oracles, AI planning
apps/web/    Next.js, TypeScript, Tailwind: the two workspaces, plus browser tests in e2e/
docs/        architecture, deployment, providers, product and planning notes
```

- [Architecture](docs/architecture.md)
- [Deployment status and checklist](docs/deployment.md)
- [LLM providers](docs/llm-providers.md)
- [Product requirements](docs/PRD.md) and [evaluation plan](docs/evaluation-plan.md)

Coding agents: read [AGENTS.md](AGENTS.md) first and record tasks in
[docs/WORK_QUEUE.md](docs/WORK_QUEUE.md).

The bundled Inter font is under the SIL Open Font License
([apps/web/app/fonts/Inter-LICENSE.txt](apps/web/app/fonts/Inter-LICENSE.txt)).
