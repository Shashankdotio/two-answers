<div align="center">

# TwoAnswers

**Your SQL runs. But is it right?**

TwoAnswers checks whether a query's results follow the business rules you meant them to follow.

[**Live demo**](https://two-answers.vercel.app) &nbsp;·&nbsp; [How it works](#how-it-works) &nbsp;·&nbsp; [Business uses](#where-a-business-would-use-it) &nbsp;·&nbsp; [Run it locally](#run-it-locally)

[![License: MIT](https://img.shields.io/badge/license-MIT-253745?style=flat-square)](LICENSE)
![Python 3.13+](https://img.shields.io/badge/Python-3.13+-253745?style=flat-square&logo=python&logoColor=9BA8AB)
![FastAPI](https://img.shields.io/badge/FastAPI-253745?style=flat-square&logo=fastapi&logoColor=9BA8AB)
![DuckDB](https://img.shields.io/badge/DuckDB-253745?style=flat-square&logo=duckdb&logoColor=9BA8AB)
![Next.js 15](https://img.shields.io/badge/Next.js-15-253745?style=flat-square&logo=nextdotjs&logoColor=9BA8AB)

<br>

<a href="https://two-answers.vercel.app"><img src="docs/images/landing.webp" alt="TwoAnswers home page. A query reports 980 in paid revenue, the independent answer is 500, and the verdict is FAIL." width="100%"></a>

</div>

<br>

## What it is

Someone asks for revenue by customer. You write a query, it runs, and a number comes back. Nothing about that tells you the number is correct.

TwoAnswers gives you a second answer to compare it with. You say what the result *should* mean, for example "add up paid orders for each customer". TwoAnswers works that out separately, straight from your original tables, and puts the two answers side by side. If they disagree, it shows you where and by how much.

## The problem

Wrong SQL rarely looks wrong. It returns tidy rows and plausible totals.

Say Ada placed two paid orders, for 120 and 80. She has spent **200**. The first order contains three items. Join the orders to their items, add up the order totals, and the first order is counted three times. The query now says **440**. There is no error message.

| What goes wrong | What you see |
|---|---|
| A join repeats rows | Revenue is too high |
| A filter keeps or drops the wrong records | Refunded orders are counted, or real ones vanish |
| Rows are grouped the wrong way | A customer is missing, or appears twice |

**It is for** analysts checking their own work, data engineers changing a query others rely on, teams that report on numbers they did not calculate, and anyone using SQL that an AI model wrote.

**What makes it different**

- **The second answer is independent.** It is calculated from your tables and the rule. It is never derived from the query being tested.
- **You decide what "correct" means.** Nothing is checked against a rule you have not accepted.
- **It says when it cannot tell.** A rule it can't check is reported as inconclusive, never as a pass.

## How it works

```mermaid
flowchart LR
    T[(Your tables)] --> Q[Run the SQL]
    S[SQL query] --> Q
    T --> E[Calculate the<br/>expected answer]
    R[Approved rule] --> E
    Q --> A1[Query's answer]
    E --> A2[Independent answer]
    A1 --> C{Compare}
    A2 --> C
    C --> V[Verdict<br/>and evidence]
```

The [demo](https://two-answers.vercel.app/demo) walks through this in about a minute, with sample data and no sign-up.

### 1. Add your data

Upload CSV files; each becomes a table. TwoAnswers profiles them without using AI: column types, missing values, possible keys, duplicates, and how the tables appear to link. Links that were confirmed against your rows are marked separately from ones that are only a guess.

<img src="docs/images/data-profile.webp" alt="Three uploaded tables with a relationship diagram. Both relationships are marked as checked against the data." width="100%">

### 2. Ask a question, or set the rule yourself

- **Ask AI:** describe what you want to know. An AI model drafts the SQL and the business rules.
- **Manual rule:** bring your own SQL and define the rule. No AI is involved, so it keeps working when AI planning is unavailable. It currently covers one kind of rule: each record's amount must be counted exactly once.

<img src="docs/images/ask-or-manual.webp" alt="Two options side by side, Ask AI and Manual rule, above a question box." width="100%">

### 3. Review the plan and approve it

An AI plan states how your question was understood, what was assumed, the SQL, and the rules in plain language. Edit the SQL if you like, then approve the rules you agree with. The query does not run before that.

<table>
<tr>
<td width="50%"><img src="docs/images/plan-review.webp" alt="The plan: how the question was interpreted, the assumptions made, and what is ready for review."></td>
<td width="50%"><img src="docs/images/sql-and-rules.webp" alt="The proposed SQL above an approved business rule, with the Run verification button enabled."></td>
</tr>
</table>

### 4. Run it and read the evidence

The query runs, the expected answer is calculated separately, and the two are compared group by group.

<img src="docs/images/verification-result.webp" alt="A query with a join that double-counts orders. The verdict is FAIL: expected 500, query returned 980, with the difference listed for each customer." width="100%">

### AI proposes. It does not decide.

| | AI planning (optional) | Verification engine |
|---|---|---|
| **Does** | Interprets the question, drafts SQL and rules | Calculates the expected answer and compares |
| **Sees** | Your question, table and column names, types, counts, numeric ranges | Your tables, the SQL and the approved rules |
| **Repeatable** | Not guaranteed | Yes: the same input gives the same verdict, unless it times out |
| **Decides the verdict** | Never | Always |

## Reading the result

| Verdict | Meaning |
|---|---|
| **PASS** | The query matched the independent answer for every approved rule. |
| **FAIL** | At least one approved rule was broken. The evidence shows where. |
| **INCONCLUSIVE** | There was no sound way to decide, for example because the rule is unsupported or ambiguous. Never counted as a pass. |
| **ERROR** | Something did not complete, such as invalid SQL or a timeout. |

<table>
<tr>
<td width="50%"><img src="docs/images/result-pass.webp" alt="PASS: expected 500, query returned 500, with the details of what was checked."></td>
<td width="50%"><img src="docs/images/result-fail.webp" alt="FAIL: expected 500, query returned 980, with each customer's difference."></td>
</tr>
</table>

A PASS means the SQL matches the rules you approved, on the data you supplied. It cannot tell you whether those rules are the right ones for your business.

## Where a business would use it

| Use | What TwoAnswers checks today |
|---|---|
| **Revenue reconciliation** | Totals per customer, region or product against the source records |
| **Financial and operational reports** | The sums and counts behind a reported figure, with the filters that define it |
| **Join fan-out** | Totals inflated because a join repeated rows |
| **Duplicate or missing records** | Repeated keys and rows, blank values and unmatched links in the data; missing, repeated or unexpected groups in the result |
| **Data pipeline changes** | A query's logic on a sample extract, before the change ships |
| **Analytics quality assurance** | A review step for SQL written by people or by AI |

### Fitting it into an existing process

The web app is a client of an HTTP API that you can host yourself. A script or CI job can send a query, its rules and a CSV extract, then act on the verdict:

```bash
curl -s http://localhost:8000/api/v1/analysis/execute \
  -H "Content-Type: application/json" \
  -d @check.json | jq -e '.status == "PASS"'      # non-zero exit unless it passes
```

<details>
<summary><strong>check.json</strong>, and what comes back</summary>

<br>

This query forgot to exclude refunds:

```json
{
  "sql": "SELECT customer_id, SUM(total) AS revenue FROM orders GROUP BY customer_id",
  "rules": [{
    "id": "paid_revenue",
    "type": "group_aggregate",
    "source_table": "orders",
    "group_by": ["customer_id"],
    "aggregation": "sum",
    "measure": "total",
    "filters": [{ "column": "status", "op": "=", "value": "paid" }],
    "result_group_columns": ["customer_id"],
    "result_measure": "revenue"
  }],
  "tables": [{
    "name": "orders",
    "csv": "order_id,customer_id,status,total\n101,1,paid,120\n102,1,refunded,50\n103,2,paid,200\n"
  }]
}
```

The response has `"status": "FAIL"`, with evidence that customer 1 should be 120 and the query returned 170.

</details>

When you call the API directly, every rule you send is treated as approved, so agreeing on the rules is up to your own process.

**Not included today.** A production integration would need to add these around the API:

- Connections to a warehouse or database. Data currently arrives as CSV.
- Scheduling, alerts and stored results.
- User accounts and access control.
- Datasets beyond the [current limits](#limitations).

## Architecture

```mermaid
flowchart LR
    B[Browser] --> W[Next.js web app]
    W -->|/api| F[FastAPI]
    F -->|planning only| L[AI provider]
    F --> P
    subgraph P[Isolated worker, one per job]
        D[(DuckDB)] --- V[Validation, query,<br/>expected answer, evidence]
    end
```

| Layer | Technology |
|---|---|
| Web app | Next.js 15, React, TypeScript, Tailwind CSS, CodeMirror |
| API | Python, FastAPI, Pydantic |
| SQL | DuckDB for execution, SQLGlot for validation |
| AI planning | Any OpenAI-compatible provider; Groq by default |
| Tests | pytest, Playwright, axe |

There is no database. Each job runs in its own short-lived process and its files are deleted afterwards.

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/data/profile` | Profile tables, without AI |
| `POST /api/v1/analysis/plan` | Draft SQL and rules with AI; runs nothing |
| `POST /api/v1/analysis/execute` | Verify SQL against approved rules |
| `POST /api/v1/evaluations` | Verify SQL against one manual rule |

```text
apps/api/    FastAPI service: validation, isolated execution, verification, AI planning
apps/web/    Next.js app, with browser tests in e2e/
docs/        Architecture, hosting and provider notes
```

More detail: [architecture](docs/architecture.md), [AI providers](docs/llm-providers.md).

## Run it locally

You need **Python 3.13+** and **Node.js 20+**. No API key is required for the demo, data profiling or manual rules.

```bash
git clone https://github.com/Shashankdotio/two-answers.git
cd two-answers
```

**Terminal 1**, the API on port 8000:

```bash
cd apps/api
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

**Terminal 2**, the web app on port 3000:

```bash
cd apps/web
npm ci
npm run dev
```

Open <http://localhost:3000>. Interactive API documentation is at <http://localhost:8000/docs>.

### Turning on AI planning (bring your own key)

From the repository root:

```bash
cp .env.example apps/api/.env       # then set LLM_API_KEY in apps/api/.env
cd apps/api && source .venv/bin/activate
python -m app.llm_check --full      # tests your key and model with small real requests
python -m uvicorn app.main:app --reload --env-file .env
```

## Configuration

Nothing here is needed to get started. [`.env.example`](.env.example) lists every setting.

| Variable | Purpose | Default |
|---|---|---|
| `LLM_PROVIDER` | `groq`, `openai`, `openrouter`, `gemini`, `ollama` or `openai_compatible` | unset (AI off) |
| `LLM_MODEL` | Model name, as the provider spells it | unset |
| `LLM_API_KEY` | Your provider key, kept on the server | unset |
| `TWOANSWERS_AI_DAILY_CALLS` | Daily cap on AI calls | `200` |
| `TWOANSWERS_QUERY_TIMEOUT_SECONDS` | Time limit for one verification | `10` |
| `TWOANSWERS_DISABLE_API_DOCS` | Hide the API docs on a public server | `false` |
| `API_URL` | Where the web app finds the API; read when it is built | `http://localhost:8000` |

Groq is the provider used on the live site. The others have presets but have not been verified against the live services; run `llm_check` first.

## Security and privacy

- **Queries are read-only.** One `SELECT` statement, using an allow-list of functions and only the tables you supplied. File and network access are switched off before it runs.
- **Jobs are isolated.** Each has its own process, with limits on time, memory, disk and output.
- **Data is not kept.** Uploaded tables are processed and discarded. History lives in the browser tab and disappears when you reload.
- **AI sees a description, not your rows.** Table and column names, types, counts and numeric ranges are sent with your question. A few example text values are sent only if you tick the box.

The live site is a public demonstration without user accounts. **Do not upload sensitive or confidential data to it.**

## Design principles & operating boundaries

TwoAnswers prioritizes **trustworthy verification over broad but potentially misleading coverage.**

- **Focused verification:** The current rule engine supports sums, row counts and distinct counts, including grouped checks across joined tables. We deliberately keep the supported scope explicit so results are independently verifiable.
- **Conservative by design:** Unsupported calculations and SQL patterns are identified rather than given a misleading PASS. This keeps verification honest.
- **Controlled data limits:** Uploads are limited to 5 MB per table and 20 MB / 100,000 rows overall. The live demo has a 4 MB total upload limit to keep the shared environment manageable.
- **Deployment considerations:** The current public deployment does not include user authentication, and rate limits are process-based. Review the [hosting notes](docs/deployment.md) before deploying with business data.

## Tests

```bash
# API: more than 580 tests
cd apps/api && python -m pytest

# Web app: more than 80 browser tests, including accessibility checks
cd apps/web && npx playwright install chromium && npm run test:e2e
```

No test needs an API key. The browser tests mock every API call.

## License

Released under the [MIT License](LICENSE).

The bundled Inter typeface is licensed separately under the [SIL Open Font License](apps/web/app/fonts/Inter-LICENSE.txt).
