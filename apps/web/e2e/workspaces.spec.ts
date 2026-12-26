import { csv, example, expect, nav, open, result, sales, test, uploadAndPlan } from "./fixtures";

test.describe("Demo and My data are separate", () => {
  test("the start page leads to each workspace", async ({ page }) => {
    await open(page, "/");
    await page.getByRole("link", { name: "Explore with a demo" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Demo" })).toBeVisible();
    await open(page, "/");
    await page.getByRole("link", { name: "Analyze your own data" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "My data" })).toBeVisible();
  });

  test("the demo is guided: no uploads, AI prompt or manual rule", async ({ page }) => {
    await open(page, "/demo");
    await expect(page.getByRole("heading", { name: example.question })).toBeVisible();
    await expect(page.getByRole("button", { name: "Try a common mistake" })).toBeVisible();
    await expect(page.getByText("Manual rule")).toHaveCount(0);
    await expect(page.getByLabel("Business rule")).toHaveCount(0);
    await expect(page.getByLabel("CSV files")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Generate plan" })).toHaveCount(0);
  });

  test("My data starts empty after the demo was used", async ({ page }) => {
    await open(page, "/demo");
    await expect(page.getByText("order_items").first()).toBeVisible();
    await nav(page, "My data").click();
    await expect(page.getByText("Drop CSV files here")).toBeVisible();
    await expect(page.getByLabel("Analytical question")).toHaveValue("");
    await expect(page.getByRole("checkbox", { name: /Share a few example values/ })).not.toBeChecked();
    await expect(page.locator("body")).not.toContainText(/order_items|built-in example|common mistake|paid revenue/i);

    await page.getByRole("radio", { name: "Manual rule" }).check({ force: true });
    await expect(page.getByLabel("Business rule")).toHaveValue("");
    await expect(page.getByRole("textbox", { name: "SQL query" })).toHaveText("SELECT …"); // placeholder only
  });
});

test.describe("Manual rule", () => {
  test("says the result key must hold the entity key's own IDs", async ({ page }) => {
    await open(page, "/data");
    await page.getByRole("radio", { name: "Manual rule" }).check({ force: true });
    const requirement = /Result key must contain the same entity IDs as the selected Entity key, not a related or parent ID\./;
    await expect(page.getByText(requirement)).toBeVisible();
    await expect(page.getByLabel("Entity key")).toHaveAccessibleDescription(requirement);
    await expect(page.getByLabel("Result key")).toHaveAccessibleDescription(requirement);
  });
});

test.describe("CSV upload", () => {
  test("warns against sensitive data before and after adding files, in My data only", async ({ page }) => {
    const warning = page.getByText(/no passwords, personal identifiers, financial account details, health records or confidential business data/);
    await open(page, "/data");
    await expect(warning).toBeVisible();
    await page.getByLabel("CSV files").setInputFiles(sales);
    await expect(page.getByRole("button", { name: "Remove sales" })).toBeVisible();
    await expect(warning).toBeVisible();
    await open(page, "/demo");
    await expect(page.getByRole("heading", { name: example.question })).toBeVisible();
    await expect(warning).toHaveCount(0);
  });

  test("keeps every file from one selection and reports the invalid one", async ({ page }) => {
    let sent: unknown;
    await page.route("**/api/v1/analysis/plan", async (route) => { sent = route.request().postDataJSON(); await route.fallback(); });
    await open(page, "/data");
    await page.getByLabel("CSV files").setInputFiles([sales, csv("stores.csv", "store_id,region\n1,North\n"), csv("broken.csv", "a,b\n1\n")]);
    const main = page.getByRole("main");
    await expect(main.getByText("sales", { exact: true })).toBeVisible();
    await expect(main.getByText("stores", { exact: true })).toBeVisible();
    await expect(main.getByRole("alert")).toContainText("broken.csv: Data row 1 has a different number of columns.");

    await page.getByLabel("Analytical question").fill("Total amount per region?");
    await page.getByRole("button", { name: "Generate plan" }).click();
    await expect(page.getByRole("heading", { name: "Plan", exact: true })).toBeVisible();
    expect(sent).toEqual({ question: "Total amount per region?", share_samples: false, tables: [{ name: "sales", csv: sales.buffer.toString() }, { name: "stores", csv: "store_id,region\n1,North\n" }] });
  });

  test("a second upload adds to the first", async ({ page }) => {
    await open(page, "/data");
    await page.getByLabel("CSV files").setInputFiles(sales);
    await expect(page.getByRole("button", { name: "Remove sales" })).toBeVisible();
    await page.getByLabel("CSV files").setInputFiles(csv("stores.csv", "store_id,region\n1,North\n"));
    await expect(page.getByRole("button", { name: "Remove stores" })).toBeVisible();
    await page.getByRole("button", { name: "Remove sales" }).click();
    await expect(page.getByRole("button", { name: "Remove sales" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Remove stores" })).toBeVisible();
  });
});

test.describe("Verdicts", () => {
  test("editing the SQL marks the verdict out of date until it is run again", async ({ page }) => {
    await uploadAndPlan(page);
    await page.getByRole("checkbox", { name: /Approve rule/ }).check();
    await page.getByRole("button", { name: "Run verification" }).click();
    await expect(result(page)).toContainText("All approved rules satisfied");
    const outdated = page.getByText("Changed since this run: the SQL.");
    await expect(outdated).toHaveCount(0);

    await page.getByRole("textbox", { name: "Generated SQL" }).click();
    await page.keyboard.press("ControlOrMeta+End");
    await page.keyboard.type(" LIMIT 1");
    await expect(outdated).toBeVisible();

    const request = page.waitForRequest("**/api/v1/analysis/execute");
    await page.getByRole("button", { name: "Run verification" }).click();
    expect((await request).postDataJSON().sql).toMatch(/LIMIT 1$/);
    await expect(outdated).toHaveCount(0);
    await expect(result(page)).toContainText("All approved rules satisfied");
  });

  test("swapping in the demo mistake clears the demo verdict", async ({ page }) => {
    await open(page, "/demo");
    await page.getByRole("checkbox", { name: /Approve rule/ }).check();
    await page.getByRole("button", { name: "Run verification" }).click();
    await expect(result(page)).toContainText("All approved rules satisfied");
    await page.getByRole("button", { name: "Try a common mistake" }).click();
    await expect(result(page)).toHaveCount(0);
  });

  test("changing the data keeps the verdict, marked as computed from the previous data", async ({ page }) => {
    await uploadAndPlan(page);
    await page.getByRole("checkbox", { name: /Approve rule/ }).check();
    await page.getByRole("button", { name: "Run verification" }).click();
    await expect(result(page)).toContainText("All approved rules satisfied");
    await page.getByLabel("CSV files").setInputFiles(csv("stores.csv", "store_id,region\n1,North\n"));
    await expect(result(page)).toContainText("Computed from the previous data");
    await expect(result(page)).toContainText("Previous result");
  });
});

test("moving between workspaces keeps each session", async ({ page }) => {
  await uploadAndPlan(page);
  await page.getByRole("checkbox", { name: /Approve rule/ }).check();
  await page.getByRole("button", { name: "Run verification" }).click();
  await expect(result(page)).toContainText("All approved rules satisfied");

  await nav(page, "Demo").click();
  await expect(page.getByRole("textbox", { name: "Generated SQL" })).toContainText("paid_revenue");
  await expect(page.getByRole("checkbox", { name: /Approve rule/ })).not.toBeChecked();
  await expect(result(page)).toHaveCount(0);
  await page.getByRole("button", { name: "Try a common mistake" }).click();

  await nav(page, "My data").click();
  await expect(page.getByLabel("Analytical question")).toHaveValue("Total amount per region?");
  await expect(page.getByRole("button", { name: "Remove sales" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Generated SQL" })).toContainText("FROM sales");
  await expect(page.getByRole("checkbox", { name: /Approve rule/ })).toBeChecked();
  await expect(result(page)).toContainText("All approved rules satisfied");

  await page.goBack();
  await expect(page.getByRole("button", { name: "Restore the correct SQL" })).toBeVisible();
});
