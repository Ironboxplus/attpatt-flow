import { defineConfig } from "@playwright/test";

// Smoke test on the synthetic fixture (web/fixtures/data, served by request interception) against `next start`.
// REAL=1 skips the interception and uses whatever snapshot is in public/data (local only, screenshots gitignored).
const port = Number(process.env.PORT ?? 3210);

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${port}`,
    viewport: { width: 1600, height: 960 },
    deviceScaleFactor: 1,
    channel: process.env.CI ? undefined : "chrome",
  },
  webServer: {
    command: `npx next start -p ${port}`,
    url: `http://localhost:${port}`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
