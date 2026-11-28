"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  Background, BackgroundVariant, Controls, MiniMap, ReactFlow, ReactFlowProvider, useReactFlow, useViewportStore,
  ViewportPortal, type Node,
} from "@xyflow/react";
import { LoaderCircle } from "lucide-react";
import type { Cell } from "@/lib/types";
import type { View } from "@/lib/graph/view";
import type { Placement } from "@/lib/graph/layout";
import { NODE_W, nodeHeight } from "@/lib/graph/layout";
import { visibleEdges } from "@/lib/graph/edges";
import { kindColor, type Theme } from "@/lib/graph/palette";
import { DataNode, type DataNodeType } from "./data-node";
import { LaneNode, type LaneNodeType } from "./lane-node";
import { FlowEdge, type FlowEdgeType } from "./flow-edge";

const nodeTypes = { data: DataNode, lane: LaneNode };
const edgeTypes = { flow: FlowEdge };

const STAGE_TITLES: [number, string][] = [
  [0, "题集"], [1, "回答"], [2, "预填充 · 特征"], [3, "筛选 · router · 探针"], [4, "路由决定"], [4.5, "按路由生成的回答"],
  [5, "读数"], [6, "报告 · 日志"],
];

export interface CanvasProps {
  view: View;
  placement: Placement | null;
  cells: Cell[];
  theme: Theme;
  selected: string | null;
  chain: { up: Set<string>; down: Set<string>; edges: Set<string> } | null;
  future: Set<string> | null;
  focusLane: string | null;
  focusNode: { id: string; nonce: number } | null;
  onSelect: (id: string | null) => void;
  onToggleStack: (id: string) => void;
}

function ZoomWatcher({ onFar }: { onFar: (far: boolean) => void }) {
  const far = useViewportStore((s) => s.transform[2] < 0.5);
  useEffect(() => onFar(far), [far, onFar]);
  return null;
}

function Camera({ placement, focusLane, focusNode, layoutKey }: {
  placement: Placement | null; focusLane: string | null; focusNode: { id: string; nonce: number } | null; layoutKey: string;
}) {
  const rf = useReactFlow();
  const width = useViewportStore((s) => s.width);
  const height = useViewportStore((s) => s.height);
  const fitted = useRef<string>("");
  useEffect(() => {
    if (!placement || !width) return;
    if (focusLane) {
      const l = placement.lanes.find((x) => x.id === focusLane);
      if (l) {
        // whole lane when it fits at a readable zoom, else its top-left part at zoom 0.7
        const zoom = Math.max(0.7, Math.min(1, (width - 48) / (l.width + 24), (height - 48) / (l.height + 24)));
        rf.setViewport({ x: 24, y: 24 - l.y * zoom, zoom }, { duration: 500 });
        fitted.current = layoutKey;
        return;
      }
    }
    if (fitted.current === layoutKey) return;
    fitted.current = layoutKey;
    // fit to width and start at the top: the first lanes are readable, the rest is a scroll away
    const total = placement.lanes[0]?.width ?? 1000;
    const zoom = Math.max(0.72, Math.min(1, (width - 48) / (total + 24)));
    rf.setViewport({ x: 24, y: 56, zoom }, { duration: 300 });
  }, [placement, focusLane, layoutKey, rf, width, height]);
  useEffect(() => {
    if (!focusNode || !placement) return;
    const p = placement.positions[focusNode.id];
    if (!p) return;
    rf.setCenter(p.x + NODE_W / 2, p.y + 30, { zoom: Math.max(rf.getZoom(), 0.95), duration: 500 });
  }, [focusNode, placement, rf]);
  return null;
}

function StageHeaders({ placement }: { placement: Placement }) {
  const top = (placement.lanes[0]?.y ?? 0) - 30;
  const title = new Map(STAGE_TITLES);
  return (
    <ViewportPortal>
      {placement.columns.map(({ stage, x }) => (
        <div key={stage} className="absolute text-[12px] font-medium tracking-wide text-muted-foreground"
             style={{ transform: `translate(${x}px, ${top}px)`, width: NODE_W }}>
          {title.get(stage) ?? ""}
        </div>
      ))}
    </ViewportPortal>
  );
}

