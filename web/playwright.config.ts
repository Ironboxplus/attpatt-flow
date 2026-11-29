import { defineConfig } from "@playwright/test";
import path from "node:path";

// The static export (web/out, `npm run build`) served by the backend's own server (flowgraph serve --static), the
// same way it runs when deployed.  Smoke tests serve the synthetic fixture (web/fixtures/data) by request
// interception; REAL=1 skips the interception and uses public/data (local only, screenshots gitignored).  The
// performance test (perf.spec.ts) serves the large generated fixture (e2e/.big, `npm run fixture:big`).
const port = Number(process.env.PORT ?? 3210);
const py = process.env.PYTHON ?? (process.platform === "win32" ? "python" : "python3");
const backend = path.resolve(__dirname, "..", "backend");
const data = process.env.REAL ? "public/data" : "fixtures/data";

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
  webServer: {
    command: `${py} -m flowgraph serve --host 127.0.0.1 --port ${port} --static out --data ${data}`,
    url: `http://127.0.0.1:${port}/build.json`,
    env: { PYTHONPATH: backend, PYTHONDONTWRITEBYTECODE: "1" },
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
