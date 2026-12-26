import { defineConfig } from "@playwright/test";

// E2E_BASE_URL   test an already running server (for example a production build)
// E2E_BROWSER    path to an installed Chromium-based browser, instead of `npx playwright install chromium`
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  workers: 2,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  forbidOnly: Boolean(process.env.CI),
  reporter: "list",
  use: {
    baseURL,
    colorScheme: "light", // the opposite of the app, which must stay dark whatever the system prefers
    viewport: { width: 1280, height: 800 },
    trace: "retain-on-failure",
    launchOptions: { executablePath: process.env.E2E_BROWSER || undefined },
  },
  webServer: process.env.E2E_BASE_URL ? undefined : { command: "npm run dev", url: baseURL, reuseExistingServer: true },
});