function CanvasInner(p: CanvasProps) {
  const [far, setFar] = useState(false);
  const [animated, setAnimated] = useState(false);
  const layoutKey = useMemo(() => p.view.lanes.join(",") + ":" + p.view.nodes.length, [p.view]);
  useEffect(() => {
    if (!p.placement) return;
    const t = setTimeout(() => setAnimated(true), 600);
    return () => clearTimeout(t);
  }, [p.placement]);

  const cellOf = useMemo(() => new Map(p.cells.map((c) => [`${c.model}|${c.dataset}`, c])), [p.cells]);
  const nodes = useMemo<Node[]>(() => {
    if (!p.placement) return [];
    const pl = p.placement;
    const counts = new Map<string, number>();
    for (const v of p.view.nodes) counts.set(v.lane, (counts.get(v.lane) ?? 0) + 1);
    const lanes: LaneNodeType[] = pl.lanes.map((l) => ({
      id: `lane:${l.id}`, type: "lane", position: { x: 0, y: l.y }, width: l.width, height: l.height,
      selectable: false, draggable: false, focusable: false, zIndex: -1, className: "no-pointer",
      data: { lane: l.id, cell: cellOf.get(l.id) ?? null, focused: p.focusLane === l.id, dim: !!p.focusLane && p.focusLane !== l.id,
              nodes: counts.get(l.id) ?? 0 },
    }));
    const data: DataNodeType[] = p.view.nodes.filter((v) => pl.positions[v.id]).map((v) => ({
      id: v.id, type: "data", position: pl.positions[v.id], width: NODE_W, height: nodeHeight(v), draggable: false,
      data: {
        v, theme: p.theme, selected: p.selected === v.id,
        hi: !!p.chain && (p.chain.up.has(v.id) || p.chain.down.has(v.id)),
        dim: !!p.chain && p.selected !== v.id && !p.chain.up.has(v.id) && !p.chain.down.has(v.id),
        future: !!p.future && !p.future.has(v.id),
      },
    }));
    return [...lanes, ...data];
  }, [p.placement, p.view, p.theme, p.selected, p.chain, p.future, p.focusLane, cellOf]);

  const edges = useMemo<FlowEdgeType[]>(() => {
    if (!p.placement) return [];
    return visibleEdges(p.view.edges, p.chain).map((e) => ({
      id: e.id, source: e.source, target: e.target, type: "flow", selectable: false, focusable: false,
      zIndex: p.chain?.edges.has(e.id) ? 2 : 0,
      data: {
        edgeSource: e.edgeSource, running: e.running, count: e.count,
        hi: !!p.chain && p.chain.edges.has(e.id), dim: !!p.chain && !p.chain.edges.has(e.id),
        future: !!p.future && (!p.future.has(e.source) || !p.future.has(e.target)),
      },
    }));
  }, [p.placement, p.view, p.chain, p.future]);


  return (
    <div className={animated ? "flow-animated relative h-full w-full" : "relative h-full w-full"} data-zoom={far ? "far" : "near"}
         data-testid="canvas" data-ready={p.placement ? "1" : "0"}>
      {!p.placement && (
        <div className="absolute inset-0 z-10 flex items-center justify-center gap-2 text-[12px] text-muted-foreground">
          <LoaderCircle className="size-4 animate-spin" />排版 {p.view.nodes.length} 个卡片…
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
        onlyRenderVisibleElements={nodes.length > 400}
        onNodeClick={(_, n) => n.type === "data" && p.onSelect(n.id)}
        onNodeDoubleClick={(_, n) => n.type === "data" && n.id.startsWith("stack:") && p.onToggleStack(n.id)}
        onPaneClick={() => p.onSelect(null)}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} />
        <Controls showInteractive={false} position="bottom-right" />
        <MiniMap
          position="bottom-right"
          pannable
          zoomable
          className="hidden! lg:block!"
          nodeColor={(n) => n.type === "lane" ? "transparent" : kindColor((n.data as DataNodeType["data"]).v.kind, p.theme)}
          nodeStrokeColor={(n) => n.type === "lane" ? "var(--lane-border)" : "transparent"}
          maskColor="color-mix(in oklch, var(--canvas) 70%, transparent)"
          style={{ width: 150, height: 96, border: "1px solid var(--border)", borderRadius: 8, marginRight: 56 }}
        />
        <ZoomWatcher onFar={setFar} />
        <Camera placement={p.placement} focusLane={p.focusLane} focusNode={p.focusNode} layoutKey={layoutKey} />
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
