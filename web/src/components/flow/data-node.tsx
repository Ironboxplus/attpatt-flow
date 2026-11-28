"use client";

import { memo } from "react";
import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { motion } from "motion/react";
import { ArrowDown, ArrowUp, MessageSquareText, TriangleAlert } from "lucide-react";
import type { VNode } from "@/lib/graph/view";
import { divergingColor, kindColor, KIND_LABEL, STATUS_LABEL, type Theme } from "@/lib/graph/palette";
import { cellTone, formatPp } from "@/lib/graph/cells";
import { cn } from "@/lib/utils";
import { KIND_ICON, STATUS_ICON, STATUS_VAR } from "./icons";

export interface DataNodeData extends Record<string, unknown> {
  v: VNode;
  theme: Theme;
  selected: boolean;
  dim: boolean;
  hi: boolean;
  future: boolean;
}
export type DataNodeType = Node<DataNodeData, "data">;

function seedText(seeds: number[]): string {
  if (!seeds.length) return "";
  if (seeds.length === 1) return `s${seeds[0]}`;
  const run = seeds.every((s, i) => i === 0 || s === seeds[i - 1] + 1);
  return run ? `s${seeds[0]}–${seeds[seeds.length - 1]}` : `s${seeds.slice(0, 3).join(",")}${seeds.length > 3 ? "…" : ""}`;
}

function DataNodeImpl({ data }: NodeProps<DataNodeType>) {
  const { v, theme, selected, dim, hi, future } = data;
  const Icon = KIND_ICON[v.kind];
  const SIcon = STATUS_ICON[v.status];
  const color = kindColor(v.kind, theme);
  const stack = v.members.length > 1;
  const isRead = v.kind === "read" && v.value != null;
  const tone = cellTone(v.value);
  const valueColor = divergingColor(v.value, theme);
  const dashed = v.status === "partial" || v.status === "foreign";
  const borderColor = selected ? "var(--primary)" : hi ? "var(--edge-hi)"
    : v.status === "ok" ? "var(--border)" : STATUS_VAR[v.status];
  const where = [KIND_LABEL[v.kind], seedText(v.seeds), v.machines.filter((m) => m !== "?").join(",")].filter(Boolean).join(" · ");

  return (
    <motion.div
      initial={false}
      animate={{ opacity: future ? 0 : dim ? 0.3 : 1, scale: future ? 0.9 : 1 }}
      transition={{ duration: 0.35, ease: [0.2, 0.7, 0.2, 1] }}
      className="relative h-full w-full"
      data-kind={v.kind}
      data-status={v.status}
      title={`${v.label}\n${KIND_LABEL[v.kind]} · ${STATUS_LABEL[v.status]}${stack ? ` · ${v.members.length} 个` : ""}`}
    >
      {stack && (
        <>
          <div className="absolute inset-0 translate-x-[6px] translate-y-[6px] rounded-md border bg-card/80" style={{ borderColor: "var(--border)" }} />
          <div className="absolute inset-0 translate-x-[3px] translate-y-[3px] rounded-md border bg-card" style={{ borderColor: "var(--border)" }} />
        </>
      )}
      <div
        className={cn(
          "relative flex h-full w-full overflow-hidden rounded-md border bg-card text-card-foreground",
          (v.status === "legacy" || v.status === "foreign") && "hatch",
          v.status === "legacy" && "opacity-75",
        )}
        style={{
          borderColor, borderStyle: dashed && !selected ? "dashed" : "solid", borderWidth: selected || v.status === "failed" ? 1.5 : 1,
          boxShadow: v.running ? "0 0 0 3px color-mix(in oklch, var(--st-running) 22%, transparent)" : selected ? "0 0 0 3px color-mix(in oklch, var(--primary) 18%, transparent)" : undefined,
        }}
      >
        <div className="w-[3px] shrink-0" style={{ background: color }} />
        <div className="flex min-w-0 flex-1 flex-col justify-center gap-0.5 py-1.5 pl-2 pr-1.5">
          <div className="flex min-w-0 items-center gap-1.5">
            <Icon className="size-3.5 shrink-0" style={{ color }} strokeWidth={2} />
            <span className="zoom-big truncate font-mono text-[11.5px] font-medium leading-tight">{v.label}</span>
          </div>
          <div className="zoom-detail flex min-w-0 items-center gap-1.5 text-[10.5px] leading-tight text-muted-foreground">
            <span className="truncate">{where}</span>
            {v.noteCount > 0 && (
              <span className="flex shrink-0 items-center gap-0.5" aria-label={`${v.noteCount} 条日志`}>
                <MessageSquareText className="size-3" />{v.noteCount}
              </span>
            )}
            {v.issueCount > 0 && (
              <span className="flex shrink-0 items-center gap-0.5" style={{ color: "var(--st-partial)" }} aria-label={`${v.issueCount} 个问题`}>
                <TriangleAlert className="size-3" />{v.issueCount}
              </span>
            )}
          </div>
          {stack && (
            <div className="zoom-detail mt-0.5 flex h-[3px] gap-px" aria-hidden>
              {v.members.slice(0, 24).map((m) => (
                <span key={m.id} className="h-full flex-1 rounded-[1px]" style={{ background: m.status === "ok" ? color : STATUS_VAR[m.status], opacity: m.status === "ok" ? 0.55 : 1 }} />
              ))}
            </div>
          )}
        </div>
        {isRead ? (
          <div className="flex shrink-0 flex-col items-end justify-center pr-2 tabular-nums">
            <span className="zoom-big flex items-center gap-0.5 font-mono text-[15px] font-semibold leading-none" style={{ color: valueColor }}>
              {tone === "up" && <ArrowUp className="size-3" strokeWidth={2.6} />}
              {tone === "down" && <ArrowDown className="size-3" strokeWidth={2.6} />}
              {formatPp(v.value)}
            </span>
            {v.minusFixed != null && (
              <span className="zoom-detail mt-1 font-mono text-[10px] leading-none text-muted-foreground">−固定 {formatPp(v.minusFixed)}</span>
            )}
          </div>
        ) : (
          <div className="flex shrink-0 flex-col items-end justify-between py-1.5 pr-1.5">
            <SIcon
              className={cn("size-3.5", v.status === "running" && "animate-spin")}
              style={{ color: v.status === "ok" ? "var(--muted-foreground)" : STATUS_VAR[v.status], opacity: v.status === "ok" ? 0.55 : 1 }}
              aria-label={STATUS_LABEL[v.status]}
            />
            {stack && <span className="zoom-detail font-mono text-[10px] leading-none text-muted-foreground">×{v.members.length}</span>}
          </div>
        )}
      </div>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </motion.div>
  );
}

export const DataNode = memo(DataNodeImpl);
