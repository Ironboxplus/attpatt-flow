// Copy shadcn/ui component sources from the public registry into src/components/ui (the CLI's npm spawn fails on
// this Windows host).  The files are then ours to customise; this script is only for the first copy.
// The registry writes icons as <IconPlaceholder lucide="X" .../>: they become lucide-react imports here.
// usage: node scripts/fetch-shadcn.mjs button toggle-group ...
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const style = "radix-nova";
const names = process.argv.slice(2);
const out = path.join(process.cwd(), "src", "components", "ui");
await mkdir(out, { recursive: true });
const deps = new Set();

function icons(src) {
  const used = new Set();
  const re = /<IconPlaceholder\s+([\s\S]*?)\/>/g;
  let s = src.replace(re, (_m, attrs) => {
    const name = /lucide="(\w+)"/.exec(attrs)[1];
    used.add(name);
    const rest = attrs.replace(/(lucide|tabler|hugeicons|phosphor|remixicon)="[^"]*"\s*/g, "").trim();
    return `<${name} ${rest} />`;
  });
  s = s.replace(/import \{ IconPlaceholder \} from "[^"]+"\n/, used.size ? `import { ${[...used].sort().join(", ")} } from "lucide-react"\n` : "");
  return s;
}

for (const name of names) {
  const res = await fetch(`https://ui.shadcn.com/r/styles/${style}/${name}.json`);
  if (!res.ok) throw new Error(`${name}: ${res.status}`);
  const item = await res.json();
  for (const d of item.dependencies ?? []) deps.add(d);
  for (const f of item.files ?? []) {
    let content = f.content.replaceAll('from "cn"', 'from "@/lib/utils"');
    content = content.replaceAll("@/registry/radix-nova/ui/", "@/components/ui/");
    content = icons(content);
    const file = path.join(out, path.basename(f.path));
    await writeFile(file, content, "utf8");
    console.log("wrote", path.relative(process.cwd(), file));
  }
}
console.log("npm dependencies named by the registry:", [...deps].join(" "));
