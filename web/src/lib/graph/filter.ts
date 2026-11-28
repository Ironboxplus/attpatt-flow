import type { GNode, Kind } from "../types";

export interface Filter {
  models: string[];        // empty = all
  datasets: string[];
  splits: string[];
  kinds: Kind[];
  machines: string[];
  since: string | null;
  until: string | null;
}

export const ALL_FILTER: Filter = { models: [], datasets: [], splits: [], kinds: [], machines: [], since: null, until: null };

export function nodeTime(n: GNode): string | null {
  return n.updated ?? n.created;
}

export function matchesFilter(n: GNode, f: Filter): boolean {
  const p = n.partition;
  if (f.models.length && !f.models.includes(p.model ?? "")) return false;
  if (f.datasets.length && !f.datasets.includes(p.dataset ?? "")) return false;
  if (f.splits.length && !f.splits.includes(p.split ?? "")) return false;
  if (f.kinds.length && !f.kinds.includes(n.kind)) return false;
  if (f.machines.length && !f.machines.includes(n.machine ?? "")) return false;
  const t = nodeTime(n);
  if (f.since && (!t || t < f.since)) return false;
  if (f.until && (!t || t > f.until)) return false;
  return true;
}
