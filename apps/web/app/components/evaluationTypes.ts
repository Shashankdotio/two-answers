// Mirrors apps/api/app/evaluation_models.py (POST /api/v1/evaluations).

/** Why a shown result no longer describes what is on screen. */
export type Stale = "data" | "sql" | "approvals" | "mapping";
export type ResultState = "PASS" | "FAIL" | "INCONCLUSIVE" | "ERROR";
export type ApiAssertion = { id: string; name: string; status: ResultState; expected: unknown; actual: unknown; evidence: unknown[]; truncated: boolean; total_affected: number };
export type ApiResponse = { status: ResultState; title: string; summary: string; detail: string; assertions: ApiAssertion[]; counterexamples: { columns: string[]; rows: unknown[][]; truncated: boolean; total_affected: number }; error: null | { code: string; message: string; field: string | null } };

export type Result = {
  source: "real" | "mock";
  state: ResultState;
  title: string;
  summary: string;
  detail: string;
  assertions: ApiAssertion[];
  counterexamples: ApiResponse["counterexamples"];
  apiError: ApiResponse["error"];
  sourceRows: number | null;
};

export const emptyCounterexamples: ApiResponse["counterexamples"] = { columns: [], rows: [], truncated: false, total_affected: 0 };

export function toResult(evaluation: ApiResponse, source: Result["source"] = "real", sourceRows: number | null = null): Result {
  return { source, state: evaluation.status, title: evaluation.title, summary: evaluation.summary, detail: evaluation.detail, assertions: evaluation.assertions ?? [], counterexamples: evaluation.counterexamples ?? emptyCounterexamples, apiError: evaluation.error, sourceRows };
}

// Development preview only (NEXT_PUBLIC_MOCK_EVALUATIONS=true): no backend is called.
export const mockEvaluationsEnabled = process.env.NEXT_PUBLIC_MOCK_EVALUATIONS === "true";

function mock(state: ResultState, title: string, summary: string, detail: string): Result {
  return { source: "mock", state, title, summary, detail, assertions: [], counterexamples: emptyCounterexamples, apiError: null, sourceRows: null };
}

export const mockResults: Record<ResultState, Result> = {
  PASS: mock("PASS", "Query passed all assertions", "The result matches the explicit business rule for every source row.", "Mocked result. No SQL was executed."),
  FAIL: mock("FAIL", "Query failed an assertion", "At least one explicit business rule was violated by the query result.", "Mocked result. No SQL was executed."),
  INCONCLUSIVE: mock("INCONCLUSIVE", "SQL engine is not connected", "This frontend preview does not execute or validate the edited SQL.", "Connect the backend to get a result based on the query and business rule."),
  ERROR: mock("ERROR", "Test setup could not complete", "The SQL could not be validated or executed.", "Check the query syntax and ensure only read-only SQL is used."),
};

export const mockFailResponse: ApiResponse = {
  status: "FAIL", title: mockResults.FAIL.title, summary: mockResults.FAIL.summary, detail: mockResults.FAIL.detail,
  assertions: [{ id: "sum_once_per_entity", name: "Source measure is summed once per entity", status: "FAIL", expected: "150.00", actual: "250.00", evidence: ["Entity ORD-2 contributed more than once."], truncated: false, total_affected: 1 }],
  counterexamples: { columns: ["customer_id", "order_id", "total"], rows: [[104, "ORD-821", "128.50"], [104, "ORD-836", "42.00"]], truncated: false, total_affected: 1 },
  error: null,
};
