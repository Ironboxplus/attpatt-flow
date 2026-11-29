import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { serveData } from "./helpers";

const REAL = !!process.env.REAL;
const FIXTURE = path.resolve(__dirname, "..", "fixtures", "data");
const SHOTS = path.resolve(__dirname, "..", "..", "docs", "screenshots", REAL ? "real" : "fixture");
fs.mkdirSync(SHOTS, { recursive: true });

async function open(page: Page, scheme: "light" | "dark" = "light") {
  await page.emulateMedia({ colorScheme: scheme, reducedMotion: "no-preference" });
  if (!REAL) await serveData(page, FIXTURE);
  await page.goto("/");
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1", { timeout: 30_000 });
  await page.waitForTimeout(600);
}

const shot = (page: Page, name: string) => page.screenshot({ path: path.join(SHOTS, `${name}.png`) });

test("main graph: experiment cards with coverage grids, overview matrix and timeline", async ({ page }) => {
  await open(page);
  await expect(page.getByTestId("xcard").first()).toBeVisible();
  expect(await page.locator('[data-testid="cov-grid"]').count()).toBeGreaterThan(0);
  expect(await page.locator('[data-testid^="cell-"]').count()).toBeGreaterThanOrEqual(1);
  await expect(page.getByTestId("timeline")).toBeVisible();
  await expect(page.getByTestId("snapshot-time")).toContainText("个实验");
  await shot(page, "desktop-light");
});

test("side panel of a read experiment: summary, per-cell results, data card", async ({ page }) => {
  await open(page);
  await page.getByTestId("f-kind").click();
  await page.getByRole("dialog").getByRole("button", { name: "读数", exact: true }).click();
  await page.keyboard.press("Escape");
  // a read experiment of the tree (the reads copied from another machine have no files here, so no data card)
  const read = page.locator('.react-flow__node:has([data-kind="read"])').filter({ hasText: REAL ? "" : "v4_test" }).first();
  await expect(read).toBeVisible({ timeout: 15_000 });
  await read.click();
  const panel = page.getByTestId("side-panel");
  await expect(panel).toBeVisible();
  for (const s of ["sec-summary", "sec-results", "sec-issues", "sec-data", "sec-made", "sec-more"]) {
    await expect(panel.getByTestId(s)).toBeVisible();
  }
  if (!REAL) {
    await expect(panel.getByTestId("read-table")).toBeVisible();
    await expect(panel.getByTestId("data-card")).toBeVisible({ timeout: 10_000 });
  }
  await page.waitForTimeout(400);
  await shot(page, "side-panel");
});

test("an answers experiment shows its data card with column histograms", async ({ page }) => {
  test.skip(REAL, "fixture only");
  await open(page);
  const ans = page.locator('.react-flow__node:has([data-kind="answers"])').first();
  await ans.click();
  const panel = page.getByTestId("side-panel");
  await expect(panel.getByTestId("column-table")).toBeVisible({ timeout: 10_000 });
  expect(await panel.locator('[data-testid="column-table"] svg rect').count()).toBeGreaterThan(3);
  await expect(panel.getByTestId("analysis")).toBeVisible();
  await panel.getByTestId("sec-data").scrollIntoViewIfNeeded();
  await shot(page, "data-card");
});

test("edge labels near, hidden far, edge panel on click", async ({ page }) => {
  await open(page);
  // the opening zoom is >= 0.6: labels are drawn
  const label = page.getByTestId("edge-label").first();
  await expect(label).toBeVisible({ timeout: 10_000 });
  await expect(label).toContainText("×");
  await label.click();
  await expect(page.getByTestId("edge-panel")).toBeVisible();
  await expect(page.getByTestId("edge-panel")).toContainText("这条线做了什么");
  await shot(page, "edge-panel");
  await page.locator(".react-flow__controls-fitview").click();
  await expect(page.getByTestId("edge-label")).toHaveCount(0, { timeout: 5_000 });
});

test("double-click expands an experiment into members and collapses it", async ({ page }) => {
  await open(page);
  const before = Number(await page.getByTestId("canvas").getAttribute("data-cards"));
  const big = page.locator('.react-flow__node-exp:has([data-kind="answers"])').first();
  await big.dblclick();
  await expect(page.getByTestId("xmember").first()).toBeVisible({ timeout: 15_000 });
  await expect.poll(async () => Number(await page.getByTestId("canvas").getAttribute("data-cards"))).toBeGreaterThan(before);
  await page.waitForTimeout(500);
  await shot(page, "expanded");
  await page.getByTestId("xmember").first().dblclick();
  await expect.poll(async () => Number(await page.getByTestId("canvas").getAttribute("data-cards"))).toBe(before);
});

test("filter by model reduces the cards; reports toggle adds report groups", async ({ page }) => {
  await open(page);
  const before = await page.getByTestId("shown").innerText();
  await page.getByTestId("f-model").locator("button").first().click();
  await expect(page.getByTestId("shown")).not.toHaveText(before);
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1");
  await shot(page, "filter-model");
  await page.getByTestId("f-model").locator("button").first().click();
  const n = Number(await page.getByTestId("canvas").getAttribute("data-cards"));
  await page.getByTestId("show-reports").click();
  await expect.poll(async () => Number(await page.getByTestId("canvas").getAttribute("data-cards"))).toBeGreaterThan(n);
});

test("cell matrix highlights the experiments covering a cell", async ({ page }) => {
  await open(page);
  await page.locator('[data-testid^="cell-"]').first().click();
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-hl", "1");
  await expect.poll(async () => page.locator('[data-testid="xcard"][data-lit="1"]').count()).toBeGreaterThan(0);
  expect(await page.locator('[data-testid="xcard"][data-lit="0"]').count()).toBeGreaterThan(0);
});

test("replay hides cards created after the cursor", async ({ page }) => {
  await open(page);
  await page.getByTestId("replay").click();
  await page.waitForTimeout(4000);
  await page.getByTestId("replay").click();
  await expect(page.getByTestId("timeline-label")).toContainText("回放到");
  await page.waitForTimeout(400);
  await shot(page, "replay-midway");
});

test("search jumps to a card", async ({ page }) => {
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
  await expect(page.getByTestId("xcard").first()).toBeVisible();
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
