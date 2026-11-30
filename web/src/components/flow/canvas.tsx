"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background, BackgroundVariant, Controls, MiniMap, ReactFlow, ReactFlowProvider, useReactFlow, useViewportStore as useRF,
  ViewportPortal, type Node,
} from "@xyflow/react";
import { LoaderCircle } from "lucide-react";
import type { XView } from "@/lib/graph/xview";
import type { Placement } from "@/lib/graph/xlayout";
import { sizeOf } from "@/lib/graph/xlayout";
import { kindColor, type Theme } from "@/lib/graph/palette";
import { canvasFlags, flowStore } from "@/lib/graph/store";
import { ExpNode, MemberNode, type XNodeType } from "./exp-node";
import { FlowEdge, type FlowEdgeType } from "./flow-edge";

const nodeTypes = { exp: ExpNode, member: MemberNode };
const edgeTypes = { flow: FlowEdge };

const STAGE_TITLES: [number, string][] = [
  [0, "题集"], [1, "回答"], [2, "预填充 · 特征"], [3, "筛选 · router · 探针"], [4, "路由决定"], [4.5, "按路由生成的回答"],
  [5, "读数"], [6, "其他 · 报告"],
];

export interface CanvasProps {
  view: XView;
  placement: Placement | null;
  layingOut: boolean;
  theme: Theme;
  models: string[];
  datasets: string[];
  focusNode: { id: string; nonce: number } | null;
  onSelect: (id: string | null) => void;
  onSelectEdge: (id: string) => void;
  onToggle: (id: string) => void;
  /** a phone: open at a zoom where card titles are readable, larger controls, no page scrolling over the canvas */
  mobile?: boolean;
}

// a phone opens at this zoom (a 280 px card is ~240 px wide, its 13 px title ~11 px): readable, one column at a time
export const MOBILE_ZOOM = 0.85;

function Camera({ placement, focusNode, layoutKey, mobile }: { placement: Placement | null; focusNode: CanvasProps["focusNode"]; layoutKey: string; mobile?: boolean }) {
  const rf = useReactFlow();
  const width = useRF((s) => s.width);
  const fitted = useRef<string>("");
  useEffect(() => {
    if (!placement || !width || fitted.current === layoutKey) return;
    const first = fitted.current === "";
    fitted.current = layoutKey;
    if (!first) return;                              // later layouts keep the camera (expanding moves cards, not the view)
    // wide enough to read titles and edge labels (>= 0.62); the rest of the flow is a pan to the right
    const zoom = mobile ? MOBILE_ZOOM : Math.max(0.62, Math.min(0.9, (width - 64) / Math.max(1, placement.width)));
    rf.setViewport({ x: mobile ? 8 : 16, y: 8, zoom }, { duration: 250 });
  }, [placement, layoutKey, rf, width, mobile]);
  useEffect(() => {
    if (!focusNode || !placement) return;
    const p = placement.positions[focusNode.id];
    if (!p) return;
    rf.setCenter(p.x + 140, p.y + 50, { zoom: Math.max(rf.getZoom(), 0.9), duration: 450 });
  }, [focusNode, placement, rf]);
  return null;
}

// far out (hundreds of cards on screen) the fade is instant: 474 opacity transitions cost ~70 ms per click (perf.spec)
export const FAR_ZOOM = 0.45;
function ZoomFlag({ onChange }: { onChange: (far: boolean) => void }) {
  const far = useRF((s) => s.transform[2] < FAR_ZOOM);
  useEffect(() => onChange(far), [far, onChange]);
  return null;
}

function StageHeaders({ placement }: { placement: Placement }) {
  const title = new Map(STAGE_TITLES);
  return (
    <ViewportPortal>
      {placement.columns.map(({ stage, x }) => (
        <div key={stage} className="absolute text-[13px] font-medium tracking-wide text-muted-foreground"
             style={{ transform: `translate(${x}px, 12px)`, width: 280 }}>
          {title.get(stage) ?? ""}
        </div>
      ))}
    </ViewportPortal>
  );
}

