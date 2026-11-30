"use client";

import { memo } from "react";
import { BaseEdge, EdgeLabelRenderer, getBezierPath, useViewportStore as useRF, type Edge, type EdgeProps } from "@xyflow/react";
import type { EdgeSource } from "@/lib/types";
import { EDGE_DASH } from "@/lib/graph/palette";
import { flowStore, useEdgeFlags } from "@/lib/graph/store";
import { cn } from "@/lib/utils";

export interface FlowEdgeData extends Record<string, unknown> {
  edgeSource: EdgeSource;
  running: boolean;
  count: number;
  label: string;
}
export type FlowEdgeType = Edge<FlowEdgeData, "flow">;

export const LABEL_ZOOM = 0.6;

function FlowEdgeImpl({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data }: EdgeProps<FlowEdgeType>) {
  const [path, lx, ly] = getBezierPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, curvature: 0.3 });
  const d = data!;
  const f = useEdgeFlags(id);
  const near = useRF((s) => s.transform[2] >= LABEL_ZOOM);
  const on = f.hi || f.selected;
  const stroke = on ? "var(--edge-hi)" : d.running ? "var(--st-running)" : "var(--edge)";
  const width = on ? 2 : Math.min(2.4, 1 + Math.log2(Math.max(1, d.count)) * 0.25);
  // off-chain edges fade through the canvas attribute (globals.css), not through their own props
  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        className={cn("xedge", on && "xedge-on", d.running && "edge-running", d.count === 0 && "xedge-zero")}
        style={{ stroke, strokeWidth: width, strokeDasharray: d.running ? undefined : EDGE_DASH[d.edgeSource] }}
        interactionWidth={14}
      />
      {near && (
        <EdgeLabelRenderer>
          <div className="xedge-label nodrag nopan absolute" data-hi={on ? "1" : "0"} data-zero={d.count === 0 ? "1" : "0"} data-testid="edge-label"
               data-edge={id} onClick={() => flowStore.getState().selectEdge(id)} style={{ transform: `translate(-50%, -50%) translate(${lx}px, ${ly}px)` }}>
            {d.label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

export const FlowEdge = memo(FlowEdgeImpl);
