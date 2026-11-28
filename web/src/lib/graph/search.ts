// Ctrl-K search over nodes (label), directories (paths) and journal entries attached to nodes.
import type { GraphDoc } from "../types";
import { KIND_LABEL } from "./palette";

export interface SearchItem {
  kind: "node" | "path" | "journal";
  ref: string;          // node id to select
  title: string;
  detail: string;
  hay: string;          // lower-case text the query is matched against
}

export function buildSearch(doc: GraphDoc): SearchItem[] {
  const out: SearchItem[] = [];
  for (const n of doc.nodes) {
    const p = n.partition;
    const where = [p.model, p.dataset, p.split, p.seeds.length ? `s${p.seeds.join(",")}` : null].filter(Boolean).join(" · ");
    out.push({ kind: "node", ref: n.id, title: n.label, detail: `${KIND_LABEL[n.kind]}${where ? " · " + where : ""}`,
               hay: `${n.label} ${n.kind} ${where}`.toLowerCase() });
    for (const path of n.paths) {
      if (path === n.label) continue;
      out.push({ kind: "path", ref: n.id, title: path, detail: n.label, hay: path.toLowerCase() });
    }
    for (const note of n.notes) {
      out.push({ kind: "journal", ref: n.id, title: note.title, detail: `${note.source} · ${n.label}`,
                 hay: `${note.title} ${note.source}`.toLowerCase() });
    }
  }
  return out;
}

const RANK: Record<SearchItem["kind"], number> = { node: 0, journal: 1, path: 2 };

export function search(items: SearchItem[], query: string, limit: number): SearchItem[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const hits: { it: SearchItem; score: number }[] = [];
  const seen = new Set<string>();
  for (const it of items) {
    if (!words.every((w) => it.hay.includes(w))) continue;
    const key = `${it.kind}|${it.ref}|${it.title}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const starts = it.title.toLowerCase().startsWith(words[0]) ? 0 : 1;
    hits.push({ it, score: RANK[it.kind] * 10 + starts + it.title.length / 1000 });
  }
  hits.sort((a, b) => a.score - b.score);
  return hits.slice(0, limit).map((h) => h.it);
}
