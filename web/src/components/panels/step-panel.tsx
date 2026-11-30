"use client";

// Side panel of a step card (plan 7.6), in a fixed order: 概要 / 聚合表 / 变体 / 问题 / 数据卡片 / 成员.
import { useEffect, useMemo, useState } from "react";
import { ChevronRight, ChevronsDownUp, X } from "lucide-react";
import type { DataCard, Experiment, GNode, GraphDoc, StepCard } from "@/lib/types";
import type { XNode, XView } from "@/lib/graph/xview";
import { aggTable, cellPicked, memberMarks, picksCells } from "@/lib/graph/xview";
import { ALL_FILTER, type Filter } from "@/lib/graph/filter";
import { loadCardIndex } from "@/lib/graph/data";
import { kindColor, KIND_LABEL, STATUS_LABEL, type Theme } from "@/lib/graph/palette";
import { datasetLabel } from "@/lib/graph/cells";
import { EMPTY_TEXT, statusCounts, stepNumbers } from "@/components/flow/exp-node";
import { KIND_ICON, STATUS_ICON, STATUS_VAR } from "@/components/flow/icons";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { DataCardView } from "./data-card";
import { Analysis, Muted, pct, Section, SettingTable, Signed, useCard } from "./detail-panel";

const MEMBER_PAGE = 60;

