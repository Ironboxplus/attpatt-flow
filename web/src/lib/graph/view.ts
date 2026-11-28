// What the canvas shows: filtered nodes, seed stacks (partition aggregation, after Dagster), aggregated edges.
import type { EdgeSource, GArrow, GNode, GraphDoc, Kind, Partition, Status } from "../types";
import { matchesFilter, nodeTime, type Filter } from "./filter";

export { nodeTime };

// stage column of each kind, left to right: question set -> answers -> prefill / features -> screen / router / probe
// -> routing -> read; reports and notes as a side column
export const STAGE: Record<Kind, number> = {
  qset: 0, answers: 1, prefill: 2, ptail: 2, screen: 3, router: 3, probe: 3, routing: 4, read: 5, report: 6, note: 6,
  unclassified: 6,
};

export interface VNode {
  id: string;
  kind: Kind;
  label: string;
  lane: string;
  stage: number;
  members: GNode[];
  status: Status;
  running: boolean;
  value: number | null;          // read: mean router value (pp)
  minusFixed: number | null;     // read: mean router − fixed
  seeds: number[];
  time: string | null;
  partition: Partition;
  machines: string[];
  noteCount: number;
  issueCount: number;
}

export interface VEdge {
  id: string;
  source: string;
  target: string;
  edgeSource: EdgeSource;
  running: boolean;
  count: number;
  types: string[];
  crossLane: boolean;
}

export interface View {
  nodes: VNode[];
  edges: VEdge[];
  lanes: string[];
}

export interface ViewOptions {
  filter: Filter;
  expanded: Set<string>;
  cells: [string, string][];
  scope: "cells" | "all";
  runningPaths?: string[];
}

const STATUS_RANK: Status[] = ["running", "failed", "partial", "ok", "legacy", "foreign"];
const WEAK: EdgeSource[] = ["structural", "convention", "journal"];

export function laneOf(n: GNode, cells: [string, string][]): string {
  const { model, dataset } = n.partition;
  if (model && dataset && cells.some(([m, d]) => m === model && d === dataset)) return `${model}|${dataset}`;
  if (model) return `${model}|*`;
  return "*";
}

function mean(xs: (number | null | undefined)[]): number | null {
  const v = xs.filter((x): x is number => typeof x === "number" && Number.isFinite(x));
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
}

function isRunning(n: GNode, paths: string[]): boolean {
  if (n.status === "running") return true;
  return paths.length > 0 && n.paths.some((p) => paths.some((r) => p === r || p.startsWith(r + "/")));
}

function shortLabel(members: GNode[]): string {
  if (members.length === 1) return members[0].label;
  const a = members[0].label;
  // strip the seed from the label of the first member: p2s3/gpqa_train -> p2·s*/gpqa_train
  return a.replace(/(test[br]?|s|r)(\d+)(?=[/_.]|$)/, "$1*");
}

// answers generated from a routing decision sit between the routing and the read
export const ROUTED_ANSWERS_STAGE = (STAGE.routing + STAGE.read) / 2;

