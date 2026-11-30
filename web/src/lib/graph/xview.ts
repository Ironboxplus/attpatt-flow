// What the canvas shows (plan 7.6): one card per step of the method's flow (backend/flowgraph/experiments.py
// steps_of); a step expands in place into its variants (the setting signatures of plan 7.4), a variant into its
// members.  Edges = the arrows between members, aggregated per pair of cards, with a verb and a count.
import type { CoverageRow, EdgeSource, Experiment, GArrow, GNode, GraphDoc, Kind, Status, Step, StepCard } from "../types";
import { matchesFilter, nodeTime, type Filter } from "./filter";

export type CellState = "done" | "partial" | "running" | "failed" | "none";

export interface GridCell {
  model: string;
  dataset: string;
  state: CellState;
  seeds: number;
  value: number | null;       // read experiments: router − no insertion of this cell
}

export interface Counts { ok: number; running: number; failed: number; partial: number }

export interface XNode {
  id: string;
  type: "step" | "exp" | "member" | "reports";
  kind: Kind;
  title: string;
  what: string;
  stage: number;
  step: Step | null;          // the step of the card (a step card, or the step a variant / member belongs to)
  exp: Experiment | null;     // the variant of a variant card or a member card
  members: GNode[];
  status: Status;
  running: boolean;
  done: number;
  total: number;
  counts: Counts;
  issueCount: number;
  noteCount: number;
  time: string | null;
  seeds: number[];
  variants: number;           // step cards: variants with members on the canvas
  strategies: number | null;  // answers: insertion strategies (by content) among the members
  cells: number;              // model x dataset cells among the members
  /** no member in the picked cells (model / dataset filter): the card stays, faded, "所选格子未跑" */
  empty: boolean;
}

