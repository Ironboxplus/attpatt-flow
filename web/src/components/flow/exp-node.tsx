"use client";

import { memo } from "react";
import { Handle, Position, useViewportStore as useRF, type Node, type NodeProps } from "@xyflow/react";
import { MessageSquareText, TriangleAlert } from "lucide-react";
import type { XNode } from "@/lib/graph/xview";
import { gridOf } from "@/lib/graph/xview";
import { useNodeFlags } from "@/lib/graph/store";
import { divergingColor, kindColor, KIND_LABEL, STATUS_LABEL, type Theme } from "@/lib/graph/palette";
import { cellTone, datasetLabel, formatPp } from "@/lib/graph/cells";
import { cn } from "@/lib/utils";
import { KIND_ICON, STATUS_ICON, STATUS_VAR } from "./icons";

export interface XNodeData extends Record<string, unknown> {
  x: XNode;
  theme: Theme;
  models: string[];
  datasets: string[];
}
export type XNodeType = Node<XNodeData, "exp" | "member">;  // step cards use "exp" (one card component)

// semantic zoom: 0 = full card, 1 = title + grid blocks (< 0.45), 2 = colour block only (< 0.25)
export function zoomLevel(z: number): 0 | 1 | 2 {
  return z < 0.25 ? 2 : z < 0.45 ? 1 : 0;
}

const STATE_LABEL = { done: "跑完", partial: "部分", running: "在跑", failed: "失败", none: "未跑" } as const;
/** a card with no member in the picked models x datasets (plan 7.5) */
export const EMPTY_TEXT = "所选格子未跑";

/** a step card's numbers (plan 7.6): members, variants, strategies (answers), cells, seeds */
export function stepNumbers(x: XNode): string {
  const parts = [`成员 ${x.members.length}`, `变体 ${x.variants}`];
  if (x.strategies != null) parts.push(`插法 ${x.strategies}`);
  parts.push(`格子 ${x.cells}`, `种子 ${x.seeds.length}`);
  return parts.join(" · ");
}

/** a step card's status counts: what is not done, in words */
export function statusCounts(x: XNode): string {
  const c = x.counts;
  return [c.running && `在跑 ${c.running}`, c.failed && `失败 ${c.failed}`, c.partial && `部分 ${c.partial}`]
    .filter(Boolean).join(" · ");
}

function Grid({ x, theme, models, datasets, size }: { x: XNode; theme: Theme; models: string[]; datasets: string[]; size: number }) {
  const cov = x.type === "step" ? x.step : x.exp;
  if (!cov || !cov.coverage.per_cell || !models.length) return null;
  const cells = gridOf(cov, models, datasets);
  const color = kindColor(x.kind, theme);
  const read = x.kind === "read";
  return (
    <div className="grid shrink-0 gap-[2px]" style={{ gridTemplateColumns: `repeat(${datasets.length}, ${size}px)` }}
         aria-label="模型 × 数据集覆盖" data-testid="cov-grid">
      {cells.map((c) => {
        const tone = read ? cellTone(c.value) : "none";
        const fill = read && c.value != null ? divergingColor(c.value, theme) : c.state === "done" ? color : "transparent";
        return (
          <span key={`${c.model}|${c.dataset}`} className="gcell relative flex items-center justify-center"
                data-state={c.state}
                title={`${c.model} · ${datasetLabel(c.dataset)}：${STATE_LABEL[c.state]}${c.seeds ? ` · ${c.seeds} 个种子` : ""}${read && c.value != null ? ` · router − 不插入 ${formatPp(c.value)}` : ""}`}
                style={{ width: size, height: size, background: fill, ["--gc" as string]: color, opacity: c.state === "done" && !read ? 0.8 : 1 }}>
            {read && c.value != null && size >= 12 && (
              <span className="text-[8px] font-bold leading-none text-white">{tone === "up" ? "▲" : tone === "down" ? "▼" : "·"}</span>
            )}
          </span>
        );
      })}
    </div>
  );
}

