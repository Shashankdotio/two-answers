import { example, expect, nav, open, result, test, uploadAndPlan } from "./fixtures";

test("the landing page states the purpose and the four stages", async ({ page }) => {
  await open(page, "/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Your SQL runs. But is it right?");
  await expect(page.getByRole("main").getByRole("listitem").getByRole("heading")).toHaveText(["Data", "Question", "Review", "Verify"]);
});

test("breadcrumbs lead back to the landing page without losing the session", async ({ page }) => {
  await uploadAndPlan(page);
  await page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", { name: "Home" }).click();
  await page.getByRole("link", { name: "Continue with 1 table" }).click();
  await expect(page.getByLabel("Analytical question")).toHaveValue("Total amount per region?");
});

test("the sidebar collapses, keeps its links named, and stays collapsed after a reload", async ({ page }) => {
  await open(page, "/demo");
  await expect(page.getByRole("heading", { name: example.question })).toBeVisible();
  const width = async () => (await nav(page, "Demo").boundingBox())!.width;
  const before = await width();
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await expect.poll(width).toBeLessThan(before / 3);
  await expect(page.getByRole("heading", { name: "Tables" })).toBeHidden();

  await page.reload();
  await expect(page.getByRole("button", { name: "Expand sidebar" })).toHaveAttribute("aria-expanded", "false");
  await nav(page, "My data").click();
  await expect(page.getByRole("heading", { level: 1, name: "My data" })).toBeVisible();

  await page.getByRole("link", { name: "TwoAnswers home" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("But is it right?");
  await page.goBack();
  await page.getByRole("button", { name: "Expand sidebar" }).click();
  await expect(page.getByRole("heading", { name: "Tables" })).toBeVisible();
});

test("the result panel appears with a run and can be hidden and reopened", async ({ page }) => {
  await open(page, "/demo");
  await page.getByRole("checkbox", { name: /Approve rule/ }).check();
  await expect(result(page)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /result/i })).toHaveCount(0);

  const run = page.getByRole("button", { name: "Run verification" });
  await run.click();
  await expect(result(page)).toContainText("All approved rules satisfied");
  await page.getByRole("button", { name: "Hide result" }).click();
  await expect(result(page)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Show result/ })).toContainText("PASS");

  // An edited query must not keep advertising the old verdict.
  await page.getByRole("textbox", { name: "Generated SQL" }).click();
  await page.keyboard.type(" ");
  await expect(page.getByRole("button", { name: /Show result/ })).toContainText("Out of date");
  await run.click();
  await expect(result(page)).toContainText("All approved rules satisfied");
});

test("the landing page's two columns do not collide on a small laptop", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await open(page, "/");
  const button = (await page.getByRole("link", { name: "Explore with a demo" }).boundingBox())!;
  const picture = (await page.getByRole("img", { name: /Example from the demo/ }).boundingBox())!;
  expect(button.x + button.width).toBeLessThan(picture.x);
});

test("the landing page fits a phone without being cut off", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, "/");
  for (const target of [page.getByRole("link", { name: "Analyze your own data" }), page.getByRole("img", { name: /Example from the demo/ }), page.getByRole("main").getByRole("paragraph").first()]) {
    const box = (await target.boundingBox())!;
    expect(box.x + box.width).toBeLessThanOrEqual(390);
  }
});
