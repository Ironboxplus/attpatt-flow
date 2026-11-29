import type { Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/** answer /data/** requests from a local directory (graph.json, meta.json, status.json, cards/<id>.json) */
export async function serveData(page: Page, dir: string) {
  await page.route("**/data/**", (route) => {
    const rel = decodeURIComponent(new URL(route.request().url()).pathname).replace(/^.*?\/data\//, "");
    const file = path.join(dir, ...rel.split("/"));
    if (rel.includes("..") || !fs.existsSync(file)) return route.fulfill({ status: 404, body: "{}" });
    return route.fulfill({ status: 200, contentType: "application/json", body: fs.readFileSync(file) });
  });
}
