import type { VEdge } from "./view";

/** Edges drawn on the canvas: edges inside a lane always; edges that leave the lane only on the selected chain. */
export function visibleEdges(edges: VEdge[], chain: { edges: Set<string> } | null): VEdge[] {
  return edges.filter((e) => !e.crossLane || (chain !== null && chain.edges.has(e.id)));
}
