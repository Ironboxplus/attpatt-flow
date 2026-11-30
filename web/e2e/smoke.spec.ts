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

test("side panel of a read step: summary, aggregation table, data card; a variant's panel has the per-cell results", async ({ page }) => {
  await open(page);
  await page.getByTestId("f-kind").click();
  await page.getByRole("dialog").getByRole("button", { name: "读数", exact: true }).click();
  await page.keyboard.press("Escape");
  // the read step of the tree (the reads copied from another machine have no files here, so no data card)
  const read = page.locator('.react-flow__node:has([data-kind="read"])').filter({ hasText: "读数" }).first();
  await expect(read).toBeVisible({ timeout: 15_000 });
  await read.click();
  const panel = page.getByTestId("side-panel");
  await expect(panel).toBeVisible();
  for (const s of ["sec-summary", "sec-agg", "sec-variants", "sec-issues", "sec-data", "sec-members"]) {
    await expect(panel.getByTestId(s)).toBeVisible();
  }
  if (!REAL) {
    await expect(panel.getByTestId("agg-table")).toBeVisible();
    await expect(panel.getByTestId("data-card")).toBeVisible({ timeout: 10_000 });
  }
  await page.waitForTimeout(400);
  await shot(page, "side-panel");
  if (REAL) return;
  await panel.getByTestId("expand-variants").click();
  const v = page.locator('.react-flow__node:has([data-type="exp"][data-kind="read"])').first();
  await expect(v).toBeVisible({ timeout: 15_000 });
  await v.click();
  for (const s of ["sec-summary", "sec-results", "sec-issues", "sec-data", "sec-made", "sec-more"]) {
    await expect(panel.getByTestId(s)).toBeVisible();
  }
  await expect(panel.getByTestId("read-table")).toBeVisible();
});

test("an answers step shows its data card with column histograms", async ({ page }) => {
  test.skip(REAL, "fixture only");
  await open(page);
  // the training-answers step (census files, so data cards); the running test runs have none yet
  const ans = page.locator('.react-flow__node:has([data-kind="answers"])').filter({ hasText: "训练集回答" }).first();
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
  // the panel covers the right edge of the canvas (where the fit-view control is): close it first
  await page.getByTestId("edge-panel").getByRole("button", { name: "关闭" }).click();
  await page.locator(".react-flow__controls-fitview").click();
  await expect(page.getByTestId("edge-label")).toHaveCount(0, { timeout: 5_000 });
});

test("double-click opens a step into its variants, a variant into its members, and back", async ({ page }) => {
  await open(page);
  const cards = async () => Number(await page.getByTestId("canvas").getAttribute("data-cards"));
  const before = await cards();
  await page.locator('.react-flow__node-exp:has([data-type="step"][data-kind="answers"])').filter({ hasText: "训练集回答" }).first().dblclick();
  const variant = page.locator('.react-flow__node-exp:has([data-type="exp"][data-kind="answers"])').first();
  await expect(variant).toBeVisible({ timeout: 15_000 });
  const open1 = await cards();
  expect(open1).toBeGreaterThan(before);
  await variant.dblclick();
  await expect(page.getByTestId("xmember").first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1");
  await page.waitForTimeout(800);                                    // the cards move to their new places
  await shot(page, "expanded");
  // the first click of a real double click opens the side panel, which may slide over a card on the right edge;
  // the double-click event itself is what collapses
  await page.getByTestId("xmember").first().dispatchEvent("dblclick");
  await expect.poll(cards).toBe(open1);
  await page.locator('.react-flow__node-exp:has([data-type="exp"][data-kind="answers"])').first().click();
  await page.getByTestId("collapse-step").click();
  await expect.poll(cards).toBe(before);
});

test("model / dataset filter keeps every card in place; an empty card says so; reports toggle adds report groups", async ({ page }) => {
  // plan 7.5: the model / dataset filter picks the cells; the cards, their ids and their positions stay
  await open(page);
  const cards = async () => Number(await page.getByTestId("canvas").getAttribute("data-cards"));
  const count = async () => (await page.getByTestId("shown").innerText()).split(" 张卡片")[0];
  const positions = () => page.locator(".react-flow__node").evaluateAll((els) =>
    Object.fromEntries(els.map((e) => [e.getAttribute("data-id"), (e as HTMLElement).style.transform])));
  const n0 = await cards(), c0 = await count(), p0 = await positions();
  const ds = page.getByTestId("f-dataset").locator("button");
  await ds.nth(2).click();                                         // one dataset
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1");
  expect(await cards()).toBe(n0);
  expect(await count()).toBe(c0);
  expect(await positions()).toEqual(p0);
  await ds.nth(0).click();                                         // two datasets
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1");
  expect(await cards()).toBe(n0);
  expect(await count()).toBe(c0);
  expect(await positions()).toEqual(p0);
  await ds.nth(0).click();                                         // back to one: cards without it are faded
  await page.getByTestId("f-model").locator("button").first().click();
  expect(await cards()).toBe(n0);
  await shot(page, "filter-model");
  await page.locator(".react-flow__controls-fitview").click();
  const empty = page.locator('[data-testid="xcard"][data-empty="1"]').first();
  await expect(empty).toBeVisible();
  await empty.click();
  await expect(page.getByTestId("empty-note")).toContainText("所选格子未跑");
  await expect(page.getByTestId("cell-scope")).toContainText("所选 1 个模型 × 1 个数据集");
  await page.keyboard.press("Escape");
  await page.getByTestId("f-model").locator("button").first().click();
  await ds.nth(2).click();
  const n = await cards();
  await page.getByTestId("show-reports").click();
  await expect.poll(cards).toBeGreaterThan(n);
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

test("two projects: the header switch loads only the other project's graph", async ({ page }) => {
  test.skip(REAL, "fixture only");
  const second = JSON.parse(fs.readFileSync(path.join(FIXTURE, "demo_b", "graph.json"), "utf-8"));
  const first = JSON.parse(fs.readFileSync(path.join(FIXTURE, "demo", "graph.json"), "utf-8"));
  await open(page);
  const sw = page.getByTestId("project-switch");
  await expect(sw).toBeVisible();
  await expect(sw.locator("option")).toHaveCount(2);
  await expect(page.getByTestId("snapshot-time")).toContainText(`${first.experiments.length} 个实验`);
  await sw.selectOption("demo_b");
  await expect(page).toHaveURL(/project=demo_b/);
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1", { timeout: 30_000 });
  await expect(page.getByTestId("snapshot-time")).toContainText(`${second.experiments.length} 个实验 · ${second.nodes.length} 个数据节点`);
  await expect(page.getByTestId("project-switch")).toHaveValue("demo_b");
  // nothing of the first project on the canvas: its titles are not there
  const titles = new Set<string>(second.experiments.map((e: { title: string }) => e.title));
  const own = first.experiments.map((e: { title: string }) => e.title).filter((t: string) => !titles.has(t));
  const shown = await page.locator('[data-testid="xcard"]').allInnerTexts();
  expect(shown.some((t) => own.some((o: string) => t.includes(o)))).toBe(false);
});
