import type { DataProfileResponse } from "./dataTypes";

export type PlanProblem = { title: string; detail: string; retryable: boolean };

// Titles say what kind of failure it is; the server's own sentence stays as the detail.
const kinds: Record<string, [title: string, retryable: boolean]> = {
  AI_NOT_CONFIGURED: ["AI planning is not set up", false],
  AI_AUTH_FAILED: ["Provider credentials rejected", false],
  AI_MODEL_UNAVAILABLE: ["Model unavailable", false],
  AI_RATE_LIMITED: ["Provider rate limit", true],
  AI_QUOTA_EXHAUSTED: ["Provider quota used up", false],
  AI_BUDGET_EXHAUSTED: ["Daily limit reached", false],
  AI_TIMEOUT: ["Provider timed out", true],
  AI_PROVIDER_ERROR: ["Provider error", true],
  AI_INVALID_RESPONSE: ["Unusable AI response", true],
  RATE_LIMITED: ["Too many requests to this app", true],
  SERVER_BUSY: ["This app's server is busy", true],
  REQUEST_TOO_LARGE: ["The data is too large to send", false],
  REQUEST_TIMEOUT: ["The upload took too long", true],
  QUERY_TIMEOUT: ["Reading the data took too long", true],
  INVALID_DATASET: ["A table could not be read", false],
  NETWORK: ["Connection problem", true],
};

export function planProblem(code: string | undefined, message: string | null | undefined): PlanProblem {
  const [title, retryable] = kinds[code ?? ""] ?? ["The plan could not be generated", true];
  const detail = code === "AI_BUDGET_EXHAUSTED" ? "Today's AI planning limit has been reached. Please try again tomorrow." : message || "Please try again.";
  return { title, detail, retryable };
}

const singular = (name: string) => name.replace(/ies$/, "y").replace(/s$/, "");

/** Up to three questions built from column names, within what the engine can verify (sums and counts per group). */
export function exampleQuestions(profile: DataProfileResponse | null): string[] {
  if (!profile) return [];
  const found: string[] = [];
  const links = profile.relationships.filter((link) => link.status === "validated");
  for (const table of [...profile.tables].reverse()) {
    const keys = new Set([...table.key_candidates.map((key) => key.column), ...profile.relationships.filter((link) => link.child_table === table.name).map((link) => link.child_column)]);
    const measure = table.columns.filter((column) => (column.detected_type === "integer" || column.detected_type === "decimal") && !keys.has(column.name) && !/(^|_)id$/i.test(column.name))
      .sort((a, b) => Number(b.detected_type === "decimal") - Number(a.detected_type === "decimal"))[0];
    const category = table.columns.find((column) => column.detected_type === "text" && !column.is_unique && column.distinct_count > 1 && column.distinct_count <= 20 && !keys.has(column.name));
    const parent = links.find((link) => link.child_table === table.name);
    // One step further up reads better ("per customer" rather than "per order") and stays within three tables.
    const owner = links.find((link) => link.child_table === parent?.parent_table) ?? parent;
    if (measure && owner) found.push(`What is the total ${measure.name} for each ${singular(owner.parent_table)}?`);
    if (measure && category) found.push(`What is the total ${measure.name} for each ${category.name}?`);
    if (category) found.push(`How many ${table.name} rows are there for each ${category.name}?`);
  }
  return Array.from(new Set(found)).slice(0, 3);
}
