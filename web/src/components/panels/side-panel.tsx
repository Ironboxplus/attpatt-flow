"use client";

import { useMemo, useState } from "react";
import { ChevronRight, ChevronsDownUp, Copy, Layers, X } from "lucide-react";
import type { GArrow, GNode, GraphDoc, NoteRef, Verdict } from "@/lib/types";
import type { VNode } from "@/lib/graph/view";
import { EDGE_DASH, EDGE_LABEL, kindColor, KIND_LABEL, STATUS_LABEL, type Theme } from "@/lib/graph/palette";
import { cellTone, datasetLabel, formatPp } from "@/lib/graph/cells";
import { KIND_ICON, STATUS_ICON, STATUS_VAR } from "@/components/flow/icons";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const ARROW_LABEL: Record<string, string> = {
  generate: "生成回答", prefill: "预填充", ptail: "prompt 特征", screen: "筛选", train_router: "训练 router", route: "路由",
  generate_routed: "按路由生成", read: "读数", probe: "探针", copy: "复制", unknown: "未知",
};
const VERDICT_LABEL: Record<Verdict["kind"], string> = { registered: "登记的规则", judgment: "判断", result: "结果" };

function fmtTime(t: string | null | undefined): string {
  if (!t) return "–";
  return t.replace("T", " ").replace(/:\d\dZ$/, "").replace("Z", "");
}

function fmtSize(b: number | null): string {
  if (b == null) return "–";
  if (b < 1024) return `${b} B`;
  if (b < 1024 ** 2) return `${(b / 1024).toFixed(1)} KB`;
  if (b < 1024 ** 3) return `${(b / 1024 ** 2).toFixed(1)} MB`;
  return `${(b / 1024 ** 3).toFixed(2)} GB`;
}

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function Section({ title, children, extra }: { title: string; children: React.ReactNode; extra?: React.ReactNode }) {
  return (
    <section className="border-t px-4 py-3">
      <header className="mb-2 flex items-center justify-between">
        <h3 className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{title}</h3>
        {extra}
      </header>
      {children}
    </section>
  );
}

function Signed({ v, big }: { v: number | null; big?: boolean }) {
  const t = cellTone(v);
  return (
    <span className={cn("font-mono tabular-nums", big ? "text-[18px] font-semibold" : "text-[12px]")}
          style={{ color: t === "up" ? "var(--up)" : t === "down" ? "var(--down)" : undefined }}>
      {t === "up" ? "▲" : t === "down" ? "▼" : ""}{formatPp(v)}
    </span>
  );
}

function ReadNumbers({ v }: { v: VNode }) {
  const m = v.members;
  const mean = (k: string) => {
    const xs = m.map((x) => num(x.metrics[k])).filter((x): x is number => x != null);
    return xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null;
  };
  const tiles: [string, number | null, boolean][] = [
    ["router − 不插入", mean("router_value"), true],
    ["router − 固定插法", mean("router_minus_fixed"), true],
    ["固定插法 − 不插入", mean("fixed_value"), true],
  ];
  const share = mean("insert_share");
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-3 gap-2">
        {tiles.map(([k, x]) => (
          <div key={k} className="rounded-md border bg-card px-2 py-1.5">
            <div className="text-[10.5px] text-muted-foreground">{k}</div>
            <Signed v={x} big />
          </div>
        ))}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-muted-foreground">
        <span>插入比例 <b className="font-mono font-medium text-foreground">{share != null ? `${Math.round(share * 100)}%` : "–"}</b></span>
        <span>不插入准确率 <b className="font-mono font-medium text-foreground">{mean("base_acc")?.toFixed(2) ?? "–"}</b></span>
        <span>router 准确率 <b className="font-mono font-medium text-foreground">{mean("router_acc")?.toFixed(2) ?? "–"}</b></span>
        <span>题数 <b className="font-mono font-medium text-foreground">{num(m[0].metrics.questions) ?? "–"}</b></span>
      </div>
      {m.length > 1 && (
        <table className="w-full text-[11.5px]">
          <thead className="text-muted-foreground">
            <tr className="text-left"><th className="font-normal">种子</th><th className="text-right font-normal">router − 不插入</th>
              <th className="text-right font-normal">router − 固定</th><th className="text-right font-normal">插入</th></tr>
          </thead>
          <tbody>
            {m.map((x) => (
              <tr key={x.id} className="border-t border-border/60">
                <td className="py-0.5 font-mono">{x.partition.seeds.join(",") || "?"}</td>
                <td className="text-right"><Signed v={num(x.metrics.router_value)} /></td>
                <td className="text-right"><Signed v={num(x.metrics.router_minus_fixed)} /></td>
                <td className="text-right font-mono">{num(x.metrics.insert_share) != null ? `${Math.round(num(x.metrics.insert_share)! * 100)}%` : "–"}</td>
              </tr>
            ))}
            <tr className="border-t font-medium">
              <td className="py-0.5">种子均值</td>
              <td className="text-right"><Signed v={mean("router_value")} /></td>
              <td className="text-right"><Signed v={mean("router_minus_fixed")} /></td>
              <td />
            </tr>
          </tbody>
        </table>
      )}
    </div>
  );
}

