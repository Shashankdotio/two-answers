import { expect, open, test } from "./fixtures";

const background = "getComputedStyle(document.body).backgroundColor";

test("an explicit theme changes the page and survives a reload", async ({ page }) => {
  await open(page, "/demo");
  const html = page.locator("html");
  await expect(html).toHaveAttribute("data-theme", "light");
  const light = await page.evaluate(background);

  await page.getByTitle("Dark theme").click();
  await expect(html).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(background)).not.toBe(light);

  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("radio", { name: "Dark theme" })).toBeChecked();
});

test("the system theme follows the operating system", async ({ page }) => {
  await open(page, "/");
  await expect(page.getByRole("radio", { name: "System theme" })).toBeChecked();
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  await page.getByTitle("Light theme").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});