export function buildView(doc: GraphDoc, o: ViewOptions): View {
  const running = o.runningPaths ?? [];
  const routed = new Set<string>();
  for (const a of doc.arrows) if (a.type === "generate_routed") for (const out of a.outputs) routed.add(out);
  const stageOf = (n: GNode) => (n.kind === "answers" && routed.has(n.id) ? ROUTED_ANSWERS_STAGE : STAGE[n.kind]);
  const keep = doc.nodes.filter((n) => {
    if (!matchesFilter(n, o.filter)) return false;
    if (o.scope === "cells") {
      const l = laneOf(n, o.cells);
      return l !== "*" && !l.endsWith("|*");
    }
    return true;
  });
  // group -> members (stacks only for groups with two or more visible members)
  const byGroup = new Map<string, GNode[]>();
  for (const n of keep) {
    if (n.group && n.kind !== "qset") {
      const k = `stack:${n.group}`;
      byGroup.set(k, [...(byGroup.get(k) ?? []), n]);
    }
  }
  const viewOf = new Map<string, string>();
  const vnodes: VNode[] = [];
  const done = new Set<string>();
  const make = (id: string, members: GNode[]): VNode => {
    const first = members[0];
    const status = STATUS_RANK.find((s) => members.some((m) => m.status === s)) ?? "ok";
    const times = members.map(nodeTime).filter((t): t is string => !!t).sort();
    return {
      id, kind: first.kind, label: shortLabel(members), lane: laneOf(first, o.cells), stage: stageOf(first),
      members, status, running: members.some((m) => isRunning(m, running)),
      value: first.kind === "read" ? mean(members.map((m) => m.metrics.router_value as number)) : null,
      minusFixed: first.kind === "read" ? mean(members.map((m) => m.metrics.router_minus_fixed as number)) : null,
      seeds: [...new Set(members.flatMap((m) => m.partition.seeds))].sort((a, b) => a - b),
      time: times.length ? times[times.length - 1] : null, partition: first.partition,
      machines: [...new Set(members.map((m) => m.machine ?? "?"))].sort(),
      noteCount: members.reduce((s, m) => s + m.notes.length, 0),
      issueCount: members.reduce((s, m) => s + m.issues.length, 0),
    };
  };
  for (const n of keep) {
    if (done.has(n.id)) continue;
    const k = n.group && n.kind !== "qset" ? `stack:${n.group}` : null;
    const members = k ? byGroup.get(k)! : [n];
    if (k && members.length > 1 && !o.expanded.has(k)) {
      for (const m of members) {
        viewOf.set(m.id, k);
        done.add(m.id);
      }
      const sorted = [...members].sort((a, b) => (a.partition.seeds[0] ?? 0) - (b.partition.seeds[0] ?? 0) || a.id.localeCompare(b.id));
      vnodes.push(make(k, sorted));
    } else {
      viewOf.set(n.id, n.id);
      done.add(n.id);
      vnodes.push(make(n.id, [n]));
    }
  }
  const laneOfView = new Map(vnodes.map((v) => [v.id, v.lane]));
  const statusOf = new Map(vnodes.map((v) => [v.id, v.running]));
  const acc = new Map<string, VEdge & { arrows: Set<string>; typeSet: Set<string> }>();
  for (const a of doc.arrows as GArrow[]) {
    const srcMap = (a.params?.edge_sources ?? {}) as Record<string, EdgeSource>;
    for (const i of a.inputs) {
      const s = viewOf.get(i);
      if (!s) continue;
      for (const out of a.outputs) {
        const t = viewOf.get(out);
        if (!t || t === s) continue;
        const key = `${s}->${t}`;
        const es = srcMap[i] ?? a.edge_source;
        let e = acc.get(key);
        if (!e) {
          e = { id: key, source: s, target: t, edgeSource: es, running: false, count: 0, types: [], crossLane: false,
                arrows: new Set(), typeSet: new Set() };
          acc.set(key, e);
        }
        if (WEAK.indexOf(es) > WEAK.indexOf(e.edgeSource)) e.edgeSource = es;
        e.arrows.add(a.id);
        e.typeSet.add(a.type);
        if (a.status === "running" || statusOf.get(t)) e.running = true;
      }
    }
  }
  const edges: VEdge[] = [...acc.values()].map(({ arrows, typeSet, ...e }) => ({
    ...e, count: arrows.size, types: [...typeSet].sort(), crossLane: laneOfView.get(e.source) !== laneOfView.get(e.target),
  }));
  const laneOrder = (l: string) => {
    const i = o.cells.findIndex(([m, d]) => `${m}|${d}` === l);
    if (i >= 0) return [0, i, ""];
    if (l === "*") return [2, 0, ""];
    return [1, 0, l];
  };
  const lanes = [...new Set(vnodes.map((v) => v.lane))].sort((a, b) => {
    const x = laneOrder(a), y = laneOrder(b);
    return (x[0] as number) - (y[0] as number) || (x[1] as number) - (y[1] as number) || String(x[2]).localeCompare(String(y[2]));
  });
  return { nodes: vnodes, edges, lanes };
}
