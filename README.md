# TwoAnswers

**Working description:** An interactive test harness for AI-generated SQL. It explores whether a query behaves as intended under carefully designed test data and explicit business rules.

> Important: TwoAnswers does not prove arbitrary SQL correct. It reports the cases it tested, the assumptions it used, and any counterexamples it found.

## Repository layout

```text
twoanswers/
├── apps/
│   ├── api/                 # FastAPI backend
│   └── web/                 # Next.js frontend (scaffold separately)
├── docs/                    # Product, architecture, evaluation notes
├── examples/                # Small, safe demo schemas and test cases
├── scripts/                 # Dataset and benchmark utilities
├── .env.example
├── .gitignore
└── CLAUDE.md                # Persistent instructions for Claude Code
```

## Prerequisites

- Python 3.11+
- Node.js 20+
- Git
- An LLM API key for live candidate generation (keep it server-side)

## 1. Start the API

```bash
cd apps/api
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

API health check: `http://localhost:8000/health`

## 2. Create the web app

From the repository root:

```bash
npx create-next-app@latest apps/web --typescript --tailwind --eslint --app --src-dir --import-alias "@/*"
cd apps/web
npm run dev
```

Then open `http://localhost:3000`.

## 3. Environment

Copy `.env.example` to `apps/api/.env` and add your server-side LLM key when implementing model calls. Never commit `.env`.

## Development principles

1. Start with a narrow, reproducible vertical slice; do not build every proposed feature at once.
2. Every test result must show the schema, assumptions, generated data, executed SQL, and observed output.
3. Distinguish **query disagreement** from **evidence of incorrect behavior**.
4. Do not label a query "correct" merely because no counterexample was found.
5. Use deterministic tests and record model, prompt, dataset, and code versions for evaluations.
6. Keep SQL execution isolated, read-only where possible, resource-limited, and time-limited.

## First milestone

Build one end-to-end example that:
- accepts a schema, a SQL query, and explicit business rules;
- creates a tiny synthetic dataset for one targeted edge case;
- executes the query in an isolated DuckDB database;
- checks a clearly defined expected property;
- displays the test data, query result, and pass/fail explanation.

See [`docs/PRD.md`](docs/PRD.md), [`docs/architecture.md`](docs/architecture.md), and [`docs/evaluation-plan.md`](docs/evaluation-plan.md).
