// Selection, highlighted chain, cell highlight and replay live in one zustand store.  A card subscribes with a
// selector that gives only its own flags (useShallow), so a selection re-renders the cards whose flags change, not
// every card (React Flow performance guide: keep derived state out of the nodes array).
import { createStore, useStore } from "zustand";
import { useShallow } from "zustand/react/shallow";

export interface Chain {
  up: Set<string>;
  down: Set<string>;
  edges: Set<string>;
}

export interface FlowState {
  selected: string | null;
  chain: Chain | null;
  edge: string | null;                 // selected edge (side panel: what this edge did)
  highlight: Set<string> | null;       // cards covering the cell picked in the matrix
  future: Set<string> | null;          // replay: cards that exist at the cursor (others fade out)
  select: (id: string | null, chain?: Chain | null) => void;
  selectEdge: (id: string | null) => void;
  setHighlight: (s: Set<string> | null) => void;
  setFuture: (s: Set<string> | null) => void;
}

export function createFlowStore() {
  return createStore<FlowState>()((set) => ({
    selected: null, chain: null, edge: null, highlight: null, future: null,
    select: (id, chain = null) => set({ selected: id, chain: id ? chain : null, edge: null }),
    selectEdge: (id) => set({ edge: id, selected: null, chain: null }),
    setHighlight: (s) => set({ highlight: s }),
    setFuture: (s) => set({ future: s }),
  }));
}

export const flowStore = createFlowStore();

// A card's own flags change only when the card itself enters or leaves the selection, the chain, the highlighted
// cell or the replay; "everything else fades" is one attribute on the canvas (canvasFlags) and a CSS rule, so a click
// re-renders the few cards on the chain, not all of them.
export interface NodeFlags { selected: boolean; hi: boolean; lit: boolean; future: boolean }

export function nodeFlags(s: FlowState, id: string): NodeFlags {
  return {
    selected: s.selected === id,
    hi: !!s.chain && (s.chain.up.has(id) || s.chain.down.has(id)),
    lit: s.highlight !== null && s.highlight.has(id),
    future: s.future !== null && !s.future.has(id),
  };
}

export interface EdgeFlags { hi: boolean; selected: boolean }

export function edgeFlags(s: FlowState, id: string): EdgeFlags {
  return { hi: !!s.chain && s.chain.edges.has(id), selected: s.edge === id };
}

export interface CanvasFlags { sel: boolean; hl: boolean }

export function canvasFlags(s: FlowState): CanvasFlags {
  return { sel: s.selected !== null || s.edge !== null, hl: s.highlight !== null };
}

export function useFlow<T>(sel: (s: FlowState) => T): T {
  return useStore(flowStore, sel);
}

export function useNodeFlags(id: string): NodeFlags {
  return useStore(flowStore, useShallow((s: FlowState) => nodeFlags(s, id)));
}

export function useEdgeFlags(id: string): EdgeFlags {
  return useStore(flowStore, useShallow((s: FlowState) => edgeFlags(s, id)));
}
