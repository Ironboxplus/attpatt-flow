"use client";

import { memo } from "react";
import { BaseEdge, getBezierPath, type Edge, type EdgeProps } from "@xyflow/react";
import type { EdgeSource } from "@/lib/types";
import { EDGE_DASH } from "@/lib/graph/palette";

export interface FlowEdgeData extends Record<string, unknown> {
  edgeSource: EdgeSource;
  running: boolean;
  hi: boolean;
  dim: boolean;
  future: boolean;
  count: number;
}
export type FlowEdgeType = Edge<FlowEdgeData, "flow">;

function FlowEdgeImpl({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data }: EdgeProps<FlowEdgeType>) {
  const [path] = getBezierPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, curvature: 0.35 });
  const d = data!;
  const stroke = d.hi ? "var(--edge-hi)" : d.running ? "var(--st-running)" : "var(--edge)";
  const opacity = d.future ? 0 : d.dim ? 0.12 : d.hi ? 1 : 0.7;
  const width = d.hi ? 1.9 : Math.min(2.2, 1 + Math.log2(Math.max(1, d.count)) * 0.25);
  return (
    <BaseEdge
      id={id}
      path={path}
      className={d.running ? "edge-running" : undefined}
      style={{
        stroke, strokeWidth: width, opacity, strokeDasharray: d.running ? undefined : EDGE_DASH[d.edgeSource],
        transition: "opacity 300ms, stroke 200ms",
      }}
      interactionWidth={0}
    />
  );
}

export const FlowEdge = memo(FlowEdgeImpl);
