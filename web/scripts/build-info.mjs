// Writes public/build.json (commit SHA + build time) before `next build`; the static export carries it as /build.json
// and the deploy health check compares it with the commit being deployed.
import { execSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
let sha = process.env.GITHUB_SHA ?? "";
if (!sha) {
  try {
    sha = execSync("git rev-parse HEAD", { cwd: here }).toString().trim();
  } catch {
    sha = "unknown";
  }
}
let dirty = false;
if (!process.env.GITHUB_SHA) {
  try {
    dirty = execSync("git status --porcelain", { cwd: here }).toString().trim().length > 0;
  } catch {
    dirty = false;
  }
}
const out = join(here, "..", "public", "build.json");
mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, JSON.stringify({ sha, dirty, built: new Date().toISOString().replace(/\.\d{3}Z$/, "Z") }) + "\n");
console.log(`build.json: ${sha}${dirty ? " (uncommitted changes)" : ""}`);
