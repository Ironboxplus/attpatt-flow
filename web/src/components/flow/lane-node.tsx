"use client";

import { memo } from "react";
import type { Node, NodeProps } from "@xyflow/react";
import { motion } from "motion/react";
import { LoaderCircle } from "lucide-react";
import type { Cell } from "@/lib/types";
import { cellTone, datasetLabel, formatPp } from "@/lib/graph/cells";
import { cn } from "@/lib/utils";

export interface LaneData extends Record<string, unknown> {
  lane: string;
  cell: Cell | null;
  focused: boolean;
  dim: boolean;
  nodes: number;
}
export type LaneNodeType = Node<LaneData, "lane">;

export function laneTitle(lane: string): { model: string; dataset: string } {
  if (lane === "*") return { model: "单元之外", dataset: "报告 · 日志 · 探针" };
  const [m, d] = lane.split("|");
  return { model: m, dataset: d === "*" ? "其他数据集" : datasetLabel(d) };
}

function LaneNodeImpl({ data }: NodeProps<LaneNodeType>) {
  const { lane, cell, focused, dim, nodes } = data;
  const t = laneTitle(lane);
  const latest = cell?.latest ?? null;
  const tone = cellTone(latest?.router_minus_fixed);
  return (
    <motion.div
      initial={false}
      animate={{ opacity: dim ? 0.35 : 1 }}
      className={cn("h-full w-full rounded-xl border", focused && "ring-2 ring-primary/40")}
      style={{ background: "var(--lane)", borderColor: focused ? "var(--primary)" : "var(--lane-border)" }}
    >
      <div className="flex h-11 items-center gap-3 overflow-hidden whitespace-nowrap px-4">
        <span className="font-mono text-[13px] font-semibold">{t.model}</span>
        <span className="text-[13px] text-muted-foreground">{t.dataset}</span>
        <span className="text-[11px] text-muted-foreground/80">{nodes} 个节点</span>
        {latest && (
          <span className="ml-2 flex items-center gap-2 text-[11px] text-muted-foreground">
            最新读数
            <span className="font-mono font-semibold" style={{ color: tone === "up" ? "var(--up)" : tone === "down" ? "var(--down)" : undefined }}>
              router − 固定 {formatPp(latest.router_minus_fixed)}
            </span>
            <span className="font-mono">router − 不插入 {formatPp(latest.router_value)}</span>
            <span>{latest.seeds.length} 个种子</span>
          </span>
        )}
        {cell && cell.running > 0 && (
          <span className="flex items-center gap-1 text-[11px]" style={{ color: "var(--st-running)" }}>
            <LoaderCircle className="size-3 animate-spin" />{cell.running} 在跑
          </span>
        )}
      </div>
    </motion.div>
  );
}

export const LaneNode = memo(LaneNodeImpl);
