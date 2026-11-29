import { defineConfig } from "@playwright/test";
import path from "node:path";

// The static export (web/out, `npm run build`) served by the backend's own server (flowgraph serve --static), the
// same way it runs when deployed.  Smoke tests serve the synthetic fixture (web/fixtures/data) by request
// interception; REAL=1 skips the interception and uses public/data (local only, screenshots gitignored).  The
// performance tests (perf.spec.ts, mobile-perf.spec.ts) serve the large generated fixture (e2e/.big,
// `npm run fixture:big`).  Phones (plan 7.3): portrait 390 x 844 and 360 x 800, landscape 844 x 390, with touch.
const port = Number(process.env.PORT ?? 3210);
const py = process.env.PYTHON ?? (process.platform === "win32" ? "python" : "python3");
const backend = path.resolve(__dirname, "..", "backend");
const data = process.env.REAL ? "public/data" : "fixtures/data";
const MOBILE = /mobile.*\.spec\.ts/;
const phone = (width: number, height: number) => ({
  viewport: { width, height }, isMobile: true, hasTouch: true, deviceScaleFactor: 2,
});

export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1600, height: 960 },
    deviceScaleFactor: 1,
    channel: process.env.CI ? undefined : "chrome",
  },
  projects: [
    { name: "desktop", testIgnore: MOBILE },
    { name: "phone-390x844", testMatch: MOBILE, use: phone(390, 844) },
    { name: "phone-360x800", testMatch: /mobile\.spec\.ts/, use: phone(360, 800) },
    { name: "phone-844x390", testMatch: /mobile\.spec\.ts/, use: phone(844, 390) },
  ],
  webServer: {
    command: `${py} -m flowgraph serve --host 127.0.0.1 --port ${port} --static out --data ${data}`,
    url: `http://127.0.0.1:${port}/build.json`,
    env: { PYTHONPATH: backend, PYTHONDONTWRITEBYTECODE: "1" },
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
