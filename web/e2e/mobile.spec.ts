// Phone smoke tests (plan 7.3), run by the phone projects of playwright.config.ts (390 x 844, 360 x 800, 844 x 390,
// touch): open, filter sheet, cell overview, tap a card -> details sheet, drag up to full screen, close, search,
// expand members; tap targets >= 44 px; no page-level sideways scrolling.  Screenshots: docs/screenshots/fixture/mobile-*.
import { expect, test, type Locator, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { serveData } from "./helpers";

const FIXTURE = path.resolve(__dirname, "..", "fixtures", "data");
const SHOTS = path.resolve(__dirname, "..", "..", "docs", "screenshots", "fixture");
fs.mkdirSync(SHOTS, { recursive: true });

async function open(page: Page) {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "no-preference" });
  await serveData(page, FIXTURE);
  await page.goto("/");
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1", { timeout: 30_000 });
  await page.waitForTimeout(600);
}

const shot = (page: Page, name: string) =>
  page.screenshot({ path: path.join(SHOTS, `mobile-${test.info().project.name.replace("phone-", "")}-${name}.png`) });

/** the page itself never scrolls sideways (wide tables scroll inside their own box) */
async function noPageOverflow(page: Page) {
  const [sw, w] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
  expect(sw, "page-level horizontal scroll").toBeLessThanOrEqual(w);
}

/** every visible control inside `scope` is a tap target of at least 44 x 44 px */
async function tapTargets(scope: Locator, what: string) {
  const small = await scope.evaluate((root) => {
    const out: string[] = [];
    for (const el of root.querySelectorAll<HTMLElement>("button, select, a[href], [role='button']")) {
      const r = el.getBoundingClientRect();
      const st = getComputedStyle(el);
      if (!r.width || !r.height || st.visibility === "hidden" || st.display === "none") continue;
      if (r.bottom < 0 || r.top > window.innerHeight) continue;          // off screen (scrolled away)
      if (r.width < 43.5 || r.height < 43.5) out.push(`${el.getAttribute("aria-label") ?? el.textContent?.trim().slice(0, 24)} ${Math.round(r.width)}x${Math.round(r.height)}`);
    }
    return out;
  });
  expect(small, `tap targets under 44 px in ${what}`).toEqual([]);
}

/** tap the first card of a kind that is on screen and not covered; if none is, pan the canvas left (one finger
 * drag, as on a phone) and look again */
async function tapCard(page: Page, kind: string, text = "") {
  for (let step = 0; step < 10; step++) {
    const pt = await page.evaluate(({ kind, text }) => {
      for (const el of document.querySelectorAll<HTMLElement>(".react-flow__node")) {
        if (!el.querySelector(`[data-kind="${kind}"]`) || !(el.textContent ?? "").includes(text)) continue;
        const r = el.getBoundingClientRect();
        for (const [fx, fy] of [[0.5, 0.5], [0.25, 0.3], [0.1, 0.3], [0.5, 0.15]]) {
          const x = r.x + r.width * fx, y = r.y + r.height * fy;
          if (x < 0 || y < 0 || x > window.innerWidth || y > window.innerHeight) continue;
          if (document.elementFromPoint(x, y)?.closest(".react-flow__node") === el) return { x, y };
        }
      }
      return null;
    }, { kind, text });
    if (pt) {
      await page.touchscreen.tap(pt.x, pt.y);
      return;
    }
    const c = (await page.getByTestId("canvas").boundingBox())!;
    const y = c.y + c.height * 0.75;
    await page.mouse.move(c.x + c.width * 0.85, y);
    await page.mouse.down();
    for (let i = 1; i <= 6; i++) await page.mouse.move(c.x + c.width * (0.85 - (0.7 * i) / 6), y);
    await page.mouse.up();
    await page.waitForTimeout(250);
  }
  throw new Error(`no ${kind} card on screen`);
}

async function dragHandle(page: Page, dy: number) {
  const h = (await page.getByTestId("sheet-handle").last().boundingBox())!;
  const x = h.x + h.width * 0.3, y = h.y + h.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  for (let i = 1; i <= 8; i++) await page.mouse.move(x, y + (dy * i) / 8);
  await page.mouse.up();
  await page.waitForTimeout(450);
}

