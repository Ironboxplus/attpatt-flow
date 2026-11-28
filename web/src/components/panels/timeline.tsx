"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Pause, Play, RotateCcw, X } from "lucide-react";
import type { GEvent } from "@/lib/types";
import { bins, iso, ms } from "@/lib/graph/timeline";
import { kindColor, type Theme } from "@/lib/graph/palette";
import { Button } from "@/components/ui/button";

const H = 52;

export function Timeline({ events, range, before, theme, brush, cursor, playing, onBrush, onCursor, onPlay, onStop }: {
  events: GEvent[]; range: [string, string] | null; before: number; theme: Theme;
  brush: [string, string] | null; cursor: string | null; playing: boolean;
  onBrush: (b: [string, string] | null) => void; onCursor: (t: string) => void; onPlay: () => void; onStop: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(800);
  const [drag, setDrag] = useState<[number, number] | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el);
    setW(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  const n = Math.max(20, Math.floor(w / 5));
  const inRange = useMemo(() => (range ? events.filter((e) => e.time >= range[0]) : events), [events, range]);
  const b = useMemo(() => bins(inRange, range, n), [inRange, range, n]);
  const max = Math.max(1, ...b.map((x) => x.total));
  const a = range ? ms(range[0]) : 0;
  const z = range ? ms(range[1]) + 1 : 1;
  const xOf = (t: string) => ((ms(t) - a) / (z - a)) * w;
  const tOf = (x: number) => iso(a + (Math.max(0, Math.min(w, x)) / w) * (z - a));
  const colors = {
    node: kindColor("answers", theme), read: kindColor("router", theme), arrow: "var(--edge)", journal: kindColor("routing", theme),
  };
  const ticks = useMemo(() => {
    if (!range) return [];
    const k = Math.max(2, Math.min(8, Math.floor(w / 120)));
    return Array.from({ length: k + 1 }, (_, i) => a + ((z - a) * i) / k);
  }, [range, w, a, z]);
  const bw = w / n;

  const local = (e: React.PointerEvent) => e.clientX - (ref.current?.getBoundingClientRect().left ?? 0);

  return (
    <div className="flex h-full items-stretch gap-3 px-4 py-2">
      <div className="flex w-[118px] shrink-0 flex-col justify-between">
        <div className="text-[12px] font-semibold">时间线</div>
        <div className="flex gap-1">
          <Button size="icon-sm" variant={playing ? "default" : "outline"} onClick={playing ? onStop : onPlay}
                  aria-label={playing ? "暂停回放" : "回放"} data-testid="replay">
            {playing ? <Pause /> : <Play />}
          </Button>
          {(cursor || brush) && (
            <Button size="icon-sm" variant="ghost" aria-label="清除时间范围" onClick={() => { onStop(); onBrush(null); }}>
              {brush ? <X /> : <RotateCcw />}
            </Button>
          )}
        </div>
        <div className="font-mono text-[10px] leading-tight text-muted-foreground" data-testid="timeline-label">
          {cursor ? `回放到 ${cursor.slice(0, 16).replace("T", " ")}` : brush ? `${brush[0].slice(5, 10)} → ${brush[1].slice(5, 10)}` : `${inRange.length} 个事件${before ? `（更早 ${before} 个未画）` : ""}`}
        </div>
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="mb-1 flex gap-3 text-[10px] text-muted-foreground">
          {(["node", "read", "arrow", "journal"] as const).map((k) => (
            <span key={k} className="flex items-center gap-1">
              <span className="inline-block size-2 rounded-[2px]" style={{ background: colors[k] }} />
              {{ node: "产出", read: "读数", arrow: "步骤开始", journal: "实验记录" }[k]}
            </span>
          ))}
          <span className="ml-auto">拖动选时间段 · 点刻度行定位回放</span>
        </div>
        <div ref={ref} className="relative min-w-0 flex-1 select-none" data-testid="timeline">
          <svg width={w} height={H} className="block cursor-crosshair touch-none"
               onPointerDown={(e) => { (e.target as Element).setPointerCapture?.(e.pointerId); const x = local(e); setDrag([x, x]); }}
               onPointerMove={(e) => drag && setDrag([drag[0], local(e)])}
               onPointerUp={() => {
                 if (drag) {
                   const [x0, x1] = [Math.min(...drag), Math.max(...drag)];
                   if (x1 - x0 > 4) onBrush([tOf(x0), tOf(x1)]);
                   else onCursor(tOf(x0));
                 }
                 setDrag(null);
               }}>
            {b.map((x, i) => {
              let y = H;
              return (["arrow", "node", "read", "journal"] as const).map((k) => {
                const h = (x[k] / max) * (H - 4);
                if (!h) return null;
                y -= h;
                const op = brush && (x.end < brush[0] || x.start > brush[1]) ? 0.25 : cursor && x.start > cursor ? 0.25 : 0.9;
                return <rect key={`${i}${k}`} x={i * bw + 0.5} y={y} width={Math.max(1, bw - 1)} height={h} fill={colors[k]} opacity={op} />;
              });
            })}
            {brush && range && (
              <rect x={xOf(brush[0])} y={0} width={Math.max(2, xOf(brush[1]) - xOf(brush[0]))} height={H}
                    fill="var(--primary)" opacity={0.1} stroke="var(--primary)" strokeOpacity={0.5} />
            )}
            {drag && <rect x={Math.min(...drag)} y={0} width={Math.abs(drag[1] - drag[0])} height={H} fill="var(--primary)" opacity={0.15} />}
            {cursor && range && <line x1={xOf(cursor)} x2={xOf(cursor)} y1={0} y2={H} stroke="var(--primary)" strokeWidth={1.5} />}
          </svg>
          <div className="relative h-4 cursor-pointer" onClick={(e) => onCursor(tOf(e.clientX - e.currentTarget.getBoundingClientRect().left))}>
            {ticks.map((t, i) => (
              <span key={i} className="absolute top-0.5 -translate-x-1/2 font-mono text-[9.5px] text-muted-foreground first:translate-x-0 last:-translate-x-full"
                    style={{ left: ((t - a) / (z - a)) * w }}>
                {new Date(t).toISOString().slice(5, 10)}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
