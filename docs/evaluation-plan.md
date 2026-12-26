# TwoAnswers — Evaluation Plan

**Version:** 1.0  
**Status:** Plan only. The benchmark described here has not been built or run, so no detection,
false-positive or latency figures exist. What exists today is the automated test suite (see the
README); do not quote it as an evaluation result.

## 1. Evaluation Objective

The objective is to determine whether TwoAnswers can reliably identify seeded SQL logic errors using explicit business rules and synthetic test datasets.

Evaluation should measure both the system's ability to detect incorrect behavior and its tendency to report incorrect failures.

The project must prioritize measurable performance over impressive-looking demonstrations.

## 2. Initial Evaluation Strategy

Start with manually designed SQL examples containing known logic errors.

Each test case should include:

- Database schema.
- Synthetic input data.
- SQL query.
- Explicit business rule.
- Expected behavior.
- Expected test outcome.
- Supporting rationale.

Each test case should be reproducible.

## 3. Initial SQL Error Categories

The initial benchmark should cover the following categories.

### A. Join Fan-Out

A join duplicates records and causes incorrect aggregation.

Example:

An order has multiple associated items, causing order-level revenue to be counted multiple times.

### B. NULL Handling

A query incorrectly handles NULL values.

Examples:

- Incorrect filtering.
- Incorrect aggregation assumptions.
- Incorrect comparisons involving NULL.

### C. Date Boundaries

A query incorrectly includes or excludes records at date boundaries.

Examples:

- Month-end calculations.
- Inclusive versus exclusive date ranges.
- Timestamp boundary mistakes.

### D. Duplicate Records

Duplicate records cause inflated counts or sums.

### E. Aggregation Errors

A query calculates metrics at the wrong level of granularity.

Examples:

- Incorrect grouping.
- Incorrect aggregation after joins.
- Incorrect use of DISTINCT.

These categories should be implemented incrementally.

## 4. Evaluation Dataset

Create a manually reviewed collection of SQL test cases.

Each case should contain:

| Field | Description |
|---|---|
| Test ID | Unique identifier |
| Category | Type of SQL issue |
| Schema | Database structure |
| Fixture | Synthetic input data |
| SQL | Query being evaluated |
| Business rule | Explicit expected behavior |
| Expected outcome | PASS or FAIL |
| Actual outcome | Result produced by TwoAnswers |
| Evidence | Supporting data and explanation |

The initial dataset can be small. Expand it as more test patterns become available.

## 5. Evaluation Metrics

### Bug Detection Rate

Percentage of seeded SQL logic errors successfully identified.

\[
\text{Detection Rate} =
\frac{\text{Detected seeded bugs}}{\text{Total seeded bugs}}
\times 100
\]

### False Positive Rate

Percentage of correct test cases incorrectly classified as failures.

\[
\text{False Positive Rate} =
\frac{\text{Correct cases classified as FAIL}}{\text{Total correct cases}}
\times 100
\]

### Inconclusive Rate

Percentage of cases where the system cannot establish a defensible test outcome.

### Reproducibility

Percentage of repeated runs that produce the same result for identical inputs and seeds.

### Execution Latency

Time taken to generate fixtures, execute SQL, and evaluate assertions.

### Counterexample Size

Number of rows required to demonstrate a failure.

Smaller counterexamples are generally easier for users to understand.

## 6. Baselines

Compare the testing approach against:

1. Executing SQL on a conventional dataset without adversarial cases.
2. Running a fixed collection of manually designed edge-case tests.
3. Introducing automatically suggested test cases after the deterministic baseline works.

The purpose is to understand whether generated test cases provide additional value beyond ordinary SQL execution and fixed testing.

## 7. Evaluation Process

### Phase 1 — Single Test Validation

Verify the join fan-out example.

Confirm:

- Correct SQL passes.
- Faulty SQL fails.
- Supporting evidence is accurate.
- Repeated execution is deterministic.

### Phase 2 — Multiple Error Categories

Add test cases for NULL handling, date boundaries, duplicates, and aggregation errors.

### Phase 3 — Reusable Testing

Verify that multiple schemas, queries, and assertions can be handled through a consistent testing framework.

### Phase 4 — AI-Assisted Test Suggestions

Evaluate whether LLM-suggested tests improve detection compared with the deterministic baseline.

### Phase 5 — Broader Evaluation

Build a larger manually audited dataset and report results.

## 8. Reporting Requirements

All evaluation reports must:

- State the number of test cases.
- Identify the error categories covered.
- Report detection and false-positive rates.
- Document test-generation methods.
- Include relevant limitations.
- Distinguish training/development examples from held-out evaluation cases.
- Avoid unsupported performance claims.

Do not invent or estimate benchmark results.

## 9. Important Limitations

A successful test does not establish universal SQL correctness.

Evaluation results are limited by:

- The quality of the business rules.
- The range of seeded SQL defects.
- The quality of synthetic data.
- The coverage of implemented assertions.
- The SQL dialect supported.

A system that detects one seeded error should not be presented as a general SQL correctness solution.

## 10. Initial Success Criteria

The first meaningful evaluation milestone is achieved when:

- The join fan-out error is detected.
- The corresponding correct query passes.
- Results are reproducible.
- Evidence explains the failure.
- Automated tests validate the expected behavior.

Further success criteria should be established as the benchmark grows.