test("opens at a readable zoom with a full-screen canvas and a phone header", async ({ page }) => {
  await open(page);
  await expect(page.getByTestId("filter-open")).toBeVisible();
  await expect(page.getByTestId("overview-open")).toBeVisible();
  await expect(page.getByTestId("timeline-toggle")).toBeVisible();
  await expect(page.getByTestId("timeline")).toBeHidden();             // collapsed into the thin bar
  const zoom = await page.locator(".react-flow__viewport").evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).a);
  expect(zoom).toBeGreaterThanOrEqual(0.8);
  expect(await page.getByTestId("canvas").evaluate((el) => getComputedStyle(el).touchAction)).toBe("none");
  await noPageOverflow(page);
  await tapTargets(page.locator("header"), "the header");
  await shot(page, "main");
  await page.getByTestId("timeline-toggle").tap();
  await expect(page.getByTestId("timeline")).toBeVisible();
});

test("filter sheet: the same filters, stacked, 44 px targets", async ({ page }) => {
  await open(page);
  const before = await page.getByTestId("canvas").getAttribute("data-cards");
  await page.getByTestId("filter-open").tap();
  const sheet = page.getByTestId("filter-sheet");
  await expect(sheet).toBeVisible();
  await expect(sheet.getByTestId("f-model")).toBeVisible();
  await page.waitForTimeout(400);
  await tapTargets(sheet, "the filter sheet");
  await shot(page, "filter");
  await sheet.getByTestId("f-kind").getByRole("radio", { name: "读数" }).or(sheet.getByTestId("f-kind").getByRole("button", { name: "读数" })).first().tap();
  await expect(page.getByTestId("filter-open")).toContainText("1");
  await page.getByTestId("sheet-close").tap();
  await expect(sheet).toHaveCount(0);
  await expect(page.getByTestId("canvas")).toHaveAttribute("data-ready", "1", { timeout: 20_000 });
  expect(await page.getByTestId("canvas").getAttribute("data-cards")).not.toBe(before);
  await noPageOverflow(page);
});

test("cell overview sheet: tapping a cell shows its numbers, then goes to the graph", async ({ page }) => {
  await open(page);
  await page.getByTestId("overview-open").tap();
  const sheet = page.getByTestId("overview-sheet");
  await expect(sheet).toBeVisible();
  const cell = sheet.locator('[data-testid^="cell-"]').first();
  await cell.tap();
  await expect(sheet.getByTestId("cell-detail")).toBeVisible();
  await page.waitForTimeout(300);
  await shot(page, "overview");
  await sheet.getByTestId("cell-locate").tap();
  await expect(sheet).toHaveCount(0);
});

test("tap a card: details sheet at half height, drag up to full screen, drag down to close", async ({ page }) => {
  await open(page);
  // the read cards are further right: tapCard pans there first
  await tapCard(page, "read", "读数（v4）");
  const sheet = page.getByTestId("detail-sheet");
  await expect(sheet).toBeVisible();
  await expect(sheet).toHaveAttribute("data-snap", "half");
  await expect(sheet.getByTestId("sec-summary")).toBeVisible();
  await page.waitForTimeout(400);
  await shot(page, "sheet-half");
  await dragHandle(page, -260);
  await expect(sheet).toHaveAttribute("data-snap", "full");
  await page.waitForTimeout(300);
  await tapTargets(sheet, "the details sheet");
  // the per-cell results table scrolls inside its own box, the page does not
  await sheet.getByTestId("sec-results").scrollIntoViewIfNeeded();
  await noPageOverflow(page);
  await shot(page, "sheet-full");
  await dragHandle(page, 260);
  await expect(sheet).toHaveAttribute("data-snap", "half");
  await dragHandle(page, 260);
  await expect(sheet).toHaveCount(0);
});

test("search on the phone opens the picked card's sheet", async ({ page }) => {
  await open(page);
  await page.getByTestId("search").tap();
  const dlg = page.getByRole("dialog");
  await expect(dlg).toBeVisible();
  await page.getByTestId("search-input").fill("model_a");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("detail-sheet")).toBeVisible({ timeout: 10_000 });
});

test("expand members from the sheet's button", async ({ page }) => {
  await open(page);
  const before = Number(await page.getByTestId("canvas").getAttribute("data-cards"));
  // an experiment with several members (the coverage grid has more than one filled cell)
  await tapCard(page, "answers", "训练集回答");
  const sheet = page.getByTestId("detail-sheet");
  await expect(sheet).toBeVisible();
  await sheet.getByRole("button", { name: "在图上展开成员" }).tap();
  await expect.poll(async () => Number(await page.getByTestId("canvas").getAttribute("data-cards")), { timeout: 20_000 })
    .toBeGreaterThan(before);
  await shot(page, "expanded");
});
