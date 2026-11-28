// Layout: ELK layered (left to right) inside each lane for the vertical order (crossing minimisation); the x of a
// node is its stage column, shared by every lane, so the stages line up down the page (Kedro's layer bands, turned
// sideways).  Within a column nodes keep ELK's order and are pushed apart so they never overlap.
import type { View, VNode } from "./view";

export const NODE_W = 236;
export const NODE_H = 58;

export interface ElkChild {
  id: string;
  width: number;
  height: number;
  layoutOptions?: Record<string, string>;
}
export interface ElkLane {
  id: string;
  layoutOptions: Record<string, string>;
  children: ElkChild[];
  edges: { id: string; sources: string[]; targets: string[] }[];
}

const LANE_OPTIONS: Record<string, string> = {
  "elk.algorithm": "layered",
  "elk.direction": "RIGHT",
  "elk.partitioning.activate": "true",
  "elk.spacing.nodeNode": "14",
  "elk.layered.spacing.nodeNodeBetweenLayers": "48",
  "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
  "elk.layered.nodePlacement.strategy": "BRANDES_KOEPF",
};

// ELK partitions are integers in order; stages may be halves (routed answers sit between routing and read)
export function partitionOf(stage: number): number {
  return Math.round(stage * 2);
}

export function nodeHeight(v: VNode): number {
  return NODE_H + (v.members.length > 1 ? 8 : 0);
}

export function elkInput(view: View): ElkLane[] {
  return view.lanes.map((lane) => {
    const nodes = view.nodes.filter((n) => n.lane === lane);
    const ids = new Set(nodes.map((n) => n.id));
    return {
      id: lane,
      layoutOptions: LANE_OPTIONS,
      children: nodes.map((n) => ({
        id: n.id, width: NODE_W, height: nodeHeight(n),
        layoutOptions: { "elk.partitioning.partition": String(partitionOf(n.stage)) },
      })),
      edges: view.edges.filter((e) => ids.has(e.source) && ids.has(e.target))
        .map((e) => ({ id: e.id, sources: [e.source], targets: [e.target] })),
    };
  });
}

export interface PlacedLaneIn {
  id: string;
  height: number;
  nodes: { id: string; stage: number; y: number; h?: number }[];
}
export interface Placement {
  lanes: { id: string; y: number; height: number; width: number }[];
  positions: Record<string, { x: number; y: number }>;
  columns: { stage: number; x: number }[];
}

export function placeLanes(lanes: PlacedLaneIn[], o: { colWidth: number; gap: number; header: number; pad?: number; minWidth?: number }): Placement {
  const pad = o.pad ?? 24;
  let y = 0;
  // one column per stage present (half stages included), shared by all lanes
  const stages = [...new Set(lanes.flatMap((l) => l.nodes.map((n) => n.stage)))].sort((a, b) => a - b);
  const colOf = new Map(stages.map((s, i) => [s, i]));
  const out: Placement = { lanes: [], positions: {}, columns: stages.map((s, i) => ({ stage: s, x: pad + i * o.colWidth })) };
  const width = Math.max(o.minWidth ?? 0, pad * 2 + Math.max(0, stages.length - 1) * o.colWidth + NODE_W);
  for (const l of lanes) {
    const cols = new Map<number, { id: string; y: number; h: number }[]>();
    for (const n of l.nodes) cols.set(n.stage, [...(cols.get(n.stage) ?? []), { id: n.id, y: n.y, h: n.h ?? NODE_H }]);
    let bottom = 0;
    for (const [stage, ns] of cols) {
      ns.sort((a, b) => a.y - b.y);
      let next = 0;
      for (const n of ns) {
        const yy = Math.max(n.y, next);
        out.positions[n.id] = { x: pad + colOf.get(stage)! * o.colWidth, y: y + o.header + yy };
        next = yy + n.h + 10;
        bottom = Math.max(bottom, next);
      }
    }
    const height = o.header + Math.max(l.height, bottom) + pad;
    out.lanes.push({ id: l.id, y, height, width });
    y += height + o.gap;
  }
  return out;
}
