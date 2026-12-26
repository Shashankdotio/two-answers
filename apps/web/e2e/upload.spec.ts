import { csv, expect, open, test } from "./fixtures";

// The limit is fixed at build time. Run with E2E_UPLOAD_LIMIT=4000000 against a build made with
// VERCEL=1 to test the hosted behaviour; otherwise the local behaviour is tested.
const hosted = Boolean(process.env.E2E_UPLOAD_LIMIT);
const table = (name: string, bytes: number) => csv(`${name}.csv`, "a,b\n" + `1,${"x".repeat(994)}\n`.repeat(Math.ceil(bytes / 997)));

test.describe("local build", () => {
  test.skip(hosted, "this build has a hosted upload limit");

  test("files over 4 MB are still accepted and sent", async ({ page }) => {
    await open(page, "/data");
    await expect(page.getByText("on this hosted version")).toHaveCount(0);
    const sent = page.waitForRequest("**/api/v1/data/profile");
    await page.getByLabel("CSV files").setInputFiles([table("first", 2_600_000), table("second", 2_600_000)]);
    expect(Buffer.byteLength((await sent).postData()!)).toBeGreaterThan(5_000_000);
    await expect(page.getByRole("button", { name: "Remove second" })).toBeVisible();
  });
});

test.describe("hosted build", () => {
  test.skip(!hosted, "needs a build made with VERCEL=1");

  test("refuses what would not fit, says why, and never sends more than the platform allows", async ({ page }) => {
    const sizes: number[] = [];
    page.on("request", (request) => { if (request.method() === "POST") sizes.push(Buffer.byteLength(request.postData() ?? "")); });
    await open(page, "/data");
    await expect(page.getByText("Up to 4 MB in total on this hosted version.")).toBeVisible();

    await page.getByLabel("CSV files").setInputFiles(table("huge", 4_500_000));
    await expect(page.getByRole("main").getByRole("alert")).toContainText("huge.csv: Not added. This hosted version accepts up to 4 MB");
    await expect(page.getByRole("button", { name: /^Remove/ })).toHaveCount(0);
    expect(sizes).toEqual([]);

    // Each fits alone; together they do not.
    await page.getByLabel("CSV files").setInputFiles([table("first", 2_600_000), table("second", 2_600_000)]);
    await expect(page.getByRole("button", { name: "Remove first" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Remove second" })).toHaveCount(0);
    await expect(page.getByRole("main").getByRole("alert")).toContainText("second.csv: Not added.");

    // Replacing a table counts its new size, not both.
    await page.getByLabel("CSV files").setInputFiles(table("first", 3_500_000));
    await expect(page.getByRole("main").getByRole("alert")).toHaveCount(0);

    // Pasting goes through the same check.
    await page.getByRole("button", { name: "Paste CSV" }).click();
    await page.getByLabel("Table name").fill("pasted");
    await page.getByLabel("CSV text").fill("a,b\n" + `1,${"x".repeat(994)}\n`.repeat(700));
    await page.getByRole("button", { name: "Add table" }).click();
    await expect(page.getByRole("main").getByRole("alert")).toContainText("Not added.");

    await expect.poll(() => sizes.length).toBeGreaterThan(0);
    expect(Math.max(...sizes)).toBeLessThan(4_500_000);
  });
});
