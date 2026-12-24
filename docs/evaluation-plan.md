# Evaluation plan (initial)

## Goal

Measure whether the test harness catches seeded SQL logic defects without producing unsupported correctness claims.

## Initial benchmark design

Create a small, manually reviewed suite of schema + query + explicit rule + seeded bug cases. Each case should include:
- schema and column semantics;
- SQL query under test;
- explicit expected property / assertion;
- synthetic fixture seed;
- expected outcome;
- short rationale and known limitations.

## Metrics

- Bug detection rate on seeded defects.
- False-positive rate on correct queries.
- Inconclusive rate.
- Test generation and execution latency.
- Reproducibility rate across repeated runs.
- Number of rows in the smallest useful counterexample.

## Baselines

- Execute the query only on a conventional happy-path dataset.
- Run a fixed hand-written edge-case suite.
- Compare deterministic test generation with LLM-suggested tests only after the deterministic baseline works.

## Reporting rules

- Keep a held-out set for final evaluation.
- Manually audit labels.
- Report sample size and confidence intervals where appropriate.
- Do not report performance numbers until the evaluation has actually been run.
- A passing test suite means only that the query passed the tests that were run.
