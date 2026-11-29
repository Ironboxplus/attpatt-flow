// Phone performance (plan 7.3) on the large fixture (e2e/.big, `npm run fixture:big`) or PERF_DATA, run by the
// phone-390x844 project (touch, isMobile) with the CPU slowed down 4x (CDP Emulation.setCPUThrottlingRate):
//   tap a card -> details sheet on screen <= 250 ms; pan >= 30 frames a second; first layout time recorded.
// Numbers are printed and written to test-results/mobile-perf.json.
import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { serveData } from "./helpers";

const DATA = process.env.PERF_DATA ? path.resolve(process.env.PERF_DATA) : path.resolve(__dirname, ".big");
const OUT = path.resolve(__dirname, "..", "test-results", "mobile-perf.json");
const r1 = (x: number) => Math.round(x * 10) / 10;
const median = (xs: number[]) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];

test("phone performance on a large snapshot, CPU 4x slower", async ({ page }) => {
  test.setTimeout(300_000);
  expect(fs.existsSync(DATA), `no snapshot at ${DATA} (npm run fixture:big)`).toBe(true);
  const results: Record<string, unknown> = { data: process.env.PERF_DATA ? "PERF_DATA" : "e2e/.big", cpu_throttle: 4,
                                             viewport: page.viewportSize() };
  await serveData(page, DATA);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });
  const t0 = Date.now();
  await page.goto("/");
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1", { timeout: 240_000 });
  results.first_layout_ms = Date.now() - t0;
  results.cards = Number(await page.getByTestId("canvas").getAttribute("data-cards"));
  await page.waitForTimeout(1500);

  // tap -> sheet: a click on a card (what a tap fires), until the sheet is in the page and two frames are drawn
  const taps: number[] = [], full: number[] = [];
  for (let i = 0; i < 6; i++) {
    const [ms, msFull] = await page.evaluate(async (i) => {
      const els = document.querySelectorAll<HTMLElement>(".react-flow__node");
      const el = els[(i * 3) % els.length];
      const r = el.getBoundingClientRect();
      const t = performance.now();
      el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, clientX: r.x + 10, clientY: r.y + 10 }));
      await new Promise<void>((res) => {
        const check = () => (document.querySelector('[data-testid="detail-sheet"]') ? res() : requestAnimationFrame(check));
        check();
      });
      await new Promise<void>((res) => requestAnimationFrame(() => requestAnimationFrame(() => res())));
      const sheet = performance.now() - t;
      // then the panel's sections (rendered one step later): recorded, no threshold
      await new Promise<void>((res) => {
        const check = () => (document.querySelector('[data-testid="detail-sheet"] [data-testid="sec-summary"]') ? res() : requestAnimationFrame(check));
        check();
      });
      await new Promise<void>((res) => requestAnimationFrame(() => requestAnimationFrame(() => res())));
      return [sheet, performance.now() - t];
    }, i);
    taps.push(ms);
    full.push(msFull);
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("detail-sheet")).toHaveCount(0, { timeout: 10_000 });
    await page.waitForTimeout(300);
  }
  results.tap_to_sheet_ms = { median: r1(median(taps)), max: r1(Math.max(...taps)), all: taps.map(r1) };
  results.tap_to_panel_ms = { median: r1(median(full)), max: r1(Math.max(...full)), all: full.map(r1) };

  // pan: drag the canvas for about two seconds, count animation frames
  const box = (await page.locator(".react-flow__pane").boundingBox())!;
  await page.evaluate(() => {
    const w = window as unknown as { __frames: number; __run: boolean };
    w.__frames = 0;
    w.__run = true;
    const tick = () => { w.__frames++; if (w.__run) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  });
  const p0 = Date.now();
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.5);
  await page.mouse.down();
  let k = 0;
  while (Date.now() - p0 < 2000) {
    await page.mouse.move(box.x + box.width * 0.5 + Math.sin(k / 8) * 120, box.y + box.height * 0.5 + Math.cos(k / 11) * 160);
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
  await cdp.send("Emulation.setCPUThrottlingRate", { rate: 1 });

  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(results, null, 1));
  console.log("MOBILE_PERF " + JSON.stringify(results));
  if (process.env.CI && !process.env.PERF_STRICT) {
    test.info().annotations.push({ type: "perf", description: "CI runner: numbers recorded, thresholds not enforced" });
    return;
  }
  expect.soft((results.tap_to_sheet_ms as { max: number }).max, "tap -> sheet").toBeLessThanOrEqual(250);
  expect.soft((results.pan as { fps: number }).fps, "pan").toBeGreaterThanOrEqual(30);
});
