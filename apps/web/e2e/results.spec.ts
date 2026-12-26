import type { PlanResponse, ProposedRule, VerificationResponse } from "../app/components/analysisTypes";
import { csv, expect, result, test, uploadAndPlan } from "./fixtures";
// Verbatim output of the verification engine (no AI involved), one entry per scenario.
import recorded from "./result-responses.json";

const rule = recorded.rule as unknown as ProposedRule;
const unsupported = { ...(recorded.unsupportedRule as unknown as ProposedRule), id: "r2" };
const plan = (rules: ProposedRule[]): PlanResponse => ({ status: "READY_FOR_REVIEW", message: "", interpretation: "Revenue per customer.", assumptions: [], sql: "SELECT customer_id, SUM(total) AS paid_revenue FROM orders WHERE status = 'paid' GROUP BY customer_id", sql_check: { valid: true, error: null, output_columns: [] }, rules, warnings: [], model: "test-model", attempts: 1, error: null });
type Name = "pass" | "fail" | "equalTotals" | "inconclusive" | "mixed" | "errorSql" | "errorColumn" | "truncated";

async function run(page: import("@playwright/test").Page, name: Name, rules: ProposedRule[] = [rule]) {
  await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: plan(rules) }));
  await page.route("**/api/v1/analysis/execute", (route) => route.fulfill({ json: recorded[name] as unknown as VerificationResponse }));
  await uploadAndPlan(page);
  const boxes = page.getByRole("checkbox", { name: /Approve rule/ });
  await expect(boxes).toHaveCount(rules.length);                    // all() does not wait by itself
  for (const box of await boxes.all()) await box.check();
  await page.getByRole("button", { name: "Run verification" }).click();
  await expect(result(page).getByRole("heading", { level: 3 }).first()).toBeVisible();
  return result(page);
}

test("PASS shows both totals, what was checked and the trace", async ({ page }) => {
  const panel = await run(page, "pass");
  await expect(panel).toContainText("Every approved check matched");
  await expect(panel).toContainText("Sum, totalled across all groups");
  await expect(panel).toContainText("Every group matches, and so do the totals.");
  await expect(panel.getByRole("table")).toHaveCount(0);
  await panel.getByText("What was checked").click();
  await expect(panel).toContainText("status = paid");
  await panel.getByText("Verification trace").click();
  await expect(panel.getByRole("listitem")).toHaveText(["Loaded 3 tables, 21 rows", "SQL passed validation", "Query ran and returned 3 rows", "Rule 1 checked: PASS"]);
});

test("FAIL lists each wrong group with its difference", async ({ page }) => {
  const panel = await run(page, "fail");
  const table = panel.getByRole("table", { name: "Groups where the query differs from the expected answer" });
  await expect(table.getByRole("row")).toHaveCount(4);
  await expect(table.getByRole("row").nth(1)).toContainText(/1Wrong value200440\+240/);
  await expect(panel).toContainText("The query's total is 480 too high.");
  await expect(panel).not.toContainText("No counterexamples");
});

test("a FAIL with matching totals never says the answers agree", async ({ page }) => {
  const panel = await run(page, "equalTotals");
  await expect(panel).toContainText("The totals match, but individual groups do not.");
  await expect(panel).not.toContainText(/answers agree|Every group matches/);
  await expect(panel.getByRole("table")).toBeVisible();
});

test("INCONCLUSIVE shows no comparison, the reason and what to do next", async ({ page }) => {
  const panel = await run(page, "inconclusive", [{ ...rule, id: recorded.inconclusive.results[0].rule_id }]);
  await expect(panel).toContainText("This is never a pass.");
  await expect(panel).toContainText("Next: The engine cannot check this requirement.");
  await expect(panel.getByText("Expected", { exact: true })).toHaveCount(0);
  await expect(panel).not.toContainText(/counterexample/i);
});

test("a mixed run explains why it is not a pass, with the passing rule collapsed", async ({ page }) => {
  const panel = await run(page, "mixed", [rule, { ...rule, id: "r9" }]);
  await expect(panel).toContainText("1 of 2 rules passed. A rule that could not be verified means the run is not a PASS.");
  const rules = panel.locator("details.group\\/rule");
  await expect(rules.nth(0)).not.toHaveAttribute("open", "");
  await expect(rules.nth(1)).toHaveAttribute("open", "");
  await rules.nth(0).locator("summary").first().press("Enter");
  await expect(rules.nth(0)).toHaveAttribute("open", "");
});

for (const [name, code, next] of [
  ["errorSql", "INVALID_SQL", "Edit the query."],
  ["errorColumn", "RESULT_COLUMN_NOT_FOUND", "Select every column the rule names"],
] as const) {
  test(`ERROR ${code} gives the code, the message and a next step`, async ({ page }) => {
    const panel = await run(page, name);
    await expect(panel).toContainText("ERROR");
    await expect(panel).toContainText(code);
    await expect(panel).toContainText(`Next: ${next}`);
    await expect(panel.getByText("Expected", { exact: true })).toHaveCount(0);
    await panel.getByText("Verification trace").click();
    await expect(panel.locator('li[data-ok="false"]')).toHaveCount(1);
  });
}

test("long mismatch lists start short and say what the engine truncated", async ({ page }) => {
  const panel = await run(page, "truncated");
  const table = panel.getByRole("table");
  await expect(table.getByRole("row")).toHaveCount(11);
  await expect(panel).toContainText(/The engine listed 100 of 15\d findings\./);
  await panel.getByRole("button", { name: /Show all/ }).click();
  await expect(table.getByRole("row")).toHaveCount(101);
});

test("no trace is shown when the response has none", async ({ page }) => {
  await page.route("**/api/v1/analysis/execute", (route) => route.fulfill({ json: { ...recorded.pass, trace: null } }));
  await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: plan([rule]) }));
  await uploadAndPlan(page);
  await page.getByRole("checkbox", { name: /Approve rule/ }).check();
  await page.getByRole("button", { name: "Run verification" }).click();
  await expect(result(page)).toContainText("All approved rules satisfied");
  await expect(result(page).getByText("Verification trace")).toHaveCount(0);
});

test("SQL, approvals and data are each reported when a result goes out of date", async ({ page }) => {
  const panel = await run(page, "pass");
  const sql = page.getByRole("textbox", { name: "Generated SQL" });
  await sql.click(); await page.keyboard.press("ControlOrMeta+End"); await page.keyboard.type(" ");
  await expect(panel).toContainText("Changed since this run: the SQL.");
  await page.keyboard.press("Backspace");
  await expect(panel).not.toContainText("Out of date");              // back to what was verified

  await page.getByRole("checkbox", { name: /Approve rule/ }).uncheck();
  await expect(panel).toContainText("Changed since this run: the approved rules.");

  await page.getByLabel("CSV files").setInputFiles(csv("sales.csv", "sale_id,region,amount\n1,North,999\n"));
  await expect(panel).toContainText("Computed from the previous data");
  await expect(panel).toContainText("Changed since this run: the data, the approved rules.");
  await expect(panel).toContainText("Previous result");
});

test("the report fits a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const panel = await run(page, "fail");
  await expect(panel.getByRole("table")).toBeVisible();
  expect(await page.evaluate("document.querySelector('main').scrollWidth - innerWidth")).toBeLessThanOrEqual(0);
});
