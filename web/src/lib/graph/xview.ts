// What the canvas shows: one card per experiment (backend/flowgraph/experiments.py), expanded in place into its
// members on demand; edges = the arrows between members, aggregated per pair of cards, with a verb and a count.
import type { CoverageRow, EdgeSource, Experiment, GArrow, GNode, GraphDoc, Kind, Status } from "../types";
import { matchesFilter, nodeTime, type Filter } from "./filter";

export type CellState = "done" | "partial" | "running" | "failed" | "none";

export interface GridCell {
  model: string;
  dataset: string;
  state: CellState;
  seeds: number;
  value: number | null;       // read experiments: router − no insertion of this cell
}

export interface XNode {
  id: string;
  type: "exp" | "member" | "reports";
  kind: Kind;
  title: string;
  what: string;
  stage: number;
  exp: Experiment | null;
  members: GNode[];
  status: Status;
  running: boolean;
  done: number;
  total: number;
  issueCount: number;
  noteCount: number;
  time: string | null;
  seeds: number[];
}

export interface XEdge {
  id: string;
  source: string;
  target: string;
  types: string[];
  typeCounts: Record<string, number>;
  count: number;
  arrows: string[];
  edgeSource: EdgeSource;
  running: boolean;
  label: string;
}

export interface XView {
  nodes: XNode[];
  edges: XEdge[];
  viewOf: Map<string, string>;      // node id -> card id on the canvas
}

export interface XOptions {
  filter: Filter;
  expanded: Set<string>;
  showReports: boolean;
  scope: "cells" | "all";
  cells: [string, string][];
  runningPaths?: string[];
}

export const VERB: Record<string, string> = {
  generate: "生成回答", prefill: "预填充", ptail: "prompt 特征", screen: "筛选", train_router: "训练 router", route: "路由",
  generate_routed: "按路由生成", read: "读数", probe: "探针", copy: "复制", unknown: "未知",
};

const WEAK: EdgeSource[] = ["structural", "convention", "journal"];
const ATTACH: Kind[] = ["report", "note"];

export function edgeLabel(counts: Record<string, number>): string {
  return Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([t, n]) => `${VERB[t] ?? t} ×${n}`).join(" · ");
}

export function cellState(row: CoverageRow | undefined): CellState {
  if (!row) return "none";
  if (row.seeds_failed > 0) return "failed";
  if (row.seeds_running > 0) return "running";
  if (row.seeds_partial > 0) return "partial";
  return "done";
}

export function gridOf(e: Experiment, models: string[], datasets: string[]): GridCell[] {
  const out: GridCell[] = [];
  for (const m of models) {
    for (const d of datasets) {
      const key = `${m}|${d}`;
      const row = e.coverage.cells[key];
      const rc = e.metrics?.cells?.[key];
      out.push({
        model: m, dataset: d, state: cellState(row),
        seeds: row ? row.seeds.length || row.seeds_ok + row.seeds_partial + row.seeds_failed + row.seeds_running : 0,
        value: rc && typeof rc.router_value === "number" ? rc.router_value : null,
      });
    }
  }
  return out;
}

function isRunning(n: GNode, paths: string[]): boolean {
  if (n.status === "running") return true;
  return paths.length > 0 && n.paths.some((p) => paths.some((r) => p === r || p.startsWith(r + "/")));
}

function rootOf(n: GNode): string {
  const p = n.paths[0] ?? n.label;
  const segs = p.split("/");
  return segs[0].includes(":") ? segs.slice(0, 2).join("/") : segs[0];
}

function inCells(n: GNode, cells: [string, string][]): boolean {
  return cells.some(([m, d]) => m === n.partition.model && d === n.partition.dataset);
}

function seedsOf(ms: GNode[]): number[] {
  return [...new Set(ms.flatMap((m) => m.partition.seeds))].sort((a, b) => a - b);
}

function memberTitle(n: GNode): string {
  const p = n.partition;
  const s = p.seeds.length ? ` · s${p.seeds.join(",")}` : "";
  return p.model || p.dataset ? `${p.model ?? "–"} · ${p.dataset ?? "–"}${s}` : n.label;
}

const STATUS_RANK: Status[] = ["running", "failed", "partial", "ok", "legacy", "foreign"];

