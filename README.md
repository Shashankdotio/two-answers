# TwoAnswers

TwoAnswers is an interactive testing platform for AI-generated SQL. It tests supplied SQL against explicit business rules using small adversarial synthetic datasets and reproducible assertions.

## Start here

All coding agents must read `AGENTS.md` before making changes. It is the canonical shared instruction file for Codex, Claude Code, and GitHub Copilot.

Read these project documents:
- `docs/PRD.md`
- `docs/architecture.md`
- `docs/evaluation-plan.md`
- `docs/decisions.md`
- `docs/WORK_QUEUE.md`
- `docs/agent-workflow.md`

## Repository structure

```text
twoanswers/
├── AGENTS.md
├── CLAUDE.md
├── .github/
│   └── copilot-instructions.md
├── apps/
│   ├── api/
│   └── web/
├── docs/
│   ├── PRD.md
│   ├── architecture.md
│   ├── evaluation-plan.md
│   ├── decisions.md
│   ├── WORK_QUEUE.md
│   ├── agent-workflow.md
│   └── agent-prompts.md
├── examples/
├── .env.example
└── README.md
```

## Collaboration

Use `docs/WORK_QUEUE.md` to claim tasks and record progress. Follow `docs/agent-workflow.md` when handing work between agents. Do not have multiple agents modify the same files concurrently.

## API setup

```bash
cd apps/api
python3 --version
python3 -m pip --version
python3 -m pip install -r requirements.txt
python3 -m uvicorn app.main:app --reload
```

Run tests from `apps/api`:

```bash
python3 -m pytest
```

Health endpoint: `http://localhost:8000/health`

The API uses the globally installed `python3` and `pip3`; no virtual environment
is required. Install the declared dependencies globally with
`python3 -m pip install -r requirements.txt`.
If Homebrew's externally-managed-environment protection blocks that command,
install into the global interpreter's user site with:

```bash
python3 -m pip install --user --break-system-packages -r requirements.txt
```

## Frontend

The `apps/web` directory is currently a placeholder. Initialize Next.js there when the frontend task is claimed.
