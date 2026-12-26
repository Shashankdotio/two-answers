import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import type { DataProfileResponse, ProfiledColumn } from "../app/components/dataTypes";
import { expect, open, result, sales, test, uploadAndPlan } from "./fixtures";

async function audit(page: Page) {
  // Measure the settled page: wait for every finite animation (loading pulses never end).
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => Number.isFinite(a.effect?.getComputedTiming().endTime as number)).map((a) => a.finished.catch(() => null))));
  const found = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  expect(found.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`)).toEqual([]);
}

const column = (name: string): ProfiledColumn => ({ name, detected_type: "integer", engine_type: "BIGINT", null_count: 0, distinct_count: 2, is_unique: true, min: "1", max: "2", range_withheld: false });
const tables = ["customers", "orders", "order_items", "sales"].map((name) => ({ name, row_count: 2, duplicate_row_count: 0, columns: [column("customer_id"), column("order_id")], key_candidates: [] }));
const profile: DataProfileResponse = {
  status: "OK", truncated: false, error: null, tables, warnings: [],
  relationships: [["orders", "customer_id", "customers"], ["order_items", "order_id", "orders"]].map(([child, key, parent], i) => ({ id: `rel${i}`, child_table: child, child_column: key, parent_table: parent, parent_column: key, inferred_from: "Same name.", status: "validated" as const, cardinality: "many_to_one" as const, matched_rows: 2, unmatched_rows: 0, missing_rows: 0, unreferenced_parents: 0, repeated_parent_keys: 0 })),
};

for (const scheme of ["light", "dark"] as const) {
  test.describe(`${scheme} theme`, () => {
    test.use({ colorScheme: scheme });

    test("landing and demo pass automated checks", async ({ page }) => {
      await open(page, "/");
      await audit(page);
      await open(page, "/demo");
      await expect(page.getByRole("button", { name: "Run verification" })).toBeVisible();
      await audit(page);
    });

    test("data, plan, result and history pass automated checks", async ({ page }) => {
      await page.route("**/api/v1/data/profile", (route) => route.fulfill({ json: profile }));
      await uploadAndPlan(page);
      await page.locator("main summary", { hasText: "sales" }).first().click();
      await audit(page);
      await page.getByRole("checkbox", { name: /Approve rule/ }).check();
      await page.getByRole("button", { name: "Run verification" }).click();
      await expect(result(page)).toContainText("All approved rules satisfied");
      await audit(page);
      await page.getByRole("button", { name: /^History/ }).click();
      await audit(page);
    });
  });
}

test("Tab leaves the SQL editor", async ({ page }) => {
  await uploadAndPlan(page);
  const editor = page.getByRole("textbox", { name: "Generated SQL" });
  await editor.click();
  await page.keyboard.press("Tab");
  await expect(editor).not.toBeFocused();
});

test("a rule can be approved and run with the keyboard alone", async ({ page }) => {
  await uploadAndPlan(page);
  await page.getByRole("checkbox", { name: /Approve rule/ }).focus();
  await page.keyboard.press("Space");
  await page.getByRole("button", { name: "Run verification" }).focus();
  await page.keyboard.press("Enter");
  await expect(result(page)).toContainText("All approved rules satisfied");
});

test("removing a table keeps focus in the data section, and pages are titled", async ({ page }) => {
  await open(page, "/data");
  await expect(page).toHaveTitle("My data — TwoAnswers");
  await page.getByLabel("CSV files").setInputFiles(sales);
  await page.getByRole("button", { name: "Remove sales" }).press("Enter");
  await expect(page.getByRole("button", { name: "Paste CSV" })).toBeFocused();
});

for (const [name, width, height] of [["phone", 390, 844], ["tablet", 768, 1024], ["laptop", 1024, 768], ["desktop", 1440, 900]] as const) {
  test(`${name}: nothing is cut off and the diagram fits`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.route("**/api/v1/data/profile", (route) => route.fulfill({ json: profile }));
    await uploadAndPlan(page);
    await page.getByRole("checkbox", { name: /Approve rule/ }).check();
    await page.getByRole("button", { name: "Run verification" }).click();
    await expect(result(page)).toContainText("All approved rules satisfied");
    const diagram = page.getByRole("region", { name: "Relationship diagram" });
    await expect.poll(() => diagram.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    if (name === "phone") await expect(diagram).toHaveAttribute("data-layout", "stacked");
    if (name === "laptop") await expect(diagram).toHaveAttribute("data-layout", "columns");
    // Bringing the result into view must move the work area only, never the app frame.
    if (width >= 768) expect(await page.evaluate("document.documentElement.scrollHeight - innerHeight")).toBeLessThanOrEqual(0);
    if (width >= 768) expect((await page.getByRole("complementary", { name: "Sidebar" }).boundingBox())!.y).toBe(0);
    expect(await page.evaluate("document.querySelector('main').scrollWidth - document.querySelector('main').clientWidth")).toBeLessThanOrEqual(1);
  });
}
