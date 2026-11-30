// Performance check on a large snapshot (production build, static export).  Default data: the generated fixture
// e2e/.big (`npm run fixture:big`, >= 2600 nodes, one card per step); PERF_DATA=<dir> measures another snapshot
// (for example public/data).  Thresholds from the plan:
//   select / unselect a card: click -> two frames later <= 100 ms
//   change a filter / expand an experiment: longest main-thread task <= 200 ms (ELK runs in a worker)
//   pan after "fit view": >= 50 frames a second
// The numbers are printed and written to test-results/perf.json.
import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { serveData } from "./helpers";

const DATA = process.env.PERF_DATA ? path.resolve(process.env.PERF_DATA) : path.resolve(__dirname, ".big");
// the snapshot the page opens: the first project of projects.json, or a flat data directory
const SNAP = (() => {
  const lst = path.join(DATA, "projects.json");
  if (!fs.existsSync(lst)) return DATA;
  const first = (JSON.parse(fs.readFileSync(lst, "utf-8")) as { path: string }[])[0];
  return first?.path ? path.join(DATA, first.path) : DATA;
})();
const OUT = path.resolve(__dirname, "..", "test-results", "perf.json");
const results: Record<string, unknown> = { data: process.env.PERF_DATA ? "PERF_DATA" : "e2e/.big" };

test.describe.configure({ mode: "serial" });

async function ready(page: Page) {
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1", { timeout: 120_000 });
}

async function clickLatency(page: Page, selector: string, index: number): Promise<number> {
  return page.evaluate(async ({ selector, index }) => {
    const els = document.querySelectorAll<HTMLElement>(selector);
    const el = els[Math.min(index, els.length - 1)];
    const r = el.getBoundingClientRect();
    const t0 = performance.now();
    el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, clientX: r.x + 8, clientY: r.y + 8 }));
    await new Promise<void>((res) => requestAnimationFrame(() => requestAnimationFrame(() => res())));
    return performance.now() - t0;
  }, { selector, index });
}

async function paneClickLatency(page: Page): Promise<number> {
  return page.evaluate(async () => {
    const pane = document.querySelector<HTMLElement>(".react-flow__pane")!;
    const r = pane.getBoundingClientRect();
    const t0 = performance.now();
    pane.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, clientX: r.x + 5, clientY: r.y + r.height - 5 }));
    await new Promise<void>((res) => requestAnimationFrame(() => requestAnimationFrame(() => res())));
    return performance.now() - t0;
  });
}

async function startLongTasks(page: Page) {
  await page.evaluate(() => {
    const w = window as unknown as { __long: number[]; __obs?: PerformanceObserver };
    w.__long = [];
    w.__obs?.disconnect();
    w.__obs = new PerformanceObserver((l) => { for (const e of l.getEntries()) w.__long.push(e.duration); });
    w.__obs.observe({ type: "longtask", buffered: false });
  });
}

async function stopLongTasks(page: Page): Promise<number[]> {
  return page.evaluate(() => {
    const w = window as unknown as { __long: number[]; __obs?: PerformanceObserver };
    w.__obs?.disconnect();
    return w.__long;
  });
}

const median = (xs: number[]) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];
const r1 = (x: number) => Math.round(x * 10) / 10;

