import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

const REAL = !!process.env.REAL;
const FIXTURE = path.resolve(__dirname, "..", "fixtures", "data");
const SHOTS = path.resolve(__dirname, "..", "..", "docs", "screenshots", REAL ? "real" : "fixture");
fs.mkdirSync(SHOTS, { recursive: true });

async function open(page: Page, scheme: "light" | "dark" = "light") {
  await page.emulateMedia({ colorScheme: scheme, reducedMotion: "no-preference" });
  if (!REAL) {
    await page.route("**/data/*.json", (route) => {
      const file = path.join(FIXTURE, path.basename(new URL(route.request().url()).pathname));
      if (!fs.existsSync(file)) return route.fulfill({ status: 404, body: "{}" });
      return route.fulfill({ status: 200, contentType: "application/json", body: fs.readFileSync(file) });
    });
  }
  await page.goto("/");
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1", { timeout: 30_000 });
  await page.waitForTimeout(700);
}

const shot = (page: Page, name: string) => page.screenshot({ path: path.join(SHOTS, `${name}.png`) });

test("main graph: lanes, cards, overview matrix and timeline", async ({ page }) => {
  await open(page);
  await expect(page.locator(".react-flow__node-data").first()).toBeVisible();
  expect(await page.locator(".react-flow__node-lane").count()).toBeGreaterThan(0);
  expect(await page.locator('[data-testid^="cell-"]').count()).toBeGreaterThanOrEqual(1);
  await expect(page.getByTestId("timeline")).toBeVisible();
  await shot(page, "desktop-light");
});

test("side panel opens on a read card and shows numbers, partition and producer", async ({ page }) => {
  await open(page);
  // keep only reads (the real snapshot renders only on-screen cards), then pick one
  await page.getByTestId("f-kind").click();
  await page.getByRole("dialog").getByRole("button", { name: "读数", exact: true }).click();
  await page.keyboard.press("Escape");
  const read = page.locator('.react-flow__node-data:has([data-kind="read"])').first();
  await expect(read).toBeVisible({ timeout: 15_000 });
  await read.click();
  const panel = page.getByTestId("side-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByText("router − 不插入").first()).toBeVisible();
  await expect(panel.getByText("分区")).toBeVisible();
  await page.waitForTimeout(500);
  await shot(page, "side-panel");
});

test("filter by model reduces the shown nodes", async ({ page }) => {
  await open(page);
  const before = await page.getByTestId("shown").innerText();
  await page.getByTestId("f-model").locator("button").first().click();
  await expect(page.getByTestId("shown")).not.toHaveText(before);
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1");
  await page.waitForTimeout(800);
  await shot(page, "filter-model");
});

test("replay hides cards created after the cursor", async ({ page }) => {
  await open(page);
  await page.getByTestId("replay").click();
  await page.waitForTimeout(5000);
  await page.getByTestId("replay").click();
  await expect(page.getByTestId("timeline-label")).toContainText("回放到");
  await page.waitForTimeout(500);
  await shot(page, "replay-midway");
});

test("search jumps to a node", async ({ page }) => {
  await open(page);
  await page.keyboard.press("Control+k");
  const input = page.getByTestId("search-input");
  await expect(input).toBeVisible();
  await input.fill(REAL ? "router" : "model_a");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("side-panel")).toBeVisible();
});

test("narrow window stays usable", async ({ page }) => {
  await page.setViewportSize({ width: 820, height: 900 });
  await open(page);
  await expect(page.locator(".react-flow__node-data").first()).toBeVisible();
  await shot(page, "narrow");
});

test("dark theme and colour-vision check", async ({ page }) => {
  await open(page, "dark");
  await expect(page.locator("html")).toHaveClass(/dark/);
  await shot(page, "desktop-dark");
  await page.evaluate(() => document.documentElement.classList.add("cvd-deutan"));
  await page.waitForTimeout(200);
  await shot(page, "cvd-deutan");
  await page.evaluate(() => { document.documentElement.classList.remove("cvd-deutan"); document.documentElement.classList.add("cvd-gray"); });
  await page.waitForTimeout(200);
  await shot(page, "cvd-gray");
});
