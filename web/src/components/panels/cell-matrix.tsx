"use client";

import { ArrowDown, ArrowUp, LoaderCircle, Minus, TriangleAlert } from "lucide-react";
import type { Cell } from "@/lib/types";
import { cellTone, datasetLabel, formatPp } from "@/lib/graph/cells";
import { cn } from "@/lib/utils";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

// One cell = one model x one dataset; values are per cell, never averaged over datasets.
export function CellMatrix({ cells, models, datasets, focus, onFocus, onLocate }: {
  cells: Cell[]; models: string[]; datasets: string[]; focus: string | null; onFocus: (lane: string | null) => void;
  /** phone: the tooltip's numbers are shown under the matrix for the tapped cell, with a button to go to the graph */
  onLocate?: () => void;
}) {
  const at = new Map(cells.map((c) => [`${c.model}|${c.dataset}`, c]));
  const [fm, fd] = focus ? focus.split("|") : [null, null];
  return (
    <section aria-label="单元总览" className="flex flex-col gap-2">
      <header className="flex items-baseline justify-between">
        <h2 className="text-[12px] font-semibold">单元总览</h2>
        <span className="text-[10.5px] text-muted-foreground">最新读数 · router − 固定插法（pp）</span>
      </header>
      <div className="grid gap-1" style={{ gridTemplateColumns: `minmax(64px, auto) repeat(${datasets.length}, minmax(0, 1fr))` }}>
        <span />
        {datasets.map((d) => (
          <span key={d} className="pb-0.5 text-center text-[10.5px] font-medium text-muted-foreground">{datasetLabel(d)}</span>
        ))}
        {models.map((m) => (
          <Row key={m} m={m} datasets={datasets} at={at} focus={focus} onFocus={onFocus} />
        ))}
      </div>
      {onLocate && focus && fm && fd && (
        <div className="rounded-md border bg-card p-2.5" data-testid="cell-detail">
          <CellInfo m={fm} d={fd} c={at.get(focus)} hint={false} />
          <button type="button" className="mt-2 h-11 w-full rounded-md border text-[13px]" onClick={onLocate} data-testid="cell-locate">
            在图上看这个单元的实验
          </button>
        </div>
      )}
    </section>
  );
}

function Row({ m, datasets, at, focus, onFocus }: {
  m: string; datasets: string[]; at: Map<string, Cell>; focus: string | null; onFocus: (lane: string | null) => void;
}) {
  return (
    <>
      <span className="flex items-center truncate pr-1 font-mono text-[10.5px] text-muted-foreground" title={m}>{m}</span>
      {datasets.map((d) => {
        const key = `${m}|${d}`;
        const c = at.get(key);
        const l = c?.latest ?? null;
        const v = l?.router_minus_fixed ?? null;
        const tone = cellTone(v);
        const Icon = tone === "up" ? ArrowUp : tone === "down" ? ArrowDown : Minus;
        const active = focus === key;
        return (
          <Tooltip key={key}>
            <TooltipTrigger asChild>
              <button
                type="button"
                data-testid={`cell-${key}`}
                onClick={() => onFocus(active ? null : key)}
                aria-pressed={active}
                className={cn(
                  "group relative flex h-[58px] flex-col justify-between rounded-md border px-1.5 py-1 text-left transition-colors",
                  "hover:border-ring/60 focus-visible:outline-2",
                  active ? "border-primary ring-2 ring-primary/25" : "border-border",
                )}
                style={{ background: tone === "up" ? "var(--up-soft)" : tone === "down" ? "var(--down-soft)" : "var(--card)" }}
              >
                <span className="flex items-center gap-0.5 font-mono text-[13px] font-semibold tabular-nums"
                      style={{ color: tone === "up" ? "var(--up)" : tone === "down" ? "var(--down)" : "var(--muted-foreground)" }}>
                  {v != null && <Icon className="size-3" strokeWidth={2.6} />}
                  {formatPp(v)}
                </span>
                <span className="flex items-center gap-1 whitespace-nowrap text-[10px] leading-none text-muted-foreground">
                  {l ? <span className="font-mono">{l.seeds.length}种子</span> : <span>无读数</span>}
                  {c && c.running > 0 && <LoaderCircle className="size-3 animate-spin" style={{ color: "var(--st-running)" }} aria-label="在跑" />}
                  {c && c.failed > 0 && <TriangleAlert className="size-3" style={{ color: "var(--st-failed)" }} aria-label="失败" />}
                </span>
              </button>
            </TooltipTrigger>
            <TooltipContent side="right" className="max-w-[260px]">
              <CellInfo m={m} d={d} c={c} hint />
            </TooltipContent>
          </Tooltip>
        );
      })}
    </>
  );
}

/** a cell's latest read (the desktop tooltip; on a phone shown under the matrix) */
function CellInfo({ m, d, c, hint }: { m: string; d: string; c: Cell | undefined; hint: boolean }) {
  const l = c?.latest ?? null;
  return (
    <div className="space-y-0.5 text-[11px]">
      <div className="font-mono font-semibold">{m} · {datasetLabel(d)}</div>
      {l ? (
        <>
          <div>router − 固定插法：{formatPp(l.router_minus_fixed)} pp</div>
          <div>router − 不插入：{formatPp(l.router_value)} pp</div>
          <div>插入比例：{l.insert_share != null ? `${Math.round(l.insert_share * 100)}%` : "–"}</div>
          <div>种子：{l.per_seed.map((s) => `${s.seed ?? "?"}:${formatPp(s.router_minus_fixed)}`).join("  ")}</div>
          <div className="text-muted-foreground">读数组 {c?.read_groups ?? 0} 个；显示最新一组（{l.updated.slice(0, 10)}）</div>
        </>
      ) : <div>这个单元还没有读数</div>}
      {c && <div className="text-muted-foreground">在跑 {c.running} · 失败 {c.failed}</div>}
      {hint && <div className="text-muted-foreground">点击定位到这一行</div>}
    </div>
  );
}
