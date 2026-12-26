import type { Page } from "@playwright/test";
import { expect, open, result, test, uploadAndPlan } from "./fixtures";

/** Every solid background on the page that is brighter than a mid grey, apart from small accents such as buttons and marks. */
const brightAreas = (page: Page) => page.evaluate(() => {
  const found: string[] = [];
  document.querySelectorAll("*").forEach((element) => {
    const { backgroundColor } = getComputedStyle(element);
    const [r, g, b, alpha = 1] = (backgroundColor.match(/[\d.]+/g) ?? []).map(Number);
    const box = element.getBoundingClientRect();
    if (alpha > 0.5 && 0.2126 * r + 0.7152 * g + 0.0722 * b > 110 && box.width * box.height > 2500) found.push(`${element.tagName}.${element.className}: ${backgroundColor}`);
  });
  return found;
});

for (const system of ["light", "dark"] as const) {
  test(`the app is dark when the system prefers ${system} and "light" was stored earlier`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: system });
    await page.addInitScript(() => localStorage.setItem("twoanswers-theme", "light"));
    for (const path of ["/", "/demo", "/data", "/nowhere"]) {
      await open(page, path);
      expect(await page.evaluate(() => { const style = getComputedStyle(document.documentElement); return [style.colorScheme, getComputedStyle(document.body).backgroundColor]; })).toEqual(["dark", "rgb(6, 20, 27)"]);
      expect(await brightAreas(page)).toEqual([]);
      await expect(page.getByRole("radio", { name: /theme/i })).toHaveCount(0);
      await expect(page.getByTitle(/theme/i)).toHaveCount(0);
    }
  });
}

test("forms, results, the history dialog and the editor's search panel are dark", async ({ page }) => {
  await uploadAndPlan(page);
  await page.getByRole("checkbox", { name: /Approve rule/ }).check();
  await page.getByRole("button", { name: "Run verification" }).click();
  await expect(result(page)).toContainText("All approved rules satisfied");
  await page.getByRole("textbox", { name: "Generated SQL" }).click();
  await page.keyboard.press("ControlOrMeta+f");
  await expect(page.locator(".cm-search")).toBeVisible();
  expect(await page.locator(".cm-search .cm-button").first().evaluate((element) => { const style = getComputedStyle(element); return [style.backgroundImage, style.backgroundColor]; })).toEqual(["none", "rgb(28, 47, 60)"]);
  expect((await page.locator(".cm-search input[type=checkbox]").first().boundingBox())!.width).toBeGreaterThanOrEqual(14);
  expect(await brightAreas(page)).toEqual([]);

  await page.getByRole("button", { name: /^History/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(await brightAreas(page)).toEqual([]);
  await page.getByRole("button", { name: "Close", exact: true }).click();

  await page.getByRole("radio", { name: "Manual rule" }).check();
  await expect(page.getByLabel("Business rule")).toBeVisible();
  expect(await page.getByLabel("Source table").evaluate((element) => getComputedStyle(element).colorScheme)).toBe("dark"); // its native option list too
  expect(await brightAreas(page)).toEqual([]);
});
