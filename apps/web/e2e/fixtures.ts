import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";
import type { DataProfileResponse } from "../app/components/dataTypes";
import type { ExampleResponse, PlanResponse, ProposedRule, VerificationResponse } from "../app/components/analysisTypes";

// Every API call is answered here: no backend, no AI provider, no credits.
// The types are the app's own, so a contract change breaks these fixtures at type-check.

const rule = (table: string, group: string, measure: string, result: string): ProposedRule => ({
  id: "rule_1", type: "group_aggregate", supported: true, valid: true, rendered_text: `Sum of \`${measure}\` per \`${group}\` in \`${table}\`.`,
  rationale: "", problems: [], unsupported_reason: null,
  params: { id: "rule_1", type: "group_aggregate", source_table: table, group_by: [group], aggregation: "sum", measure, filters: [], result_group_columns: [group], result_measure: result, rationale: "" },
});

const plan = (sql: string, proposed: ProposedRule, model: string): PlanResponse => ({
  status: "READY_FOR_REVIEW", message: "", interpretation: "Add up the amounts per group.", assumptions: [], sql,
  sql_check: { valid: true, error: null, output_columns: [] }, rules: [proposed], warnings: [], model, attempts: 1, error: null,
});

export const example: ExampleResponse = {
  question: "What is the total paid revenue for each customer?",
  tables: [{ name: "orders", csv: "order_id,customer_id,total\n101,1,120.00\n102,2,80.00\n" }, { name: "order_items", csv: "item_id,order_id\n1,101\n2,101\n" }],
  plan: plan("SELECT customer_id, SUM(total) AS paid_revenue FROM orders GROUP BY customer_id", rule("orders", "customer_id", "total", "paid_revenue"), "built-in example"),
  mistaken_sql: "SELECT o.customer_id, SUM(o.total) AS paid_revenue FROM orders o JOIN order_items i ON i.order_id = o.order_id GROUP BY o.customer_id",
  mistaken_sql_note: "Joining order_items repeats every order.",
};

export const regionPlan = plan("SELECT region, SUM(amount) AS total FROM sales GROUP BY region", rule("sales", "region", "amount", "total"), "test-model");

export const passed: VerificationResponse = { status: "PASS", title: "All approved rules satisfied", summary: "The query satisfies every approved rule.", results: [], error: null };

/** Shape of apps/api/app/plan_workflow.py unavailable(). */
export const unavailable = (code: string, reason: string): PlanResponse => ({
  status: "UNAVAILABLE", message: `${reason} You can still explore the built-in example or use the manual rule workflow.`, interpretation: "", assumptions: [],
  sql: null, sql_check: null, rules: [], warnings: [], model: null, attempts: 1, error: { code, message: reason, field: null },
});

export const emptyProfile: DataProfileResponse = { status: "OK", tables: [], relationships: [], warnings: [], truncated: false, error: null };

export const csv = (name: string, text: string) => ({ name, mimeType: "text/csv", buffer: Buffer.from(text) });
export const sales = csv("sales.csv", "sale_id,region,amount\n1,North,100\n2,South,50\n");

export const result = (page: Page) => page.getByRole("complementary", { name: "Verification result" });
export const nav = (page: Page, name: "Demo" | "My data") => page.getByRole("navigation", { name: "Workspaces" }).getByRole("link", { name });

/** Opens a route and waits until React is attached, so that clicks are not lost. */
export async function open(page: Page, path: string) {
  await page.goto(path);
  await page.waitForFunction(() => Object.keys(document.getElementById("main") ?? {}).some((key) => key.startsWith("__reactFiber")));
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
}

export async function uploadAndPlan(page: Page) {
  await open(page, "/data");
  await page.getByLabel("CSV files").setInputFiles(sales);
  await page.getByLabel("Analytical question").fill("Total amount per region?");
  await page.getByRole("button", { name: "Generate plan" }).click();
}

export async function audit(page: Page) {
  // Measure the settled page: wait for every finite animation (loading pulses never end).
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => Number.isFinite(a.effect?.getComputedTiming().endTime as number)).map((a) => a.finished.catch(() => null))));
  const found = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  expect(found.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`)).toEqual([]);
}

/** firstVisit: true leaves the browser as new, so the demo opens its tour. Everyone else has seen it. */
export const test = base.extend<{ page: Page; firstVisit: boolean }>({
  firstVisit: [false, { option: true }],
  page: async ({ page, firstVisit }, use) => {
    if (!firstVisit) await page.addInitScript(() => localStorage.setItem("twoanswers-demo-tour", "seen"));
    const crashes: string[] = [];
    page.on("pageerror", (error) => crashes.push(error.message));
    await page.route("**/api/**", (route) => route.abort()); // anything not mocked below fails loudly
    await page.route("**/api/v1/analysis/status", (route) => route.fulfill({ json: { ai_enabled: true, provider: "test", model: "test-model", message: "" } }));
    await page.route("**/api/v1/analysis/example", (route) => route.fulfill({ json: example }));
    await page.route("**/api/v1/data/profile", (route) => route.fulfill({ json: emptyProfile }));
    await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: regionPlan }));
    await page.route("**/api/v1/analysis/execute", (route) => route.fulfill({ json: passed }));
    await use(page);
    expect(crashes, "uncaught page errors").toEqual([]);
  },
});
export { expect };
