"use client";

import { useMemo, useState } from "react";
import { CircleDashed, CircleX, FileQuestion, Inbox } from "lucide-react";
import type { GNode, GraphDoc } from "@/lib/types";
import { cn } from "@/lib/utils";

type Tab = "unclassified" | "failed" | "partial";
const TABS: { id: Tab; label: string; icon: typeof CircleX; color: string }[] = [
  { id: "failed", label: "失败", icon: CircleX, color: "var(--st-failed)" },
  { id: "partial", label: "不完整", icon: CircleDashed, color: "var(--st-partial)" },
  { id: "unclassified", label: "未归类", icon: FileQuestion, color: "var(--muted-foreground)" },
];

export function Tray({ doc, onPick }: { doc: GraphDoc; onPick: (nodeId: string) => void }) {
  const groups = useMemo(() => {
    const g: Record<Tab, GNode[]> = { unclassified: [], failed: [], partial: [] };
    for (const n of doc.nodes) {
      if (n.kind === "unclassified") g.unclassified.push(n);
      else if (n.status === "failed") g.failed.push(n);
      else if (n.status === "partial") g.partial.push(n);
    }
    return g;
  }, [doc]);
  const first = TABS.find((t) => groups[t.id].length)?.id ?? "failed";
  const [tab, setTab] = useState<Tab>(first);
  const items = groups[tab];
  return (
    <section aria-label="待处理" className="flex min-h-0 flex-1 flex-col gap-2">
      <header className="flex items-center gap-1.5">
        <Inbox className="size-3.5 text-muted-foreground" />
        <h2 className="text-[12px] font-semibold">待处理</h2>
      </header>
      <div role="tablist" className="flex gap-1">
        {TABS.map((t) => (
          <button key={t.id} role="tab" type="button" aria-selected={tab === t.id} onClick={() => setTab(t.id)}
                  className={cn("flex items-center gap-1 rounded-md px-2 py-1 text-[11px] transition-colors",
                    tab === t.id ? "bg-secondary font-medium text-foreground" : "text-muted-foreground hover:bg-muted")}>
            <t.icon className="size-3" style={{ color: t.color }} />{t.label}
            <span className="font-mono text-[10px] text-muted-foreground">{groups[t.id].length}</span>
          </button>
        ))}
      </div>
      <ul className="scrollbar-thin -mx-1 min-h-0 flex-1 space-y-px overflow-y-auto px-1" data-testid="tray-list">
        {items.length === 0 && <li className="py-3 text-center text-[11px] text-muted-foreground">没有</li>}
        {items.map((n) => {
          const t = TABS.find((x) => x.id === tab)!;
          return (
            <li key={n.id}>
              <button type="button" onClick={() => onPick(n.id)}
                      className="flex w-full items-start gap-1.5 rounded-md px-1.5 py-1 text-left hover:bg-muted">
                <t.icon className="mt-0.5 size-3 shrink-0" style={{ color: t.color }} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-mono text-[11px]">{n.label}</span>
                  <span className="block truncate text-[10.5px] text-muted-foreground">{n.issues[0] ?? n.paths[0]}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
