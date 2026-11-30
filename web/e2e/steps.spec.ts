// Plan 7.6: one card per step of the flow (a graph with branches and joins), its aggregation table in the panel,
// expanding a step shows its variants, an edge says which variants it connects.
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { serveData } from "./helpers";

const FIXTURE = path.resolve(__dirname, "..", "fixtures", "data");

async function open(page: Page) {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "no-preference" });
  await serveData(page, FIXTURE);
  await page.goto("/");
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1", { timeout: 30_000 });
  await page.waitForTimeout(600);
}

const cards = async (page: Page) => Number(await page.getByTestId("canvas").getAttribute("data-cards"));

test("one card per step: at most 20 cards, each with its numbers", async ({ page }) => {
  await open(page);
  const n = await cards(page);
  expect(n).toBeGreaterThan(5);
  expect(n).toBeLessThanOrEqual(20);
  // only the cards in view are rendered: every rendered card is a step card
  expect(await page.locator('[data-testid="xcard"][data-type="step"]').count()).toBeGreaterThan(0);
  expect(await page.locator('[data-testid="xcard"]:not([data-type="step"])').count()).toBe(0);
  await expect(page.getByTestId("step-numbers").first()).toContainText("成员");
});

test("plan 7.7: no unclassified card; one screen card and one probe card, without script names", async ({ page }) => {
  await open(page);
  await page.locator(".react-flow__controls-fitview").click();
  await page.waitForTimeout(900);
  expect(await page.locator('[data-testid="xcard"][data-kind="unclassified"]').count()).toBe(0);
  for (const kind of ["screen", "probe"]) {
    const cards = page.locator(`[data-testid="xcard"][data-kind="${kind}"]`);
    await expect(cards).toHaveCount(1);
    expect((await cards.first().getAttribute("title"))?.split("\n")[0]).toBe(kind === "screen" ? "插法筛选" : "探针");
  }
});

test("an answers step shows its aggregation table (no insertion first); expanding shows its variants", async ({ page }) => {
  await open(page);
  const before = await cards(page);
  await page.locator('.react-flow__node:has([data-kind="answers"])').filter({ hasText: "训练集回答" }).first().click();
  const panel = page.getByTestId("side-panel");
  for (const s of ["sec-summary", "sec-agg", "sec-variants", "sec-issues", "sec-data", "sec-members"]) {
    await expect(panel.getByTestId(s)).toBeAttached();
  }
  await expect(panel.getByTestId("agg-table")).toBeVisible({ timeout: 10_000 });
  await expect(panel.getByTestId("agg-row").first()).toContainText("不插入");
  await panel.getByTestId("variant").first().locator("button").click();
  await expect(panel.getByTestId("exp-setting")).toBeVisible();
  await panel.getByTestId("expand-variants").click();
  await expect.poll(() => cards(page), { timeout: 15_000 }).toBeGreaterThan(before);
  expect(await page.locator('[data-testid="xcard"][data-type="exp"]').count()).toBeGreaterThanOrEqual(2);
  expect(await page.getByTestId("xmember").count()).toBe(0);
});

test("an edge between steps lists the variants it connects", async ({ page }) => {
  await open(page);
  await page.getByTestId("edge-label").first().click();
  await expect(page.getByTestId("edge-panel")).toBeVisible();
  await expect(page.getByTestId("variant-pairs")).toContainText("→");
});