function CanvasInner(p: CanvasProps) {
  const [animated, setAnimated] = useState(false);
  // "something is selected / a cell is highlighted" goes onto the root element directly: the CSS fades every other
  // card and edge, and no card re-renders for it
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const apply = () => {
      const el = root.current;
      if (!el) return;
      const f = canvasFlags(flowStore.getState());
      el.dataset.sel = f.sel ? "1" : "0";
      el.dataset.hl = f.hl ? "1" : "0";
    };
    apply();
    return flowStore.subscribe(apply);
  }, []);
  const setFar = useCallback((far: boolean) => {
    const el = root.current;
    if (el) el.dataset.far = far ? "1" : "0";
  }, []);
  const layoutKey = useMemo(() => (p.placement ? String(Object.keys(p.placement.positions).length) : ""), [p.placement]);
  useEffect(() => {
    if (!p.placement) return;
    const t = setTimeout(() => setAnimated(true), 500);
    return () => clearTimeout(t);
  }, [p.placement]);

  // rebuilt only when the view, the layout or the theme change -- never on selection (that lives in the store)
  const nodes = useMemo<XNodeType[]>(() => {
    if (!p.placement) return [];
    const pl = p.placement;
    return p.view.nodes.filter((x) => pl.positions[x.id]).map((x) => {
      const s = sizeOf(x);
      return {
        id: x.id, type: x.type === "exp" || x.type === "step" ? "exp" : "member", position: pl.positions[x.id], width: s.w, height: s.h,
        draggable: false, selectable: false, data: { x, theme: p.theme, models: p.models, datasets: p.datasets },
      };
    });
  }, [p.placement, p.view, p.theme, p.models, p.datasets]);

  const edges = useMemo<FlowEdgeType[]>(() => {
    if (!p.placement) return [];
    const pl = p.placement;
    return p.view.edges.filter((e) => pl.positions[e.source] && pl.positions[e.target]).map((e) => ({
      id: e.id, source: e.source, target: e.target, type: "flow", selectable: false, focusable: false,
      data: { edgeSource: e.edgeSource, running: e.running, count: e.count, label: e.label },
    }));
  }, [p.placement, p.view]);

  return (
    <div ref={root} className={(animated ? "flow-animated relative h-full w-full" : "relative h-full w-full") + (p.mobile ? " flow-mobile" : "")}
         style={{ touchAction: "none" }}
         data-testid="canvas" data-ready={p.placement && !p.layingOut ? "1" : "0"} data-cards={nodes.length}>
      {(!p.placement || p.layingOut) && (
        <div className="pointer-events-none absolute left-1/2 top-3 z-10 flex -translate-x-1/2 items-center gap-2 rounded-md border bg-card px-2.5 py-1 text-[12px] text-muted-foreground shadow-sm">
          <LoaderCircle className="size-3.5 animate-spin" />排版 {p.view.nodes.length} 张卡片…
        </div>
      )}
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        minZoom={0.05}
        maxZoom={2}
        onlyRenderVisibleElements
        onNodeClick={(_, n: Node) => p.onSelect(n.id)}
        onNodeDoubleClick={(_, n: Node) => p.onToggle(n.id)}
        onEdgeClick={(_, e) => p.onSelectEdge(e.id)}
        onPaneClick={() => p.onSelect(null)}
        zoomOnDoubleClick={false}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} />
        <Controls showInteractive={false} position="bottom-right" />
        <MiniMap
          position="bottom-right"
          pannable
          zoomable
          className="hidden! lg:block!"
          nodeColor={(n) => kindColor((n.data as XNodeType["data"]).x.kind, p.theme)}
          maskColor="color-mix(in oklch, var(--canvas) 70%, transparent)"
          style={{ width: 150, height: 96, border: "1px solid var(--border)", borderRadius: 8, marginRight: 56 }}
        />
        <Camera placement={p.placement} focusNode={p.focusNode} layoutKey={layoutKey} mobile={p.mobile} />
        <ZoomFlag onChange={setFar} />
        {p.placement && <StageHeaders placement={p.placement} />}
      </ReactFlow>
    </div>
  );
}

export function Canvas(p: CanvasProps) {
  return (
    <ReactFlowProvider>
      <CanvasInner {...p} />
    </ReactFlowProvider>
  );
}
