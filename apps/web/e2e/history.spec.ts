import { csv, expect, nav, passed, result, sales, test, uploadAndPlan } from "./fixtures";

const secret = csv("sales.csv", "sale_id,region,amount\n1,Zanzibar-Secret,987654\n");
const failed = {
  ...passed, status: "FAIL", title: "Business rule violation detected",
  trace: [{ step: "tables_loaded", ok: true, tables: 1, rows: 1, rule_id: null, verdict: null, reason: null }],
  results: [{ rule_id: "rule_1", rendered_text: "Sum of `amount` per `region` in `sales`.", evaluation: { status: "FAIL", title: "Business rule violation detected", summary: "s", detail: "d", error: null,
    assertions: [{ id: "a", name: "a", status: "FAIL", expected: "987654", actual: "1975308", truncated: false, total_affected: 1, evidence: [{ issue: "measure_mismatch", message: "m", entity: "Zanzibar-Secret", expected: "987654", actual: "1975308" }] }],
    counterexamples: { columns: ["region"], rows: [["Zanzibar-Secret"]], truncated: false, total_affected: 1 } } }],
};

const open = (page: import("@playwright/test").Page) => page.getByRole("button", { name: /^History/ }).click();
const dialog = (page: import("@playwright/test").Page) => page.getByRole("dialog");

async function runOnce(page: import("@playwright/test").Page) {
  const approve = page.getByRole("checkbox", { name: /Approve rule/ });
  if (!(await approve.isChecked())) await approve.check();
  await page.getByRole("button", { name: "Run verification" }).click();
}

test("runs are listed newest first, with data versions and no values from the data", async ({ page }) => {
  await page.route("**/api/v1/analysis/execute", (route) => route.fulfill({ json: failed }));
  await uploadAndPlan(page);
  await open(page);
  await expect(dialog(page)).toContainText("No verification has run yet.");
  await expect(dialog(page)).toContainText("This session only.");
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^History/ })).toBeFocused();

  await page.getByLabel("CSV files").setInputFiles(secret);
  await runOnce(page);
  await expect(result(page)).toContainText("FAIL");
  await page.getByLabel("CSV files").setInputFiles(sales);
  await expect(result(page)).toContainText("Computed from the previous data");
  await runOnce(page);
  await expect(result(page)).not.toContainText("Computed from the previous data");

  await open(page);
  const runs = dialog(page).locator("details");
  await expect(runs).toHaveCount(2);
  await runs.nth(0).locator("summary").click();
  await runs.nth(1).locator("summary").click();
  await expect(runs.nth(0)).toContainText("Run 2");
  await expect(runs.nth(0)).toContainText("Data v2");
  await expect(runs.nth(0)).toContainText("Same as the data loaded now");
  await expect(runs.nth(1)).toContainText("Data v1");
  await expect(runs.nth(1)).toContainText("Different from the data loaded now");
  await expect(runs.nth(1)).toContainText("Total amount per region?");
  await expect(runs.nth(1)).toContainText("1 finding");
  await expect(dialog(page)).not.toContainText(/Zanzibar|987654|1975308/);
  const stored = await page.evaluate(() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage));
  expect(stored).not.toMatch(/Zanzibar|sales|SELECT/);

  await dialog(page).getByRole("button", { name: "Clear history" }).click();
  await expect(dialog(page)).toContainText("No verification has run yet.");
});

test("demo and My data keep separate histories, and a reload clears them", async ({ page }) => {
  await uploadAndPlan(page);
  await runOnce(page);
  await expect(result(page)).toContainText("All approved rules satisfied");
  await nav(page, "Demo").click();
  await expect(page.getByRole("heading", { level: 1, name: "Demo" })).toBeVisible();
  await open(page);
  await expect(dialog(page)).toContainText("Demo history");
  await expect(dialog(page).locator("details")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await nav(page, "My data").click();
  await expect(page.getByRole("heading", { level: 1, name: "My data" })).toBeVisible();
  await open(page);
  await expect(dialog(page).locator("details")).toHaveCount(1);
  await page.reload();
  await open(page);
  await expect(dialog(page).locator("details")).toHaveCount(0);
});

test("rejected or unreachable runs are not recorded", async ({ page }) => {
  await page.route("**/api/v1/analysis/execute", (route) => route.fulfill({ status: 429, json: { status: "ERROR", title: "Too many requests", summary: "Slow down.", error: null } }));
  await uploadAndPlan(page);
  await runOnce(page);
  await expect(result(page)).toContainText("Too many requests");
  await open(page);
  await expect(dialog(page).locator("details")).toHaveCount(0);
});