function ExpNodeImpl({ id, data }: NodeProps<XNodeType>) {
  const { x, theme, models, datasets } = data;
  const f = useNodeFlags(id);
  const level = useRF((s) => zoomLevel(s.transform[2]));
  const Icon = KIND_ICON[x.kind];
  const SIcon = STATUS_ICON[x.status];
  const color = kindColor(x.kind, theme);
  const border = f.selected ? "var(--primary)" : f.hi ? "var(--edge-hi)" : x.status === "ok" ? "var(--border)" : STATUS_VAR[x.status];
  const shadow = f.selected ? "0 0 0 3px color-mix(in oklch, var(--primary) 20%, transparent)"
    : x.running ? "0 0 0 3px color-mix(in oklch, var(--st-running) 22%, transparent)" : undefined;
  const common = {
    "data-on": f.selected || f.hi ? "1" : "0", "data-lit": f.lit ? "1" : "0", "data-future": f.future ? "1" : "0",
    "data-kind": x.kind, "data-status": x.status, "data-empty": x.empty ? "1" : "0",
    "data-testid": "xcard", "data-type": x.type,
  };
  if (level === 2) {
    return (
      <div className="xcard h-full w-full rounded-md border" {...common}
           style={{ background: `color-mix(in oklch, ${color} 55%, var(--card))`, borderColor: border, boxShadow: shadow }}>
        <Handle type="target" position={Position.Left} isConnectable={false} />
        <Handle type="source" position={Position.Right} isConnectable={false} />
      </div>
    );
  }
  return (
    <div className={cn("xcard relative flex h-full w-full overflow-hidden rounded-md border bg-card text-card-foreground",
                       (x.status === "legacy" || x.status === "foreign") && "hatch")}
         {...common} title={`${x.title}\n${x.what}`}
         style={{ borderColor: border, borderWidth: f.selected || x.status === "failed" ? 1.5 : 1, boxShadow: shadow }}>
      <div className="w-[3px] shrink-0" style={{ background: color }} />
      <div className="flex min-w-0 flex-1 flex-col gap-1 py-1.5 pl-2 pr-1.5">
        <div className="flex min-w-0 items-start gap-1.5">
          <Icon className="mt-px size-3.5 shrink-0" style={{ color }} strokeWidth={2} />
          <span className={cn("min-w-0 font-medium leading-snug", level === 0 ? "line-clamp-2 text-[12px]" : "line-clamp-3 text-[15px]")}>
            {x.title}
          </span>
        </div>
        {level === 0 && <p className={cn(x.type === "step" ? "line-clamp-1" : "line-clamp-2", "text-[10.5px] leading-snug text-muted-foreground")}>{x.what}</p>}
        {level === 0 && x.type === "step" && !x.empty && (
          <p className="truncate font-mono text-[10.5px] leading-snug tabular-nums" data-testid="step-numbers">{stepNumbers(x)}</p>
        )}
        {level === 0 && (
          <div className="mt-auto flex items-center gap-2 text-[10.5px] leading-none text-muted-foreground">
            {x.empty ? (
              <span className="font-medium" data-testid="empty-cells">{EMPTY_TEXT}</span>
            ) : (
              <span className="flex items-center gap-1 font-mono tabular-nums" title={`完成 ${x.done} / ${x.total}（${STATUS_LABEL[x.status]}）`}
                    style={{ color: x.status === "ok" ? undefined : STATUS_VAR[x.status] }}>
                <SIcon className={cn("size-3", x.status === "running" && "animate-spin")} />{x.done}/{x.total}
              </span>
            )}
            {x.type === "step" && !x.empty && statusCounts(x) && <span className="truncate" data-testid="step-counts">{statusCounts(x)}</span>}
            {x.issueCount > 0 && (
              <span className="flex items-center gap-0.5" style={{ color: "var(--st-partial)" }} aria-label={`${x.issueCount} 个问题`}>
                <TriangleAlert className="size-3" />{x.issueCount}
              </span>
            )}
            {x.noteCount > 0 && (
              <span className="flex items-center gap-0.5" aria-label={`${x.noteCount} 条日志`}>
                <MessageSquareText className="size-3" />{x.noteCount}
              </span>
            )}
            <span className="ml-auto truncate">{KIND_LABEL[x.kind]}</span>
          </div>
        )}
      </div>
      <div className="flex shrink-0 items-center pr-2">
        <Grid x={x} theme={theme} models={models} datasets={datasets} size={level === 0 ? 13 : 16} />
      </div>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}

function MemberNodeImpl({ id, data }: NodeProps<XNodeType>) {
  const { x, theme } = data;
  const f = useNodeFlags(id);
  const level = useRF((s) => zoomLevel(s.transform[2]));
  const Icon = KIND_ICON[x.kind];
  const SIcon = STATUS_ICON[x.status];
  const color = kindColor(x.kind, theme);
  const v = x.kind === "read" && !x.empty ? (x.members[0]?.metrics.router_value as number | undefined) ?? null : null;
  const tone = cellTone(v);
  const border = f.selected ? "var(--primary)" : f.hi ? "var(--edge-hi)" : x.status === "ok" ? "var(--border)" : STATUS_VAR[x.status];
  return (
    <div className="xcard relative flex h-full w-full overflow-hidden rounded-md border bg-card text-card-foreground"
         data-on={f.selected || f.hi ? "1" : "0"} data-lit={f.lit ? "1" : "0"} data-future={f.future ? "1" : "0"} data-kind={x.kind} data-status={x.status} data-testid="xmember"
         data-empty={x.empty ? "1" : "0"} title={`${x.title}\n${x.what}${x.empty ? "\n不在所选格子" : ""}`}
         style={{ borderColor: border, borderStyle: x.type === "member" ? "dashed" : "solid", borderWidth: f.selected ? 1.5 : 1 }}>
      <div className="w-[3px] shrink-0" style={{ background: color }} />
      <div className="flex min-w-0 flex-1 flex-col justify-center gap-0.5 py-1 pl-2 pr-1.5">
        <div className="flex min-w-0 items-center gap-1.5">
          <Icon className="size-3.5 shrink-0" style={{ color }} />
          <span className="truncate font-mono text-[11.5px] font-medium">{x.title}</span>
        </div>
        {level < 2 && <span className="truncate text-[10.5px] text-muted-foreground">{x.what}</span>}
      </div>
      <div className="flex shrink-0 items-center pr-2">
        {v != null ? (
          <span className="font-mono text-[12px] font-semibold tabular-nums" style={{ color: divergingColor(v, theme) }}>
            {tone === "up" ? "▲" : tone === "down" ? "▼" : ""}{formatPp(v)}
          </span>
        ) : (
          <SIcon className={cn("size-3.5", x.status === "running" && "animate-spin")} aria-label={STATUS_LABEL[x.status]}
                 style={{ color: x.status === "ok" ? "var(--muted-foreground)" : STATUS_VAR[x.status] }} />
        )}
      </div>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}

export const ExpNode = memo(ExpNodeImpl);
export const MemberNode = memo(MemberNodeImpl);
