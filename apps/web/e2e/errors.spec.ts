import { example, expect, open, regionPlan, result, test, unavailable, uploadAndPlan } from "./fixtures";

const failures = [
  { code: "AI_AUTH_FAILED", reason: "The server's AI provider key was rejected." },
  { code: "AI_RATE_LIMITED", reason: "The AI service is busy right now. Please try again in a minute." },
  { code: "AI_PROVIDER_ERROR", reason: "The AI service is temporarily unavailable." },
  { code: "AI_BUDGET_EXHAUSTED", reason: "Today's AI usage limit for this demo has been reached. Please try again tomorrow.", shown: "Today's AI planning limit has been reached. Please try again tomorrow." },
];

for (const { code, reason, shown } of failures) {
  test(`${code} shows the provider problem and nothing about the demo`, async ({ page }) => {
    await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: unavailable(code, reason) }));
    await uploadAndPlan(page);
    const main = page.getByRole("main");
    await expect(main.getByText(shown ?? reason)).toBeVisible();
    await expect(main).not.toContainText(/built-in example|demo/i);
    await expect(page.getByLabel("Analytical question")).toHaveValue("Total amount per region?"); // nothing lost
    await expect(page.getByRole("button", { name: "Generate plan" })).toBeEnabled();
    await main.getByRole("button", { name: "Use a manual rule" }).click();
    await expect(page.getByLabel("Business rule")).toBeVisible();
  });
}

test("AI turned off on the server disables planning up front", async ({ page }) => {
  await page.route("**/api/v1/analysis/status", (route) => route.fulfill({ json: { ai_enabled: false, provider: null, model: null, message: "AI planning is not configured on this server." } }));
  await open(page, "/data");
  await expect(page.getByText("AI planning is not configured on this server.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Generate plan" })).toBeDisabled();
  await expect(page.getByRole("main")).not.toContainText(/built-in example/i);
});

test("an unreachable planning service can be retried", async ({ page }) => {
  await page.route("**/api/v1/analysis/plan", (route) => route.abort(), { times: 1 });
  await uploadAndPlan(page);
  await expect(page.getByText("The planning service could not be reached.")).toBeVisible();
  await page.getByRole("button", { name: "Generate plan" }).click();
  await expect(page.getByRole("heading", { name: "Plan", exact: true })).toBeVisible();
  await expect(page.getByText("The planning service could not be reached.")).toHaveCount(0);
});

test("a rate-limited verification is an ERROR, not a crash or a pass", async ({ page }) => {
  // The request guard answers without a `results` list.
  await page.route("**/api/v1/analysis/execute", (route) => route.fulfill({ status: 429, json: { status: "ERROR", title: "Too many requests", summary: "Please slow down.", detail: "", assertions: [], error: { code: "RATE_LIMITED", message: "Please slow down.", field: null } } }));
  await uploadAndPlan(page);
  await page.getByRole("checkbox", { name: /Approve rule/ }).check();
  await page.getByRole("button", { name: "Run verification" }).click();
  await expect(result(page)).toContainText("ERROR");
  await expect(result(page)).toContainText("Too many requests");
  await expect(result(page)).not.toContainText("PASS");
});

test("the demo explains a failed load and recovers", async ({ page }) => {
  let down = true;
  await page.route("**/api/v1/analysis/example", (route) => (down ? route.abort() : route.fallback()));
  await open(page, "/demo");
  await expect(page.getByRole("heading", { name: "The demo could not be loaded" })).toBeVisible();
  down = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: example.question })).toBeVisible();
});

for (const type of ["group_aggregate", "multi_table_aggregate"]) {
  test(`${type}: a rule stays approvable, and the run waits for the SQL to be fixed`, async ({ page }) => {
    const problem = "The query output is missing the grouping key `region`.";
    let runs = 0;
    page.on("request", (request) => { if (request.url().endsWith("/analysis/execute")) runs += 1; });
    await page.route("**/api/v1/analysis/plan", (route) => route.fulfill({ json: { ...regionPlan, status: "NEEDS_ATTENTION", rules: [{ ...regionPlan.rules[0], type, problems: [problem] }] } }));
    await uploadAndPlan(page);
    await expect(page.getByText("Proposed SQL needs a fix")).toBeVisible();
    await expect(page.getByText(problem.replace(/`/g, ""), { exact: true })).toBeVisible(); // identifiers render as code

    const approve = page.getByRole("checkbox", { name: /Approve rule/ });
    const run = page.getByRole("button", { name: "Run verification" });
    await expect(approve).toBeEnabled();
    await approve.check();
    await expect(run).toBeDisabled();
    await expect(page.getByText("Fix the proposed SQL as described under Issues to run it.")).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Generated SQL" })).toHaveText(regionPlan.sql!); // not rewritten
    expect(runs).toBe(0);

    await page.getByRole("textbox", { name: "Generated SQL" }).click();
    await page.keyboard.press("ControlOrMeta+End");
    await page.keyboard.type(" ORDER BY region");
    await expect(run).toBeEnabled();
    await run.click();
    await expect(result(page)).toContainText("All approved rules satisfied");
    expect(runs).toBe(1);
  });
}
