import type { ResultState, Stale } from "./evaluationTypes";

/** What to do next, per server code. Only codes the backend actually emits. */
const next: Record<string, string> = {
  INVALID_SQL: "Edit the query. Only a single read-only SELECT using supported functions can run.",
  EXECUTION_ERROR: "Check the table and column names and the value types used by the query.",
  RESULT_COLUMN_NOT_FOUND: "Select every column the rule names, under exactly that name.",
  RESULT_COLUMNS_AMBIGUOUS: "Give each output column a different name.",
  NULL_GROUP_KEY: "Some rows that count have a blank grouping value. Fix or filter them in the source data.",
  NULL_SOURCE_MEASURE: "Some rows that count have a blank amount. Fix or filter them in the source data.",
  QUERY_TIMEOUT: "Simplify the query or use less data, then run it again.",
  RESULT_LIMIT_EXCEEDED: "Aggregate or filter so the query returns fewer rows.",
  RESPONSE_TOO_LARGE: "Verify fewer rules at once, or use less data.",
  INVALID_DATASET: "Correct the CSV file named in the message and upload it again.",
  LOADING_ERROR: "Check the CSV values and column types, then upload again.",
  INVALID_RULE: "Generate a new plan, or correct the column mapping.",
  RATE_LIMITED: "Wait a moment, then run it again.",
  SERVER_BUSY: "Wait a moment, then run it again.",
  unsupported_rule: "The engine cannot check this requirement. Check it yourself, or leave it unapproved.",
  unverifiable_result_mapping: "Select the grouping column directly from its source table, then run again.",
  unapproved_join: "Use exactly the joins written in the approved rule, then run again.",
  relationship_not_verified: "Check the keys under Data quality, then generate a plan that declares what the data shows.",
  invalid_multi_table_rule: "Generate a new plan.",
  unsupported_join_graph: "Generate a new plan.",
};
export const nextStep = (code: string | null | undefined): string | null => (code ? next[code] ?? null : null);

const changed: Record<Stale, string> = { data: "the data", sql: "the SQL", approvals: "the approved rules", mapping: "the rule mapping" };

export function staleMessage(stale: Stale[]): { title: string; detail: string } {
  const list = stale.map((reason) => changed[reason]).join(", ");
  return {
    title: stale.includes("data") ? "Computed from the previous data" : "Out of date",
    detail: `Changed since this run: ${list}. This verdict does not apply to what is on screen now. Run it again.`,
  };
}

/** Why the overall verdict differs from some of the rules. Mirrors the server's precedence. */
export function mixedExplanation(overall: ResultState, rules: ResultState[]): string | null {
  if (new Set(rules).size < 2) return null;
  const passed = rules.filter((state) => state === "PASS").length;
  const why = overall === "FAIL" ? "A failed rule makes the whole run FAIL." : overall === "ERROR" ? "A rule that could not be evaluated makes the whole run ERROR." : "A rule that could not be verified means the run is not a PASS.";
  return `${passed} of ${rules.length} rules passed. ${why}`;
}