export interface XEdge {
  id: string;
  source: string;
  target: string;
  types: string[];
  typeCounts: Record<string, number>;
  count: number;              // arrows with both ends in the picked cells
  allCount: number;           // all arrows between the two cards
  arrows: string[];           // the counted arrows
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
  expanded: Set<string>;            // step ids (-> their variants) and variant ids (-> their members)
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
export const REPORTS_ID = "rep:all";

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

type Covered = Pick<Experiment, "coverage" | "metrics">;

export function gridOf(e: Covered, models: string[], datasets: string[]): GridCell[] {
  const out: GridCell[] = [];
  for (const m of models) {
    for (const d of datasets) {
      const key = `${m}|${d}`;
      const row = e.coverage.cells[key] ?? e.coverage.extra.find((r) => r.cell === key);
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

function inCells(n: GNode, cells: [string, string][]): boolean {
  return cells.some(([m, d]) => m === n.partition.model && d === n.partition.dataset);
}

function seedsOf(ms: GNode[]): number[] {
  return [...new Set(ms.flatMap((m) => m.partition.seeds))].sort((a, b) => a - b);
}

function cellsOf(ms: GNode[]): number {
  return new Set(ms.filter((m) => m.partition.model && m.partition.dataset)
    .map((m) => `${m.partition.model}|${m.partition.dataset}`)).size;
}

/** insertion strategies (by content, no insertion left out) of answers members, from their read setting */
export function strategiesOf(ms: GNode[]): string[] {
  const out = new Set<string>();
  for (const m of ms) {
    const v = m.setting?.arms?.value;
    if (!Array.isArray(v)) continue;
    for (const item of v) {
      const spec = String(item).replace(/ ×\d+$/, "");
      if (!spec.startsWith("BaselineStrategy")) out.add(spec);
    }
  }
  return [...out].sort();
}

function memberTitle(n: GNode): string {
  const p = n.partition;
  const s = p.seeds.length ? ` · s${p.seeds.join(",")}` : "";
  return p.model || p.dataset ? `${p.model ?? "–"} · ${p.dataset ?? "–"}${s}` : n.label;
}

const STATUS_RANK: Status[] = ["running", "failed", "partial", "ok", "legacy", "foreign"];

/** whether the model / dataset filter picks cells (plan 7.5: it picks the cells to look at, never the cards) */
export function picksCells(f: Filter): boolean {
  return f.models.length > 0 || f.datasets.length > 0;
}

/** a "model|dataset" cell is in the picked cells */
export function cellPicked(f: Filter, cell: string): boolean {
  const [m, d] = cell.split("|");
  return (!f.models.length || f.models.includes(m)) && (!f.datasets.length || f.datasets.includes(d));
}

function cellRows(e: Covered): [string, CoverageRow][] {
  return [...Object.entries(e.coverage.cells), ...e.coverage.extra.map((r) => [r.cell, r] as [string, CoverageRow])];
}

/** done / total / counts / status over the picked cells (all cells without a model / dataset filter), from the
 * coverage (one unit = one cell x seed, as the backend counts them) */
function progress(e: Covered & { status: Status }, f: Filter, sel: GNode[], run: boolean) {
  const c: Counts = { ok: 0, running: 0, failed: 0, partial: 0 };
  for (const [cell, r] of cellRows(e)) {
    if (!cellPicked(f, cell)) continue;
    c.ok += r.seeds_ok;
    c.running += r.seeds_running;
    c.failed += r.seeds_failed;
    c.partial += r.seeds_partial;
  }
  let done = c.ok, total = c.ok + c.running + c.failed + c.partial;
  if (!total && sel.length) {                         // members outside the cell grid of the coverage
    total = sel.length;
    done = sel.filter((n) => n.status === "ok").length;
    for (const n of sel) {
      if (n.status === "running") c.running++;
      else if (n.status === "failed") c.failed++;
      else if (n.status === "partial") c.partial++;
      else c.ok++;
    }
  }
  const own = e.status === "legacy" || e.status === "foreign" ? e.status : "ok";
  const status: Status = c.failed ? "failed" : c.running || run ? "running" : c.partial ? "partial"
    : total ? (STATUS_RANK.find((s) => sel.some((m) => m.status === s)) === "failed" ? "failed" : own) : own;
  return { done, total, counts: c, status };
}

export function buildXView(doc: GraphDoc, o: XOptions): XView {
  const running = o.runningPaths ?? [];
  const byId = new Map(doc.nodes.map((n) => [n.id, n]));
  const expById = new Map((doc.experiments ?? []).map((e) => [e.id, e]));
  const nodes: XNode[] = [];
  const viewOf = new Map<string, string>();
  // the cards come from every filter except model / dataset; those only pick which members count (plan 7.5)
  const base = { ...o.filter, kinds: [], models: [], datasets: [] };
  const cellsOn = picksCells(o.filter);
  const picked = new Set<string>();
  const pick = (ms: GNode[]) => {
    const sel = cellsOn ? ms.filter((n) => matchesFilter(n, { ...o.filter, kinds: [] })) : ms;
    for (const n of sel) picked.add(n.id);
    return sel;
  };
  const card = (x: Omit<XNode, "strategies" | "cells"> & { strategies?: number | null }): XNode => ({
    ...x, strategies: x.strategies ?? (x.kind === "answers" ? strategiesOf(x.members).length : null), cells: cellsOf(x.members),
  });
  const membersOf = (e: Experiment) => e.members.map((id) => byId.get(id)).filter((n): n is GNode => !!n)
    .filter((n) => matchesFilter(n, base));

  // a snapshot without steps (older exports): every experiment is shown as its own (always open) step
  const legacy = !doc.steps;
  for (const st of doc.steps ?? singletonSteps(doc.experiments ?? [])) {
    if (o.filter.kinds.length && !o.filter.kinds.includes(st.kind)) continue;
    const vs = st.variants.map((id) => expById.get(id)).filter((e): e is Experiment => !!e)
      .map((e) => ({ e, shown: membersOf(e) })).filter((v) => v.shown.length);
    const shown = vs.flatMap((v) => v.shown);
    if (!shown.length) continue;
    if (o.scope === "cells" && !shown.some((n) => inCells(n, o.cells))) continue;
    if (!legacy && !o.expanded.has(st.id)) {
      const sel = pick(shown);
      const run = sel.some((n) => isRunning(n, running));
      for (const n of shown) viewOf.set(n.id, st.id);
      const p = progress(st, o.filter, sel, run);
      nodes.push(card({
        id: st.id, type: "step", kind: st.kind, title: st.title, what: st.what, stage: st.stage, step: st, exp: null,
        members: sel, status: p.status, running: run, done: p.done, total: p.total, counts: p.counts,
        issueCount: st.issues.length, noteCount: st.notes, time: st.time.start ?? st.time.end, seeds: seedsOf(sel),
        variants: vs.length, empty: cellsOn && !sel.length,
      }));
      continue;
    }
    for (const { e, shown: es } of vs) {
      const sel = pick(es);
      const run = sel.some((n) => isRunning(n, running));
      if (o.expanded.has(e.id)) {
        const inSel = new Set(sel.map((n) => n.id));
        for (const n of es) {
          viewOf.set(n.id, n.id);
          const off = !inSel.has(n.id);
          nodes.push(card({
            id: n.id, type: "member", kind: e.kind, title: memberTitle(n), what: n.label, stage: e.stage, step: st, exp: e,
            members: off ? [] : [n], status: n.status, running: !off && isRunning(n, running),
            done: !off && n.status === "ok" ? 1 : 0, total: off ? 0 : 1, counts: { ok: 0, running: 0, failed: 0, partial: 0 },
            issueCount: n.issues.length, noteCount: n.notes.length, time: nodeTime(n), seeds: n.partition.seeds,
            variants: 0, empty: off,
          }));
        }
        continue;
      }
      for (const n of es) viewOf.set(n.id, e.id);
      const p = cellsOn ? progress(e, o.filter, sel, run)
        : { ...progress(e, o.filter, sel, run), done: e.done, total: e.total,
            status: run && e.status !== "failed" ? "running" as Status : e.status };
      nodes.push(card({
        id: e.id, type: "exp", kind: e.kind, title: e.title, what: e.what, stage: e.stage, step: st, exp: e, members: sel,
        status: p.status, running: run, done: p.done, total: p.total, counts: p.counts,
        issueCount: e.issues.length, noteCount: e.notes, time: e.time.start ?? e.time.end, seeds: seedsOf(sel),
        variants: 1, empty: cellsOn && !sel.length,
      }));
    }
  }
  if (o.showReports) {
    // reports and logs: one card (plan 7.6), not one per run root
    const all = doc.nodes.filter((n) => ATTACH.includes(n.kind) && matchesFilter(n, base));
    if (all.length) {
      for (const n of all) viewOf.set(n.id, REPORTS_ID);
      const ms = pick(all);
      const times = all.map(nodeTime).filter((t): t is string => !!t).sort();
      nodes.push(card({
        id: REPORTS_ID, type: "reports", kind: "report", title: "报告和日志", what: `${all.length} 份报告、日志和记录，附在相关步骤上`,
        stage: 6, step: null, exp: null, members: ms, status: STATUS_RANK.find((s) => ms.some((m) => m.status === s)) ?? "ok",
        running: false, done: ms.length, total: ms.length, counts: { ok: ms.length, running: 0, failed: 0, partial: 0 },
        issueCount: ms.reduce((s, m) => s + m.issues.length, 0), noteCount: ms.reduce((s, m) => s + m.notes.length, 0),
        time: times[0] ?? null, seeds: [], variants: 0, empty: cellsOn && !ms.length,
      }));
    }
  }
  const runningCard = new Map(nodes.map((n) => [n.id, n.running]));
  const acc = new Map<string, XEdge & { set: Set<string>; all: Set<string> }>();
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
          e = { id: key, source: s, target: t, types: [], typeCounts: {}, count: 0, allCount: 0, arrows: [],
                edgeSource: "structural", running: false, label: "", set: new Set(), all: new Set() };
          acc.set(key, e);
        }
        const es = srcMap[i] ?? a.edge_source;
        if (WEAK.indexOf(es) > WEAK.indexOf(e.edgeSource)) e.edgeSource = es;
        e.all.add(a.id);
        // counted when both ends are in the picked cells (always, without a model / dataset filter)
        if (picked.has(i) && picked.has(out) && !e.set.has(a.id)) {
          e.set.add(a.id);
          e.arrows.push(a.id);
          e.typeCounts[a.type] = (e.typeCounts[a.type] ?? 0) + 1;
        }
        if (a.status === "running" || runningCard.get(t)) e.running = true;
      }
    }
  }
  const edges: XEdge[] = [...acc.values()].map(({ set, all, ...e }) => ({
    ...e, count: set.size, allCount: all.size, types: Object.keys(e.typeCounts).sort(),
    label: set.size ? edgeLabel(e.typeCounts) : `所选格子 0 · 全部 ${all.size}`,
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

/** steps without the backend's step grouping (older snapshots): one step per experiment */
export function singletonSteps(exps: Experiment[]): Step[] {
  return exps.map((e) => ({
    id: `s_${e.id}`, role: e.kind, kind: e.kind, stage: e.stage, title: e.title, what: e.what, variants: [e.id],
    members: e.members, coverage: e.coverage, done: e.done, total: e.total,
    counts: { ok: e.done, running: 0, failed: 0, partial: Math.max(0, e.total - e.done) }, status: e.status,
    strategies: null, seeds: [], time: e.time, machines: e.machines, metrics: e.metrics, issues: e.issues, notes: e.notes,
  }));
}

const TRIAL_ROOT = /(^|[/_\-.])(dry|smoke|pilot)/i;

/** the marks of a member in a step's member list (plan 7.6): 试跑 (at most 50 questions, or a dry / smoke / pilot run
 * root), 重复 / 已被替代 (the variant's member_marks), 设置未读到 (in the unread variant), 从别的机器拷来 */
export function memberMarks(n: GNode, e: Experiment | null): string[] {
  const out: string[] = [];
  const nums = (n.partition.range ?? "all").match(/\d+/g)?.map(Number) ?? [];
  const size = nums.length >= 2 ? Math.abs(nums[1] - nums[0]) : nums.length === 1 ? nums[0] : Infinity;
  if (size <= 50 || n.paths.some((p) => TRIAL_ROOT.test(p.split("/").slice(0, -1).join("/")))) out.push("试跑");
  const m = e?.member_marks?.[n.id];
  if (m?.startsWith("重复")) out.push("重复");
  if (m?.startsWith("已被替代")) out.push("已被替代");
  if (e?.setting_complete === false) out.push("设置未读到");
  if (n.source === "foreign" || n.status === "foreign") out.push("从别的机器拷来");
  return out;
}

export interface VariantPair { source: string; target: string; count: number }

/** an edge between two cards, by the variants (experiments) it connects: arrows counted per variant pair */
export function variantPairs(doc: GraphDoc, view: XView, e: XEdge): VariantPair[] {
  const expOf = new Map<string, string>();
  for (const x of doc.experiments ?? []) for (const m of x.members) expOf.set(m, x.id);
  const ids = new Set(e.arrows);
  const acc = new Map<string, Set<string>>();
  for (const a of doc.arrows) {
    if (!ids.has(a.id)) continue;
    for (const i of a.inputs) {
      if (view.viewOf.get(i) !== e.source) continue;
      for (const o of a.outputs) {
        if (view.viewOf.get(o) !== e.target) continue;
        const k = `${expOf.get(i) ?? i}\u0000${expOf.get(o) ?? o}`;
        acc.set(k, (acc.get(k) ?? new Set()).add(a.id));
      }
    }
  }
  return [...acc.entries()].map(([k, s]) => {
    const [source, target] = k.split("\u0000");
    return { source, target, count: s.size };
  }).sort((a, b) => b.count - a.count || a.source.localeCompare(b.source) || a.target.localeCompare(b.target));
}

export interface AggCell { value: number | null; seeds: number; n: number }

/** the step's table (plan 7.6) for the picked models x datasets: rows as the backend gave them, one column per
 * cell, null where the cell did not run */
export function aggTable(c: StepCard, models: string[], datasets: string[]):
  { columns: string[]; rows: { key: string; label: string; cells: (AggCell | null)[] }[] } {
  const columns = models.flatMap((m) => datasets.map((d) => `${m}|${d}`));
  const rows = c.rows.map((r) => ({
    key: r.key, label: r.label,
    cells: columns.map((col) => {
      const x = c.cells[r.key]?.[col];
      return x ? { value: x.value, seeds: x.seeds.length, n: x.n } : null;
    }),
  })).filter((r) => r.cells.some((x) => x));
  return { columns, rows };
}
