import type { Page } from "@playwright/test";
import type { VerificationResponse } from "../app/components/analysisTypes";
import { audit, expect, open, passed, result, test } from "./fixtures";

const tour = (page: Page) => page.getByRole("dialog");
const press = (page: Page, name: string) => tour(page).getByRole("button", { name }).click();
const run = (page: Page) => page.getByRole("button", { name: "Run verification" });
const failed: VerificationResponse = { ...passed, status: "FAIL", title: "Business rule violation detected", summary: "The query result differs from what an approved rule requires." };

test.use({ firstVisit: true });

test("the tour goes from the data to a real PASS and FAIL, and does nothing for the visitor", async ({ page }) => {
  const calls: string[] = [];
  page.on("request", (request) => { if (request.method() === "POST" && !request.url().endsWith("/data/profile")) calls.push(new URL(request.url()).pathname); });
  await page.route("**/api/v1/analysis/execute", (route) => route.fulfill({ json: route.request().postDataJSON().sql.includes("JOIN") ? failed : passed }));
  await open(page, "/demo");
  await expect(tour(page)).toContainText("Step 1 of 4");
  await expect(tour(page).getByRole("button", { name: "Back" })).toHaveCount(0);

  // The page underneath keeps working.
  await page.getByRole("main").locator("summary", { hasText: "order_items" }).click();
  await expect(page.getByRole("region", { name: "Data table" })).toBeVisible();

  await press(page, "Next");
  await expect(tour(page)).toContainText("Step 2 of 4");
  await press(page, "Next");
  await expect(tour(page)).toContainText("Step 3 of 4");
  await press(page, "Back");
  await expect(tour(page)).toContainText("Step 2 of 4");
  await press(page, "Next");
  await press(page, "Next");
  await expect(tour(page)).toContainText("Step 4 of 4");
  await expect(tour(page)).toContainText("Approve the rule");
  await expect(page.getByRole("checkbox", { name: /Approve rule/ })).not.toBeChecked();
  await expect(run(page)).toBeDisabled();
  expect(calls).toEqual([]);

  await page.getByRole("checkbox", { name: /Approve rule/ }).check();
  await expect(tour(page)).toContainText("Run the verification");
  await run(page).click();
  await expect(tour(page)).toContainText("PASS: the answers match");
  await press(page, "Show me a FAIL");
  await expect(tour(page)).toContainText("Now run the flawed query");
  await expect(result(page)).toHaveCount(0);
  await run(page).click();
  await expect(tour(page)).toContainText("FAIL: the answers differ");
  await expect(result(page)).toContainText("FAIL");
  await press(page, "Finish");
  await expect(tour(page)).toHaveCount(0);
  await expect(page.getByTestId("tour-spotlight")).toHaveCount(0);
  expect(calls).toEqual(["/api/v1/analysis/execute", "/api/v1/analysis/execute"]); // never the AI
});

test("a skipped tour stays away and can be restarted; Escape closes it", async ({ page }) => {
  await open(page, "/demo");
  await press(page, "Skip tour");
  await expect(tour(page)).toHaveCount(0);

  await page.reload();
  await expect(page.getByRole("button", { name: "Take the tour" })).toBeVisible();
  await page.waitForTimeout(300);
  await expect(tour(page)).toHaveCount(0);

  await page.getByRole("button", { name: "Take the tour" }).click();
  await expect(tour(page)).toContainText("Step 1 of 4");
  await page.keyboard.press("Escape");
  await expect(tour(page)).toHaveCount(0);
});

test("a visitor who leaves in the middle is not interrupted again", async ({ page }) => {
  await open(page, "/demo");
  await press(page, "Next");
  await page.reload();
  await expect(page.getByRole("button", { name: "Take the tour" })).toBeVisible();
  await page.waitForTimeout(300);
  await expect(tour(page)).toHaveCount(0);
});

test("every step passes automated accessibility checks", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open(page, "/demo");
  for (let step = 1; step <= 4; step += 1) {
    await expect(tour(page)).toContainText(`Step ${step} of 4`);
    await audit(page);
    if (step < 4) await press(page, "Next");
  }
});

for (const [width, height] of [[390, 844], [768, 1024], [1024, 768], [1440, 900]]) {
  test(`${width}px: the card stays on screen and never covers the run button`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await open(page, "/demo");
    const check = async () => {
      await expect(page.getByTestId("tour-spotlight").locator("path")).not.toHaveCount(1); // the dimming and at least one highlight
      await page.waitForTimeout(150);
      const card = (await tour(page).boundingBox())!;
      expect(card.x).toBeGreaterThanOrEqual(0);
      expect(card.y).toBeGreaterThanOrEqual(0);
      expect(card.x + card.width).toBeLessThanOrEqual(width);
      expect(card.y + card.height).toBeLessThanOrEqual(height);
      const button = await run(page).boundingBox();
      if (button && button.y > height / 2) expect(card.y + card.height <= button.y || card.x + card.width <= button.x || card.x >= button.x + button.width).toBe(true);
    };
    for (let step = 1; step <= 4; step += 1) { await check(); if (step < 4) await press(page, "Next"); }
    await page.getByRole("checkbox", { name: /Approve rule/ }).check();
    await check();
    await run(page).click();
    await expect(tour(page)).toContainText("PASS: the answers match");
    await check();
  });
}
