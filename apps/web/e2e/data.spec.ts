import type { DataProfileResponse, ProfiledColumn, ProfiledTable, Relationship } from "../app/components/dataTypes";
import { csv, expect, nav, open, result, test, uploadAndPlan } from "./fixtures";

const column = (name: string, changes: Partial<ProfiledColumn> = {}): ProfiledColumn => ({ name, detected_type: "integer", engine_type: "BIGINT", null_count: 0, distinct_count: 3, is_unique: false, min: "1", max: "3", range_withheld: false, ...changes });
const table = (name: string, columns: ProfiledColumn[], key: string): ProfiledTable => ({ name, row_count: 3, duplicate_row_count: 0, columns, key_candidates: [{ column: key, name_matches: true }] });
const link = (changes: Partial<Relationship>): Relationship => ({ id: "rel1", child_table: "orders", child_column: "customer_id", parent_table: "customers", parent_column: "customer_id", inferred_from: "Both columns are named customer_id.", status: "validated", cardinality: "many_to_one", matched_rows: 3, unmatched_rows: 0, missing_rows: 0, unreferenced_parents: 0, repeated_parent_keys: 0, ...changes });

const profile: DataProfileResponse = {
  status: "OK", truncated: false, error: null,
  tables: [
    table("customers", [column("customer_id", { is_unique: true }), column("ssn_number", { min: null, max: null, range_withheld: true })], "customer_id"),
    table("orders", [column("order_id", { is_unique: true }), column("customer_id", { null_count: 1 }), column("order_date", { detected_type: "date", engine_type: "VARCHAR", min: "2025-01-04", max: "2025-03-22" })], "order_id"),
    table("refunds", [column("refund_id"), column("order_id")], "refund_id"),
  ],
  relationships: [link({}), link({ id: "rel2", child_table: "refunds", child_column: "order_id", parent_table: "orders", parent_column: "order_id", status: "unverified", cardinality: null, repeated_parent_keys: 1, inferred_from: "Both columns are named order_id." })],
  warnings: [{ code: "missing_values", severity: "warning", table: "orders", column: "customer_id", count: 1, message: "1 of 3 row(s) in orders have no customer_id." }],
};

const files = [csv("customers.csv", "customer_id,ssn_number\n1,9\n"), csv("orders.csv", "order_id,customer_id,order_date\n1,1,2025-01-04\n"), csv("refunds.csv", "refund_id,order_id\n1,1\n")];

test.beforeEach(async ({ page }) => {
  await page.route("**/api/v1/data/profile", (route) => route.fulfill({ json: profile }));
});

async function upload(page: import("@playwright/test").Page) {
  await open(page, "/data");
  await page.getByLabel("CSV files").setInputFiles(files);
}

test("columns, types, ranges, key candidates and previews are shown per table", async ({ page }) => {
  await upload(page);
  await page.getByRole("main").locator("summary", { hasText: "orders" }).first().click();
  const columns = page.getByRole("region", { name: "Columns of orders" });
  await expect(columns).toContainText("date · stored as text");
  await expect(columns).toContainText("2025-01-04 to 2025-03-22");
  await expect(columns).toContainText("Likely key");
  await expect(columns).toContainText("points to customers");
  await expect(page.getByText("1 to check")).toBeVisible();
  await page.getByRole("radio", { name: "preview" }).check({ force: true });
  await expect(page.getByText("All rows shown · read in your browser")).toBeVisible();

  await page.getByRole("main").locator("summary", { hasText: "customers" }).first().click();
  await expect(page.getByRole("region", { name: "Columns of customers" })).toContainText("withheld");
});

test("checked and unconfirmed relationships look and read differently, and nothing can be approved", async ({ page }) => {
  await upload(page);
  const diagram = page.getByRole("img", { name: /Diagram of 3 tables and 2 suggested relationships/ });
  await expect(diagram).toBeVisible();
  await expect(diagram.locator('g[data-status="validated"] path')).not.toHaveAttribute("stroke-dasharray", /./);
  await expect(diagram.locator('g[data-status="unverified"] path')).toHaveAttribute("stroke-dasharray", "5 4");
  await expect(diagram.locator('g[data-status="unverified"]')).not.toContainText(/many|1/);

  const items = page.getByRole("listitem").filter({ hasText: "→" });
  await expect(items.nth(0)).toContainText("Checked against data");
  await expect(items.nth(0)).toContainText("Many orders rows to one customers row in this data.");
  await expect(items.nth(1)).toContainText("Inferred only, not confirmed");
  await expect(items.nth(1)).toContainText("repeats, so no direction can be confirmed");
  await expect(page.getByRole("main").getByRole("checkbox", { name: /relationship|approve/i })).toHaveCount(0);
  await expect(page.getByText("1 of 3 row(s) in orders have no customer_id.")).toBeVisible();
});

test("only table names and CSV text are sent, once for several files, with no AI request", async ({ page }) => {
  const sent: unknown[] = [];
  let planned = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/data/profile")) sent.push(request.postDataJSON());
    if (request.url().endsWith("/analysis/plan")) planned += 1;
  });
  await upload(page);
  await expect(page.getByRole("img", { name: /Diagram/ })).toBeVisible();
  expect(sent).toEqual([{ tables: files.map((file) => ({ name: file.name.replace(".csv", ""), csv: file.buffer.toString() })) }]);
  expect(planned).toBe(0);
  await nav(page, "Demo").click();
  await nav(page, "My data").click();
  await expect(page.getByRole("img", { name: /Diagram/ })).toBeVisible();   // kept, not refetched for the same tables
  expect(sent.filter((body) => JSON.stringify(body).includes("refunds"))).toHaveLength(1);
});

test("profiling works when AI is unavailable", async ({ page }) => {
  await page.route("**/api/v1/analysis/status", (route) => route.fulfill({ json: { ai_enabled: false, provider: null, model: null, message: "AI planning is not configured on this server." } }));
  await upload(page);
  await expect(page.getByRole("img", { name: /Diagram/ })).toBeVisible();
});

test("a profiling failure is retryable and does not block the rest", async ({ page }) => {
  let down = true;
  await page.route("**/api/v1/data/profile", (route) => (down ? route.fulfill({ status: 429, json: { status: "ERROR", error: { code: "RATE_LIMITED", message: "Too many evaluation requests. Try again shortly.", field: null } } }) : route.fallback()));
  await uploadAndPlan(page);
  await expect(page.getByText("Too many evaluation requests.")).toBeVisible();
  await page.getByRole("checkbox", { name: /Approve rule/ }).check();
  await page.getByRole("button", { name: "Run verification" }).click();
  await expect(result(page)).toContainText("All approved rules satisfied");
  down = false;
  await page.getByRole("button", { name: "Retry profiling" }).click();
  await expect(page.getByText("Too many evaluation requests.")).toHaveCount(0);
});

test("the diagram scrolls inside its frame on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await upload(page);
  await expect(page.getByRole("img", { name: /Diagram/ })).toBeVisible();
  expect(await page.evaluate("document.documentElement.scrollWidth - innerWidth")).toBeLessThanOrEqual(0);
});
