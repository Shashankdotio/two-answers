# Multi-agent workflow

## Default responsibilities

These are starting points, not exclusive permissions.

- **Codex:** backend implementation, FastAPI, DuckDB execution, SQL validation, assertions, backend tests.
- **Claude Code:** algorithm design, adversarial test strategy, evaluation methodology, technical review.
- **GitHub Copilot:** frontend implementation, UI components, SQL editor, results display, API integration.

## Parallel work rules

1. Read `AGENTS.md` and relevant docs first.
2. Claim a task in `WORK_QUEUE.md`.
3. Keep ownership boundaries clear. Do not let two agents edit the same files at once.
4. Agree on request/response types before frontend and backend integration.
5. Prefer separate branches for substantial parallel changes; use small commits.
6. Review diffs before merging. Do not blindly accept another agent's changes.
7. Update the queue with changed files, tests, and handoff notes.

## Handoff template

- Task ID:
- Summary:
- Files changed:
- Decisions made:
- Tests run and results:
- Known limitations:
- Next action / receiving agent:

## Token and context efficiency

- Give each agent a bounded task with explicit deliverables.
- Avoid asking all agents to independently solve the same problem.
- Ask agents to inspect only relevant files, not repeatedly summarize the entire repository.
- Use the shared docs and work queue as persistent context.
- Have one agent implement and another review, rather than duplicate implementation.
