import type { GEvent, GNode } from "../types";
import { nodeTime } from "./filter";

export interface Bin {
  start: string;
  end: string;
  total: number;
  node: number;
  read: number;
  journal: number;
  arrow: number;
}

export function eventRange(events: GEvent[]): [string, string] | null {
  if (!events.length) return null;
  let lo = events[0].time, hi = events[0].time;
  for (const e of events) {
    if (e.time < lo) lo = e.time;
    if (e.time > hi) hi = e.time;
  }
  return [lo, hi];
}

/** the range holding the bulk of the events: from the q-quantile to the last event; `before` = events earlier */
export function focusRange(events: GEvent[], q: number): { range: [string, string]; before: number } | null {
  if (!events.length) return null;
  const ts = events.map((e) => e.time).sort();
  const lo = ts[Math.min(ts.length - 1, Math.floor(q * ts.length))];
  const before = ts.filter((t) => t < lo).length;
  return { range: [lo, ts[ts.length - 1]], before };
}

export const ms = (t: string) => Date.parse(t);
export const iso = (x: number) => new Date(x).toISOString().replace(/\.\d{3}Z$/, "Z");

export function bins(events: GEvent[], range: [string, string] | null, n: number): Bin[] {
  if (!range) return [];
  const a = ms(range[0]), b = ms(range[1]) + 1;
  const w = (b - a) / n;
  const out: Bin[] = Array.from({ length: n }, (_, i) => ({
    start: iso(a + i * w), end: iso(a + (i + 1) * w), total: 0, node: 0, read: 0, journal: 0, arrow: 0,
  }));
  for (const e of events) {
    const i = Math.min(n - 1, Math.max(0, Math.floor((ms(e.time) - a) / w)));
    const b2 = out[i];
    b2.total += 1;
    if (e.kind === "journal") b2.journal += 1;
    else if (e.kind === "read") b2.read += 1;
    else if (e.kind.startsWith("arrow")) b2.arrow += 1;
    else b2.node += 1;
  }
  return out;
}

/** ids of the nodes that exist at time t (replay) */
export function visibleAt(nodes: GNode[], t: string): Set<string> {
  const s = new Set<string>();
  for (const n of nodes) {
    const x = nodeTime(n);
    if (!x || x <= t) s.add(n.id);
  }
  return s;
}