function AggTable({ card, models, datasets }: { card: StepCard; models: string[]; datasets: string[] }) {
  const t = aggTable(card, models, datasets);
  const head = card.metric === "accuracy" ? "正确率（成员均值）" : card.metric === "router_minus_fixed" ? "router − 固定" : "成员数";
  if (!t.rows.length) return <Muted>所选格子里没有这一步的数值</Muted>;
  return (
    <div className="scrollbar-thin overflow-x-auto rounded-md border" data-testid="agg-scroll">
      <table className="w-full whitespace-nowrap text-[11px]" data-testid="agg-table">
        <thead className="bg-muted/50 text-muted-foreground">
          <tr>
            <th className="sticky left-0 bg-muted px-2 py-1 text-left font-normal">{head}</th>
            {t.columns.map((c) => {
              const [m, d] = c.split("|");
              return <th key={c} className="px-2 py-1 text-right font-normal"><div className="font-mono">{m}</div><div>{datasetLabel(d)}</div></th>;
            })}
          </tr>
        </thead>
        <tbody>
          {t.rows.map((r) => (
            <tr key={r.key} className="border-t" data-testid="agg-row">
              <td className="sticky left-0 max-w-[180px] truncate bg-background px-2 py-1" title={r.label}>{r.label}</td>
              {r.cells.map((x, i) => (
                <td key={t.columns[i]} className="px-2 py-1 text-right font-mono tabular-nums">
                  {!x ? <span className="text-muted-foreground/70">未跑</span> : (
                    <>
                      {card.metric === "accuracy" ? pct(x.value) : card.metric === "router_minus_fixed" ? <Signed v={x.value} /> : x.n}
                      <span className="ml-1 text-[10px] text-muted-foreground">{x.seeds} 种子</span>
                    </>
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Variant({ e, label, allCells }: { e: Experiment; label: (id: string) => string; allCells: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="rounded-md border bg-card px-2.5 py-1.5" data-testid="variant">
      <button type="button" className="flex w-full items-start gap-1 text-left text-[11.5px]" onClick={() => setOpen(!open)} aria-expanded={open}>
        <ChevronRight className={cn("mt-0.5 size-3 shrink-0 transition-transform", open && "rotate-90")} />
        <span className="min-w-0 flex-1 break-words">{e.title}</span>
        <span className="shrink-0 font-mono text-muted-foreground">{e.members.length}</span>
      </button>
      {open && <SettingTable exp={e} label={label} allCells={allCells} />}
    </li>
  );
}

export function StepPanel({ x, doc, view, theme, models, datasets, filter = ALL_FILTER, onClose, onToggle, onSelect }: {
  x: XNode; doc: GraphDoc; view: XView; theme: Theme; models: string[]; datasets: string[]; filter?: Filter;
  onClose: () => void; onToggle: (id: string) => void; onSelect: (id: string) => void;
}) {
  const st = x.step!;
  const cellsOn = picksCells(filter);
  const nodeById = useMemo(() => new Map(doc.nodes.map((n) => [n.id, n])), [doc]);
  const expById = useMemo(() => new Map((doc.experiments ?? []).map((e) => [e.id, e])), [doc]);
  const stepById = useMemo(() => new Map((doc.steps ?? []).map((s) => [s.id, s])), [doc]);
  const label = (id: string) => nodeById.get(id)?.label ?? id;
  const variants = st.variants.map((id) => expById.get(id)).filter((e): e is Experiment => !!e);
  const expOf = useMemo(() => {
    const m = new Map<string, Experiment>();
    for (const e of variants) for (const id of e.members) m.set(id, e);
    return m;
  }, [variants]);
  const inputs = (st.up ?? []).map((id) => stepById.get(id)).filter((s) => !!s);
  const outputs = (doc.steps ?? []).filter((s) => (s.up ?? []).includes(st.id));
  const onCanvas = new Set(view.nodes.map((n) => n.id));
  const card = useCard<StepCard>(`step_${st.id}`);
  const [withCard, setWithCard] = useState<Set<string> | null>(null);
  useEffect(() => {
    let live = true;
    loadCardIndex().then((s) => live && setWithCard(s));
    return () => { live = false; };
  }, []);
  const [memberPick, setMemberPick] = useState<string | null>(null);
  const member = memberPick ?? (withCard ? x.members.find((m) => withCard.has(m.id))?.id : undefined) ?? x.members[0]?.id ?? null;
  const dataCard = useCard<DataCard>(member);
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const all = useMemo(() => st.members.map((id) => nodeById.get(id)).filter((n): n is GNode => !!n)
    .filter((n) => !cellsOn || cellPicked(filter, `${n.partition.model}|${n.partition.dataset}`)), [st, nodeById, cellsOn, filter]);
  const tail = new Set(st.tail_members ?? []);
  const unrecorded = new Set(st.unrecorded_members ?? []);
  const upMark = (id: string) => (unrecorded.has(id) ? ["上游未记录"] : tail.has(id) ? ["上游不同"] : []);
  const rows = useMemo(() => all.map((n) => ({ n, marks: [...memberMarks(n, expOf.get(n.id) ?? null), ...upMark(n.id)] })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [all, expOf, st]);
  const shown = rows.filter(({ n, marks }) => !q || `${n.label} ${n.partition.model ?? ""} ${n.partition.dataset ?? ""} ${marks.join(" ")}`
    .toLowerCase().includes(q.toLowerCase()));
  const Icon = KIND_ICON[x.kind];
  const SIcon = STATUS_ICON[x.status];
  const color = kindColor(x.kind, theme);
  const go = (id: string) => (onCanvas.has(id) ? onSelect(id) : undefined);

  return (
    <aside className="flex h-full min-h-0 flex-col bg-background" aria-label="步骤详情" data-testid="side-panel">
      <header className="flex items-start gap-2 px-4 pb-3 pt-3.5">
        <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md" style={{ background: `color-mix(in oklch, ${color} 16%, transparent)` }}>
          <Icon className="size-4" style={{ color }} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-[14px] font-semibold leading-snug">{x.title}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
            <span>{KIND_LABEL[x.kind]} · 步骤</span>
            <span className="flex items-center gap-1" style={{ color: x.status === "ok" ? undefined : STATUS_VAR[x.status] }}>
              <SIcon className={cn("size-3", x.status === "running" && "animate-spin")} />{x.empty ? EMPTY_TEXT : `${STATUS_LABEL[x.status]} · ${x.done}/${x.total}`}
            </span>
            {cellsOn && <span className="rounded border px-1" data-testid="cell-scope">所选 {models.length} 个模型 × {datasets.length} 个数据集</span>}
          </div>
        </div>
        <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="关闭"><X /></Button>
      </header>

      <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto pb-6">
        <Section n={1} title="概要" testid="sec-summary" extra={(
          <Button variant="outline" size="xs" onClick={() => onToggle(st.id)} data-testid="expand-variants"><ChevronsDownUp />在图上展开变体</Button>)}>
          <p className="mb-2 text-[12px] leading-relaxed">{x.what}</p>
          {x.empty && (
            <p className="mb-2 rounded-md border border-dashed px-2 py-1.5 text-[12px]" data-testid="empty-note">
              {EMPTY_TEXT}：所选 {models.length} 个模型 × {datasets.length} 个数据集里没有这一步的成员；放宽模型 / 数据集筛选能看到它跑过的格子。
            </p>
          )}
          <p className="mb-2 font-mono text-[11px] tabular-nums">{stepNumbers(x)}{statusCounts(x) ? ` · ${statusCounts(x)}` : ""}</p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[11.5px]">
            <dt className="text-muted-foreground">输入</dt>
            <dd>{inputs.length ? inputs.map((s) => (
              <button key={s!.id} type="button" className="mr-2 underline decoration-dotted underline-offset-2 hover:text-primary" onClick={() => go(s!.id)}>{s!.title}</button>
            )) : "没有记录到上游"}</dd>
            <dt className="text-muted-foreground">输出</dt>
            <dd>{outputs.length ? outputs.map((s) => (
              <button key={s.id} type="button" className="mr-2 underline decoration-dotted underline-offset-2 hover:text-primary" onClick={() => go(s.id)}>{s.title}</button>
            )) : "没有下游步骤"}</dd>
            <dt className="text-muted-foreground">问题</dt>
            <dd>{st.issues.length ? `${st.issues.length} 条，见第 4 节` : "没有"}</dd>
          </dl>
        </Section>

        <Section n={2} title="聚合表" testid="sec-agg">
          {card === undefined ? <Muted>读取…</Muted> : card === null ? <Muted>这一步没有聚合表（成员没有数据卡片）</Muted>
            : <AggTable card={card} models={models} datasets={datasets} />}
        </Section>

        <Section n={3} title={`变体（${variants.length}）`} testid="sec-variants">
          <ul className="space-y-1.5">{variants.map((e) => <Variant key={e.id} e={e} label={label} allCells={cellsOn} />)}</ul>
        </Section>

        <Section n={4} title={`问题（${st.issues.length}）`} testid="sec-issues">
          {st.issues.length ? (
            <ul className="list-disc space-y-0.5 pl-4 text-[11.5px]" style={{ color: "var(--st-partial)" }}>
              {st.issues.slice(0, 40).map((t) => <li key={t}><span className="text-foreground">{t}</span></li>)}
            </ul>
          ) : <Muted>没有记录到问题</Muted>}
        </Section>

        <Section n={5} title="数据卡片" testid="sec-data" extra={x.members.length > 1 ? (
          <select className="max-w-[210px] rounded-md border bg-background px-1.5 py-0.5 font-mono text-[11px]" value={member ?? ""}
                  aria-label="选择成员" onChange={(e) => setMemberPick(e.target.value)} data-testid="member-pick">
            {x.members.slice(0, 200).map((m) => <option key={m.id} value={m.id}>{m.partition.model ?? ""} {m.partition.dataset ?? ""} {m.partition.seeds.length ? `s${m.partition.seeds.join(",")}` : ""} {m.label.slice(-40)}</option>)}
          </select>) : undefined}>
          {!member ? <Muted>{x.empty ? `${EMPTY_TEXT}：没有成员的数据卡片` : "没有成员"}</Muted>
            : dataCard === undefined ? <Muted>读取数据卡片…</Muted> : dataCard === null ? <Muted>这个成员没有数据卡片</Muted> : (
              <div className="space-y-3"><Analysis card={dataCard} /><DataCardView card={dataCard} /></div>
            )}
        </Section>

        <Section n={6} title={`成员（${all.length}）`} testid="sec-members">
          <input className="mb-2 w-full rounded-md border bg-background px-2 py-1 text-[12px]" placeholder="搜索成员（名字、模型、数据集、标记）"
                 value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="搜索成员" data-testid="member-search" />
          <ul className="space-y-0.5 text-[11px]" data-testid="member-list">
            {shown.slice(0, page * MEMBER_PAGE).map(({ n, marks }) => (
              <li key={n.id} className="flex items-start gap-1.5">
                <span className="min-w-0 flex-1 break-all font-mono">{n.partition.model ?? "–"} · {n.partition.dataset ?? "–"}{n.partition.seeds.length ? ` · s${n.partition.seeds.join(",")}` : ""} <span className="text-muted-foreground">{n.label.slice(-48)}</span></span>
                {marks.map((m) => <span key={m} className="shrink-0 rounded bg-secondary px-1 text-[10px]">{m}</span>)}
              </li>
            ))}
          </ul>
          {shown.length > page * MEMBER_PAGE && (
            <Button variant="ghost" size="xs" className="mt-1" onClick={() => setPage(page + 1)}>再显示 {Math.min(MEMBER_PAGE, shown.length - page * MEMBER_PAGE)} 个（共 {shown.length}）</Button>
          )}
        </Section>
      </div>
    </aside>
  );
}
