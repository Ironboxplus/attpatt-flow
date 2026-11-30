// Layout of the experiment view: one global ELK layered graph, left to right.  The stage of a card is an ELK
// partition (question set -> answers -> prefill / features -> screen / router / probe -> routing -> routed answers ->
// read -> reports), so every stage is its own band of columns; inside a layer ELK reduces edge crossings and keeps the
// input order (stage, then start time, then id) where it is free to, so earlier experiments sit higher.  Tall layers
// are wrapped into sub-columns (placement).  The layout runs in a web worker (elk.worker.ts).
import type { XNode, XView } from "./xview";

export const NODE_SIZE = {
  step: { w: 312, h: 138 },
  exp: { w: 288, h: 112 },
  member: { w: 228, h: 58 },
  reports: { w: 240, h: 58 },
} as const;

export function sizeOf(n: XNode): { w: number; h: number } {
  return NODE_SIZE[n.type];
}

// ELK partitions are integers in order; stages may be halves (routed answers sit between routing and read)
export function partitionOf(stage: number): number {
  return Math.round(stage * 2);
}

export interface ElkChild { id: string; width: number; height: number; layoutOptions?: Record<string, string> }
export interface ElkGraph {
  id: string;
  layoutOptions: Record<string, string>;
  children: ElkChild[];
  edges: { id: string; sources: string[]; targets: string[] }[];
}

export const ELK_OPTIONS: Record<string, string> = {
  "elk.algorithm": "layered",
  "elk.direction": "RIGHT",
  "elk.partitioning.activate": "true",
  "elk.separateConnectedComponents": "false",
  "elk.spacing.nodeNode": "18",
  "elk.layered.spacing.nodeNodeBetweenLayers": "84",
  "elk.layered.layering.strategy": "LONGEST_PATH",           // network simplex took ~10 s on 474 cards, this ~1 s
  "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
  "elk.layered.nodePlacement.strategy": "BRANDES_KOEPF",
};

export function elkGraph(view: XView): ElkGraph {
  const order = [...view.nodes].sort((a, b) =>
    a.stage - b.stage || (a.time === null ? 1 : 0) - (b.time === null ? 1 : 0) || (a.time ?? "").localeCompare(b.time ?? "")
    || a.id.localeCompare(b.id));
  return {
    id: "root",
    layoutOptions: ELK_OPTIONS,
    children: order.map((n) => {
      const s = sizeOf(n);
      return { id: n.id, width: s.w, height: s.h, layoutOptions: { "elk.partitioning.partition": String(partitionOf(n.stage)) } };
    }),
    edges: view.edges.map((e) => ({ id: e.id, sources: [e.source], targets: [e.target] })),
  };
}

/** what the layout depends on: the cards (id, size, stage, order) and the edges between them.  The model / dataset
 * filter changes neither (plan 7.5), so a layout is computed once per card set and reused. */
export function layoutKey(view: XView): string {
  const g = elkGraph(view);
  return g.children.map((c) => `${c.id}:${c.width}x${c.height}:${c.layoutOptions?.["elk.partitioning.partition"]}`).join("|")
    + "#" + g.edges.map((e) => e.id).join("|");
}

export interface Placement {
  positions: Record<string, { x: number; y: number }>;
  columns: { stage: number; x: number }[];
  width: number;
  height: number;
}

export interface ElkResult { children: { id: string; x: number; y: number }[]; width: number; height: number }

export const WRAP = 22;          // a layer with more cards than this is wrapped into side-by-side sub-columns
const SUB_GAP = 28;
const LAYER_GAP = 84;
const V_GAP = 18;

/** positions from the ELK result.  ELK gives the layers (x) and the order inside a layer (y); a layer with more than
 * `wrap` cards (two hundred answer runs would make one column tens of thousands of pixels tall) is cut into
 * sub-columns of `wrap` cards, in ELK's order, column by column; later layers move right.  One header per stage at
 * the left edge of its first column. */
export function placement(view: XView, r: ElkResult, pad = 40, wrap = WRAP): Placement {
  const byId = new Map(view.nodes.map((n) => [n.id, n]));
  const layers = new Map<number, { id: string; x: number; y: number }[]>();
  for (const c of r.children) {
    if (!byId.has(c.id)) continue;
    const k = Math.round(c.x);
    layers.set(k, [...(layers.get(k) ?? []), c]);
  }
  const positions: Placement["positions"] = {};
  const first = new Map<number, number>();
  let cursor = pad;
  let height = 0;
  const top = pad + 28;
  for (const x of [...layers.keys()].sort((a, b) => a - b)) {
    const cs = layers.get(x)!.sort((a, b) => a.y - b.y);
    const w = Math.max(...cs.map((c) => sizeOf(byId.get(c.id)!).w));
    // every layer is stacked from the top in ELK's order: ELK aligns short layers with a tall neighbour, which
    // would leave them tens of thousands of pixels down once that neighbour is wrapped
    const subs = Math.ceil(cs.length / wrap);
    for (let j = 0; j < subs; j++) {
      let y = top;
      for (const c of cs.slice(j * wrap, (j + 1) * wrap)) {
        const n = byId.get(c.id)!;
        positions[c.id] = { x: cursor + j * (w + SUB_GAP), y };
        y += sizeOf(n).h + V_GAP;
        first.set(n.stage, Math.min(first.get(n.stage) ?? Infinity, cursor));
      }
      height = Math.max(height, y);
    }
    cursor += subs * (w + SUB_GAP) - SUB_GAP + LAYER_GAP;
  }
  const columns = [...first.entries()].sort((a, b) => a[0] - b[0]).map(([stage, x]) => ({ stage, x }));
  return { positions, columns, width: cursor + pad, height: height + pad };
}
