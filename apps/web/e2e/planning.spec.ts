import type { DataProfileResponse, ProfiledColumn } from "../app/components/dataTypes";
import { expect, open, regionPlan, sales, test, unavailable, uploadAndPlan } from "./fixtures";

const column = (name: string, changes: Partial<ProfiledColumn> = {}): ProfiledColumn => ({ name, detected_type: "text", engine_type: "VARCHAR", null_count: 0, distinct_count: 2, is_unique: false, min: null, max: null, range_withheld: false, ...changes });
const profile: DataProfileResponse = {
  status: "OK", truncated: false, error: null, relationships: [], warnings: [],
  tables: [{ name: "sales", row_count: 2, duplicate_row_count: 0, key_candidates: [{ column: "sale_id", name_matches: true }], columns: [column("sale_id", { detected_type: "integer", is_unique: true }), column("region"), column("amount", { detected_type: "integer" })] }],
};

test("example questions come from column names and only fill the editor", async ({ page }) => {
  let planned = 0;
  page.on("request", (request) => { if (request.url().endsWith("/analysis/plan")) planned += 1; });
  await page.route("**/api/v1/data/profile", (route) => route.fulfill({ json: profile }));
  await open(page, "/data");
  await expect(page.getByText("From your columns")).toHaveCount(0);
  await page.getByLabel("CSV files").setInputFiles(sales);
  await page.getByRole("button", { name: "What is the total amount for each region?" }).click();
  await expect(page.getByLabel("Analytical question")).toHaveValue("What is the total amount for each region?");
  expect(planned).toBe(0);
  await expect(page.getByRole("checkbox", { name: /Share a few example values/ })).not.toBeChecked();
});

test("availability is shown, and the keyboard shortcut generates the plan", async ({ page }) => {
  await open(page, "/data");
  await expect(page.getByText("AI ready · test-model")).toBeVisible();
  await page.getByLabel("CSV files").setInputFiles(sales);
  await page.getByLabel("Analytical question").fill("Total amount per region?");
  await page.getByLabel("Analytical question").press("ControlOrMeta+Enter");
  await expect(page.getByRole("heading", { name: "Plan", exact: true })).toBeVisible();
});

const failures = [
  ["AI_AUTH_FAILED", "Provider credentials rejected", false],
  ["AI_RATE_LIMITED", "Provider rate limit", true],
  ["AI_QUOTA_EXHAUSTED", "AI provider quota reached", false],
  ["AI_TIMEOUT", "Provider timed out", true],
  ["AI_MODEL_UNAVAILABLE", "Model unavailable", false],
] as const;

for (const [code, title, retryable] of failures) {
  test(`${code} has its own title and ${retryable ? "offers" : "does not offer"} a retry`, async ({ page }) => {
    await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: unavailable(code, "Server detail.") }));
    await uploadAndPlan(page);
    await expect(page.getByRole("heading", { name: title })).toBeVisible();
    await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(retryable ? 1 : 0);
    await expect(page.getByRole("button", { name: "Use a manual rule" })).toBeVisible();
  });
}

test("a reached quota is about the provider, keeps verification available and leads to the manual rule", async ({ page }) => {
  await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: unavailable("AI_QUOTA_EXHAUSTED", "The free AI quota is used up for now.") }));
  await uploadAndPlan(page);
  const main = page.getByRole("main");
  await expect(main.getByText("This does not affect TwoAnswers' verification engine.")).toBeVisible();
  await expect(main.getByText("Provider quota reached", { exact: true })).toBeVisible();       // on the Ask AI option too
  await expect(main).not.toContainText("The free AI quota");
  await expect(main.getByText(/Deploy your own instance/)).toBeHidden();                        // optional path, closed
  await main.getByText("Want more control over AI planning?").click();
  await expect(main.getByText(/then depend on your provider and plan/)).toBeVisible();
  await expect(main.getByRole("link", { name: /Setup instructions/ })).toHaveAttribute("href", /github\.com\/.+#turning-on-ai-planning/);

  await main.getByRole("button", { name: "Use a manual rule" }).click();
  await expect(page.getByRole("radio", { name: "Manual rule" })).toBeChecked();
  await page.getByRole("radio", { name: "Ask AI" }).check();
  await expect(page.getByLabel("Analytical question")).toHaveValue("Total amount per region?");
});