function OtherMetrics({ n }: { n: GNode }) {
  const entries = Object.entries(n.metrics).filter(([, v]) => v != null && typeof v !== "object").slice(0, 12);
  if (!entries.length) return <p className="text-[11.5px] text-muted-foreground">没有数值</p>;
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[11.5px]">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="font-mono text-muted-foreground">{k}</dt>
          <dd className="truncate font-mono">{typeof v === "number" ? (Number.isInteger(v) ? v : v.toFixed(3)) : String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function ArrowCard({ a, doc }: { a: GArrow; doc: GraphDoc }) {
  const [open, setOpen] = useState(false);
  const params = JSON.stringify(a.params, null, 1);
  const label = (id: string) => doc.nodes.find((n) => n.id === id)?.label ?? id;
  return (
    <div className="space-y-1.5 rounded-md border bg-card px-2.5 py-2 text-[11.5px]">
      <div className="flex items-center gap-2">
        <span className="font-medium">{ARROW_LABEL[a.type] ?? a.type}</span>
        <svg width="28" height="6" aria-hidden><line x1="0" y1="3" x2="28" y2="3" stroke="var(--edge)" strokeWidth="1.5" strokeDasharray={EDGE_DASH[a.edge_source]} /></svg>
        <span className="text-muted-foreground">{EDGE_LABEL[a.edge_source]}</span>
        <span className="ml-auto flex items-center gap-1" style={{ color: STATUS_VAR[a.status] }}>{STATUS_LABEL[a.status]}</span>
      </div>
      {a.script && <div className="break-all font-mono text-[11px] text-muted-foreground">{a.script}</div>}
      <div className="flex flex-wrap gap-x-3 text-muted-foreground">
        {a.card && <span>卡 <b className="font-mono font-medium text-foreground">{a.card}</b></span>}
        {a.unit && <span className="break-all">单元 <b className="font-mono font-medium text-foreground">{a.unit}</b></span>}
        {a.start && <span>开始 <b className="font-mono font-medium text-foreground">{fmtTime(a.start)}</b></span>}
        {a.end && <span>结束 <b className="font-mono font-medium text-foreground">{fmtTime(a.end)}</b></span>}
        {a.rc != null && <span>退出码 <b className="font-mono font-medium text-foreground">{a.rc}</b></span>}
      </div>
      <div className="text-muted-foreground">输入 {a.inputs.length} 个：<span className="font-mono">{a.inputs.slice(0, 3).map(label).join("，")}{a.inputs.length > 3 ? " …" : ""}</span></div>
      {params !== "{}" && (
        <div>
          <button type="button" className="flex items-center gap-0.5 text-muted-foreground hover:text-foreground" onClick={() => setOpen(!open)}>
            <ChevronRight className={cn("size-3 transition-transform", open && "rotate-90")} />参数
          </button>
          {open && <pre className="scrollbar-thin mt-1 max-h-48 overflow-auto rounded bg-muted px-2 py-1 font-mono text-[10.5px] leading-snug">{params}</pre>}
        </div>
      )}
    </div>
  );
}

function Note({ note }: { note: NoteRef }) {
  return (
    <li className="space-y-0.5">
      <div className="flex items-baseline gap-2">
        <span className="text-[12px] font-medium">{note.title}</span>
      </div>
      <div className="font-mono text-[10.5px] text-muted-foreground">{note.source}{note.time ? ` · ${fmtTime(note.time)}` : ""}</div>
      {note.excerpt && note.excerpt.length > 0 && (
        <blockquote className="border-l-2 pl-2 text-[11px] leading-snug text-muted-foreground">
          {note.excerpt.slice(0, 4).map((l, i) => <p key={i} className="break-words">{l}</p>)}
        </blockquote>
      )}
    </li>
  );
}

export function SidePanel({ v, doc, theme, chain, expanded, onClose, onToggleStack, onSelectMember }: {
  v: VNode; doc: GraphDoc; theme: Theme; chain: { up: Set<string>; down: Set<string> } | null; expanded: boolean;
  onClose: () => void; onToggleStack: () => void; onSelectMember: (id: string) => void;
}) {
  const first = v.members[0];
  const ids = useMemo(() => new Set(v.members.map((m) => m.id)), [v]);
  const producers = useMemo(() => doc.arrows.filter((a) => a.outputs.some((o) => ids.has(o))), [doc, ids]);
  const consumers = useMemo(() => doc.arrows.filter((a) => a.inputs.some((i) => ids.has(i))), [doc, ids]);
  const notes = useMemo(() => {
    const seen = new Set<string>();
    return v.members.flatMap((m) => m.notes).filter((n) => (seen.has(n.source) ? false : (seen.add(n.source), true)))
      .sort((a, b) => (b.time ?? "").localeCompare(a.time ?? ""));
  }, [v]);
  const verdicts = useMemo(() => v.members.flatMap((m) => m.verdict), [v]);
  const issues = useMemo(() => [...new Set(v.members.flatMap((m) => m.issues))], [v]);
  const Icon = KIND_ICON[v.kind];
  const SIcon = STATUS_ICON[v.status];
  const p = v.partition;
  const color = kindColor(v.kind, theme);

  return (
    <aside className="flex h-full min-h-0 flex-col bg-background" aria-label="节点详情" data-testid="side-panel">
      <header className="flex items-start gap-2 px-4 pb-3 pt-3.5">
        <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md" style={{ background: `color-mix(in oklch, ${color} 16%, transparent)` }}>
          <Icon className="size-4" style={{ color }} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="break-all font-mono text-[13px] font-semibold leading-snug">{v.label}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
            <span>{KIND_LABEL[v.kind]}</span>
            <span className="flex items-center gap-1" style={{ color: v.status === "ok" ? undefined : STATUS_VAR[v.status] }}>
              <SIcon className={cn("size-3", v.status === "running" && "animate-spin")} />{STATUS_LABEL[v.status]}
            </span>
            {v.members.length > 1 && <span className="flex items-center gap-1"><Layers className="size-3" />{v.members.length} 个种子 / 成员</span>}
          </div>
        </div>
        <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="关闭"><X /></Button>
      </header>

      <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto pb-6">
        <Section title={v.kind === "read" ? "读数" : "数值"}>
          {v.kind === "read" ? <ReadNumbers v={v} /> : <OtherMetrics n={first} />}
        </Section>

        <Section title="分区">
          <div className="flex flex-wrap gap-1.5 text-[11px]">
            {([["模型", p.model], ["数据集", p.dataset ? datasetLabel(p.dataset) : null], ["划分", p.split],
               ["种子", v.seeds.length ? v.seeds.join(", ") : null], ["范围", p.range !== "all" ? p.range : null]] as [string, string | null][])
              .filter(([, x]) => x).map(([k, x]) => (
                <span key={k} className="rounded-md border bg-card px-1.5 py-0.5"><span className="text-muted-foreground">{k} </span><span className="font-mono">{x}</span></span>
              ))}
            {first.arms.slice(0, 12).map((a) => (
              <span key={a} className="rounded-md bg-secondary px-1.5 py-0.5 font-mono">{a}</span>
            ))}
          </div>
        </Section>

        {chain && (
          <Section title="上下游">
            <p className="text-[11.5px] text-muted-foreground">
              上游 <b className="font-mono text-foreground">{chain.up.size}</b> 个，下游 <b className="font-mono text-foreground">{chain.down.size}</b> 个，已在图上高亮；跨行的连线只在选中时画出。
            </p>
          </Section>
        )}

        {v.members.length > 1 && (
          <Section title="成员" extra={
            <Button variant="outline" size="xs" onClick={onToggleStack}><ChevronsDownUp />{expanded ? "收起堆叠" : "在图上展开"}</Button>
          }>
            <ul className="space-y-px text-[11.5px]">
              {v.members.slice(0, 40).map((m) => {
                const MI = STATUS_ICON[m.status];
                return (
                  <li key={m.id}>
                    <button type="button" className="flex w-full items-center gap-1.5 rounded px-1 py-0.5 text-left hover:bg-muted" onClick={() => onSelectMember(m.id)}>
                      <MI className={cn("size-3 shrink-0", m.status === "running" && "animate-spin")} style={{ color: STATUS_VAR[m.status] }} />
                      <span className="truncate font-mono">{m.label}</span>
                      {m.kind === "read" && <span className="ml-auto"><Signed v={num(m.metrics.router_value)} /></span>}
                    </button>
                  </li>
                );
              })}
            </ul>
          </Section>
        )}

        <Section title={`生成它的箭头（${producers.length}）`}>
          {producers.length ? <div className="space-y-2">{producers.slice(0, 6).map((a) => <ArrowCard key={a.id} a={a} doc={doc} />)}</div>
            : <p className="text-[11.5px] text-muted-foreground">没有找到生成它的步骤（收编时只有结果文件）</p>}
          {consumers.length > 0 && (
            <p className="mt-2 text-[11px] text-muted-foreground">
              被 {consumers.length} 个步骤用到：{[...new Set(consumers.map((a) => ARROW_LABEL[a.type] ?? a.type))].join("、")}
            </p>
          )}
        </Section>

        <Section title="位置">
          <ul className="space-y-1 text-[11px]">
            {v.members.flatMap((m) => m.paths).slice(0, 8).map((path) => (
              <li key={path} className="group flex items-start gap-1">
                <span className="min-w-0 flex-1 break-all font-mono">{path}</span>
                <button type="button" aria-label="复制路径" className="opacity-50 hover:opacity-100" onClick={() => navigator.clipboard?.writeText(path)}>
                  <Copy className="size-3" />
                </button>
              </li>
            ))}
          </ul>
          <div className="mt-2 flex flex-wrap gap-x-4 text-[11px] text-muted-foreground">
            <span>机器 <b className="font-mono font-medium text-foreground">{v.machines.join(", ")}</b></span>
            <span>大小 <b className="font-mono font-medium text-foreground">{fmtSize(v.members.reduce((s, m) => s + (m.size ?? 0), 0))}</b></span>
            <span>更新 <b className="font-mono font-medium text-foreground">{fmtTime(v.time)}</b></span>
          </div>
        </Section>

        <Section title={`实验记录（${notes.length}）`}>
          {notes.length ? <ul className="space-y-3">{notes.slice(0, 8).map((n) => <Note key={n.source} note={n} />)}</ul>
            : <p className="text-[11.5px] text-muted-foreground">实验记录里没有提到它</p>}
        </Section>

        {verdicts.length > 0 && (
          <Section title="结论">
            <ul className="space-y-2 text-[11.5px]">
              {verdicts.slice(0, 6).map((x, i) => (
                <li key={i}>
                  <span className="mr-1.5 rounded bg-secondary px-1 py-px text-[10px]">{VERDICT_LABEL[x.kind]}</span>
                  <span>{x.text}</span>
                  <div className="font-mono text-[10.5px] text-muted-foreground">{x.source}</div>
                </li>
              ))}
            </ul>
          </Section>
        )}

        {issues.length > 0 && (
          <Section title="问题">
            <ul className="list-disc space-y-0.5 pl-4 text-[11.5px]" style={{ color: "var(--st-partial)" }}>
              {issues.map((x) => <li key={x}><span className="text-foreground">{x}</span></li>)}
            </ul>
          </Section>
        )}
      </div>
    </aside>
  );
}