export function buildXView(doc: GraphDoc, o: XOptions): XView {
  const running = o.runningPaths ?? [];
  const byId = new Map(doc.nodes.map((n) => [n.id, n]));
  const nodes: XNode[] = [];
  const viewOf = new Map<string, string>();
  for (const e of doc.experiments ?? []) {
    if (o.filter.kinds.length && !o.filter.kinds.includes(e.kind)) continue;
    const all = e.members.map((id) => byId.get(id)).filter((n): n is GNode => !!n);
    const shown = all.filter((n) => matchesFilter(n, { ...o.filter, kinds: [] }));
    if (!shown.length) continue;
    if (o.scope === "cells" && !all.some((n) => inCells(n, o.cells))) continue;
    const run = shown.some((n) => isRunning(n, running));
    if (o.expanded.has(e.id)) {
      for (const n of shown) {
        viewOf.set(n.id, n.id);
        nodes.push({
          id: n.id, type: "member", kind: e.kind, title: memberTitle(n), what: n.label, stage: e.stage, exp: e,
          members: [n], status: n.status, running: isRunning(n, running), done: n.status === "ok" ? 1 : 0, total: 1,
          issueCount: n.issues.length, noteCount: n.notes.length, time: nodeTime(n), seeds: n.partition.seeds,
        });
      }
      continue;
    }
    for (const n of shown) viewOf.set(n.id, e.id);
    nodes.push({
      id: e.id, type: "exp", kind: e.kind, title: e.title, what: e.what, stage: e.stage, exp: e, members: shown,
      status: run && e.status !== "failed" ? "running" : e.status, running: run, done: e.done, total: e.total,
      issueCount: e.issues.length, noteCount: e.notes, time: e.time.start ?? e.time.end, seeds: seedsOf(shown),
    });
  }
  if (o.showReports) {
    const groups = new Map<string, GNode[]>();
    for (const n of doc.nodes) {
      if (!ATTACH.includes(n.kind) || !matchesFilter(n, { ...o.filter, kinds: [] })) continue;
      const k = `rep:${rootOf(n)}`;
      groups.set(k, [...(groups.get(k) ?? []), n]);
    }
    for (const [k, ms] of [...groups.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
      for (const n of ms) viewOf.set(n.id, k);
      const times = ms.map(nodeTime).filter((t): t is string => !!t).sort();
      nodes.push({
        id: k, type: "reports", kind: "report", title: `报告 · ${k.slice(4)}`, what: `${ms.length} 份报告 / 日志`, stage: 6,
        exp: null, members: ms, status: STATUS_RANK.find((s) => ms.some((m) => m.status === s)) ?? "ok", running: false,
        done: ms.length, total: ms.length, issueCount: ms.reduce((s, m) => s + m.issues.length, 0),
        noteCount: ms.reduce((s, m) => s + m.notes.length, 0), time: times[0] ?? null, seeds: [],
      });
    }
  }
  const runningCard = new Map(nodes.map((n) => [n.id, n.running]));
  const acc = new Map<string, XEdge & { set: Set<string> }>();
  for (const a of doc.arrows as GArrow[]) {
    const srcMap = (a.params?.edge_sources ?? {}) as Record<string, EdgeSource>;
    for (const i of a.inputs) {
      const s = viewOf.get(i);
      if (!s) continue;
      for (const out of a.outputs) {
        const t = viewOf.get(out);
        if (!t || t === s) continue;
        const key = `${s}->${t}`;
        let e = acc.get(key);
        if (!e) {
          e = { id: key, source: s, target: t, types: [], typeCounts: {}, count: 0, arrows: [], edgeSource: "structural",
                running: false, label: "", set: new Set() };
          acc.set(key, e);
        }
        const es = srcMap[i] ?? a.edge_source;
        if (WEAK.indexOf(es) > WEAK.indexOf(e.edgeSource)) e.edgeSource = es;
        if (!e.set.has(a.id)) {
          e.set.add(a.id);
          e.arrows.push(a.id);
          e.typeCounts[a.type] = (e.typeCounts[a.type] ?? 0) + 1;
        }
        if (a.status === "running" || runningCard.get(t)) e.running = true;
      }
    }
  }
  const edges: XEdge[] = [...acc.values()].map(({ set, ...e }) => ({
    ...e, count: set.size, types: Object.keys(e.typeCounts).sort(), label: edgeLabel(e.typeCounts),
  }));
  return { nodes, edges, viewOf };
}

/** experiments without the backend's grouping (older snapshots): one experiment per node */
export function singletonExperiments(doc: GraphDoc): Experiment[] {
  const stage: Partial<Record<Kind, number>> = { qset: 0, answers: 1, prefill: 2, ptail: 2, screen: 3, router: 3, probe: 3, routing: 4, read: 5 };
  return doc.nodes.filter((n) => !ATTACH.includes(n.kind)).map((n) => ({
    id: `e_${n.id}`, kind: n.kind, key: n.id, stage: stage[n.kind] ?? 6, title: n.label, what: "", members: [n.id],
    coverage: { cells: {}, extra: [], missing: [], per_cell: false }, done: n.status === "ok" ? 1 : 0, total: 1,
    status: n.status, time: { start: n.created ?? n.updated, end: n.updated }, machines: n.machine ? [n.machine] : [],
    metrics: { cells: {} }, issues: n.issues, notes: n.notes.length, attachments: [], attachments_total: 0,
  }));
}