test("both ways to set a rule are on the page, also when AI is off", async ({ page }) => {
  await page.route("**/api/v1/analysis/status", (route) => route.fulfill({ json: { ai_enabled: false, provider: null, model: null, message: "AI planning is not configured on this server." } }));
  await open(page, "/data");
  const ai = page.getByRole("radio", { name: "Ask AI" });
  const manual = page.getByRole("radio", { name: "Manual rule" });
  for (const option of [ai, manual]) await expect(option).toBeInViewport();
  await expect(page.getByText("AI unavailable")).toBeVisible();
  await expect(manual).toHaveAccessibleDescription(/define the rule/);
  await ai.focus();
  await page.keyboard.press("ArrowDown");
  await expect(manual).toBeChecked();
  await expect(page.getByLabel("Business rule")).toBeVisible();
});

test("a network failure is named as a connection problem, not a provider error", async ({ page }) => {
  await page.route("**/api/v1/analysis/plan", (route) => route.abort());
  await uploadAndPlan(page);
  await expect(page.getByRole("heading", { name: "Connection problem" })).toBeVisible();
});

const rule = regionPlan.rules[0];
const repaired = {
  ...regionPlan, assumptions: ["Cancelled rows are excluded."],
  rules: [rule, { ...rule, id: "r2", valid: false, rendered_text: "Only completed rows count.", problems: ["Value 'completed' was not found."], params: null }],
  warnings: ["Unresolved: Rule r2: Value 'completed' was not found.", "Sample values were left out to keep the request small."],
  status: "NEEDS_ATTENTION" as const,
  repair: { rounds: 1, compared: true, reasons: ["Rule r1: the query has no output column `total`."], changes: [
    { area: "sql" as const, kind: "changed" as const, label: "", before: "SELECT region FROM sales", after: regionPlan.sql! },
    { area: "assumption" as const, kind: "added" as const, label: "", before: null, after: "Cancelled rows are excluded." },
  ] },
};

test("the review separates its parts, shows what repair changed and lists each issue once", async ({ page }) => {
  await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: repaired }));
  await uploadAndPlan(page);
  const main = page.getByRole("main");
  for (const name of ["Plan", "What the AI corrected", "SQL", "Rules", "Issues", "Approval"]) await expect(main.getByRole("heading", { name, exact: true })).toBeVisible();
  await expect(main).toContainText("The business meaning changed: read it before approving.");
  await expect(main).toContainText("SELECT region FROM sales");
  await expect(main).toContainText("Assumption added");
  await expect(main.getByText("Value 'completed' was not found.", { exact: true })).toHaveCount(1);
  await expect(main).not.toContainText("Unresolved:");
  await expect(main.getByText("Sample values were left out to keep the request small.")).toBeVisible();
  await expect(main.getByText("1 of 2 can be approved")).toBeVisible();

  const boxes = main.getByRole("checkbox", { name: /Approve rule/ });
  await expect(boxes.nth(0)).not.toBeChecked();                       // never approved for the user
  await expect(boxes.nth(1)).toBeDisabled();
  await boxes.nth(0).check();
  await expect(main.getByText("You approved 1 of 2 rules.")).toBeVisible();
  await main.getByRole("button", { name: "Clear approvals" }).click();
  await expect(boxes.nth(0)).not.toBeChecked();
});

test("a plan is marked out of date when the question changes, and edits are labelled", async ({ page }) => {
  await uploadAndPlan(page);
  const stale = page.getByText("The question or data changed after this plan was made.");
  await expect(stale).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "What the AI corrected" })).toHaveCount(0);
  await page.getByRole("textbox", { name: "Generated SQL" }).click();
  await page.keyboard.type(" ");
  await expect(page.getByText("· you edited it")).toBeVisible();
  await page.getByLabel("Analytical question").fill("Something else entirely?");
  await expect(stale).toBeVisible();
});

test("the review fits a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: repaired }));
  await uploadAndPlan(page);
  await expect(page.getByRole("heading", { name: "Approval" })).toBeVisible();
  expect(await page.evaluate("document.querySelector('main').scrollWidth - innerWidth")).toBeLessThanOrEqual(0);
});

test("a long one-line query wraps in the editor and is sent unchanged", async ({ page }) => {
  const sql = `SELECT region, SUM(amount) AS total FROM sales ${"-- padding ".repeat(20)}`.trim();
  await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: { ...regionPlan, sql } }));
  await uploadAndPlan(page);
  expect(await page.evaluate("(() => { const s = document.querySelector('.cm-scroller'); return s.scrollWidth - s.clientWidth; })()")).toBeLessThanOrEqual(0);
  await page.getByRole("checkbox", { name: /Approve rule/ }).check();
  const request = page.waitForRequest("**/api/v1/analysis/execute");
  await page.getByRole("button", { name: "Run verification" }).click();
  expect((await request).postDataJSON().sql).toBe(sql);
});
