# Architecture decision log

## 2026-12-24 — Start with rule-backed SQL testing

**Decision:** The first MVP tests a supplied SQL query against explicit business rules using deterministic synthetic fixtures.

**Reason:** Query disagreement alone does not establish which query is correct. A useful correctness finding needs an oracle: explicit assertions, trusted expected results, or human-approved behavior.

**Consequences:** The first version is narrower than a general SQL verifier. It should be easier to evaluate honestly and demonstrate with seeded defects. Natural-language interpretation comparison can be added as a separate mode later.

## Pending decisions

- SQL dialect support (proposed: DuckDB only for MVP).
- Structured assertion format.
- LLM provider and exact role in test suggestion.
- Deployment provider and cost limits.