test("performance on a large snapshot", async ({ page }) => {
  test.setTimeout(300_000);
  expect(fs.existsSync(path.join(SNAP, "graph.json")), `no snapshot at ${SNAP} (npm run fixture:big)`).toBe(true);
  const doc = JSON.parse(fs.readFileSync(path.join(SNAP, "graph.json"), "utf-8"));
  results.nodes = doc.nodes.length;
  results.experiments = (doc.experiments ?? []).length;
  results.steps = (doc.steps ?? []).length;
  if (!process.env.PERF_DATA) {
    // plan 7.6: the canvas opens with one card per step; the variants (experiments) are inside them
    expect(results.nodes as number).toBeGreaterThanOrEqual(2600);
    expect(results.steps as number).toBeGreaterThanOrEqual(5);
  }
  await serveData(page, DATA);
  const t0 = Date.now();
  await page.goto("/");
  await ready(page);
  results.first_layout_ms = Date.now() - t0;
  await page.waitForTimeout(800);

  // 1. select / unselect at the opening zoom and after "fit view"
  for (const where of ["opening", "fit"] as const) {
    if (where === "fit") {
      await page.locator(".react-flow__controls-fitview").click();
      await page.waitForTimeout(900);
    }
    const sel: number[] = [], unsel: number[] = [];
    await expect.poll(() => page.locator(".react-flow__node").count(), { timeout: 10_000 }).toBeGreaterThan(0);
    const n = await page.locator(".react-flow__node").count();
    for (let i = 0; i < 8; i++) {
      sel.push(await clickLatency(page, ".react-flow__node", (i * 7) % Math.max(1, n)));
      await page.waitForTimeout(150);
      unsel.push(await paneClickLatency(page));
      await page.waitForTimeout(400);                  // the side panel slides out before the next click
      await expect.poll(() => page.locator(".react-flow__node").count(), { timeout: 10_000 }).toBeGreaterThan(0);
    }
    results[`select_${where}_ms`] = { median: r1(median(sel)), max: r1(Math.max(...sel)), all: sel.map(r1), cards_rendered: n };
    results[`unselect_${where}_ms`] = { median: r1(median(unsel)), max: r1(Math.max(...unsel)), all: unsel.map(r1) };
  }

  // 2. longest main-thread task while a filter changes and while an experiment expands
  await startLongTasks(page);
  await page.getByTestId("f-model").locator("button").first().click();
  await page.waitForTimeout(200);
  await ready(page);
  await page.waitForTimeout(600);
  const filterTasks = await stopLongTasks(page);
  await startLongTasks(page);
  await page.getByTestId("f-model").locator("button").first().click();
  await page.waitForTimeout(200);
  await ready(page);
  await page.waitForTimeout(600);
  const unfilterTasks = await stopLongTasks(page);
  await page.locator(".react-flow__controls-fitview").click();
  await page.waitForTimeout(600);
  await startLongTasks(page);
  await page.locator(".react-flow__node-exp").first().dispatchEvent("dblclick");
  await page.waitForTimeout(200);
  await ready(page);
  await page.waitForTimeout(600);
  const expandTasks = await stopLongTasks(page);
  const mx = (xs: number[]) => r1(xs.length ? Math.max(...xs) : 0);
  results.longest_task_filter_ms = mx(filterTasks);
  results.longest_task_unfilter_ms = mx(unfilterTasks);
  results.longest_task_expand_ms = mx(expandTasks);
  results.long_tasks = { filter: filterTasks.map(r1), unfilter: unfilterTasks.map(r1), expand: expandTasks.map(r1) };

  // 3. pan after fit view: drag the pane for about two seconds, count animation frames
  await page.locator(".react-flow__controls-fitview").click();
  await page.waitForTimeout(800);
  const box = (await page.locator(".react-flow__pane").boundingBox())!;
  await page.evaluate(() => {
    const w = window as unknown as { __frames: number; __run: boolean };
    w.__frames = 0;
    w.__run = true;
    const tick = () => { w.__frames++; if (w.__run) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  });
  const p0 = Date.now();
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.6);
  await page.mouse.down();
  let k = 0;
  while (Date.now() - p0 < 2000) {
    const dx = Math.sin(k / 10) * 200;
    await page.mouse.move(box.x + box.width * 0.5 + dx, box.y + box.height * 0.6 + Math.cos(k / 13) * 80);
    k++;
  }
  await page.mouse.up();
  const elapsed = Date.now() - p0;
  const frames = await page.evaluate(() => {
    const w = window as unknown as { __frames: number; __run: boolean };
    w.__run = false;
    return w.__frames;
  });
  results.pan = { fps: r1((frames / elapsed) * 1000), frames, ms: elapsed, moves: k };

  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(results, null, 1));
  console.log("PERF " + JSON.stringify(results));

  // the thresholds are for a desktop browser; a shared CI runner (2 cores, software GL) only records the numbers
  // unless PERF_STRICT=1
  if (process.env.CI && !process.env.PERF_STRICT) {
    test.info().annotations.push({ type: "perf", description: "CI runner: numbers recorded, thresholds not enforced" });
    return;
  }
  const sel = results.select_opening_ms as { max: number };
  const selFit = results.select_fit_ms as { max: number };
  const un = results.unselect_opening_ms as { max: number };
  const unFit = results.unselect_fit_ms as { max: number };
  expect.soft(sel.max, "select at the opening zoom").toBeLessThanOrEqual(100);
  expect.soft(selFit.max, "select after fit view").toBeLessThanOrEqual(100);
  expect.soft(un.max, "unselect at the opening zoom").toBeLessThanOrEqual(100);
  expect.soft(unFit.max, "unselect after fit view").toBeLessThanOrEqual(100);
  expect.soft(results.longest_task_filter_ms as number, "filter").toBeLessThanOrEqual(200);
  expect.soft(results.longest_task_unfilter_ms as number, "filter back").toBeLessThanOrEqual(200);
  expect.soft(results.longest_task_expand_ms as number, "expand").toBeLessThanOrEqual(200);
  expect.soft((results.pan as { fps: number }).fps, "pan").toBeGreaterThanOrEqual(50);
});
