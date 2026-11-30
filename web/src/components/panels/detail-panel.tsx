"use client";

// Side panel of a card (experiment, member or report group) or of an edge.  Card sections, in a fixed order, named
// after the Hugging Face dataset card: 概要 / 结果说明了什么 / 问题 / 实际数据 / 怎么生成的 / 附件和记录.
import { useEffect, useMemo, useState } from "react";
import { ChevronRight, ChevronsDownUp, Copy, X } from "lucide-react";
import type { DataCard, ExpCard, Experiment, GArrow, GNode, GraphDoc, NoteRef, StepCard, Verdict } from "@/lib/types";
import type { XEdge, XNode, XView } from "@/lib/graph/xview";
import { cellPicked, gridOf, picksCells, variantPairs, VERB } from "@/lib/graph/xview";
import { ALL_FILTER, type Filter } from "@/lib/graph/filter";
import { EMPTY_TEXT } from "@/components/flow/exp-node";
import { loadCard, loadCardIndex } from "@/lib/graph/data";
import { EDGE_DASH, EDGE_LABEL, kindColor, KIND_LABEL, STATUS_LABEL, type Theme } from "@/lib/graph/palette";
import { cellTone, datasetLabel, formatPp } from "@/lib/graph/cells";
import { KIND_ICON, STATUS_ICON, STATUS_VAR } from "@/components/flow/icons";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { DataCardView } from "./data-card";
import { Clamp } from "./clamp";

const VERDICT_LABEL: Record<Verdict["kind"], string> = { registered: "登记的规则", judgment: "判断", result: "结果" };
const STATE_LABEL = { done: "跑完", partial: "部分", running: "在跑", failed: "失败", none: "未跑" } as const;

export function fmtTime(t: string | null | undefined): string {
  if (!t) return "–";
  return t.replace("T", " ").replace(/:\d\dZ$/, "").replace("Z", "");
}

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function pct(v: unknown): string {
  const x = num(v);
  return x == null ? "–" : `${(x * 100).toFixed(1)}%`;
}

export function Section({ n, title, children, extra, testid }: { n: number; title: string; children: React.ReactNode; extra?: React.ReactNode; testid?: string }) {
  return (
    <section className="border-t px-4 py-3" data-testid={testid}>
      <header className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-[12px] font-semibold"><span className="mr-1.5 font-mono text-muted-foreground">{n}</span>{title}</h3>
        {extra}
      </header>
      {children}
    </section>
  );
}

export function Signed({ v }: { v: number | null }) {
  const t = cellTone(v);
  return (
    <span className="font-mono tabular-nums" style={{ color: t === "up" ? "var(--up)" : t === "down" ? "var(--down)" : undefined }}>
      {t === "up" ? "▲" : t === "down" ? "▼" : ""}{formatPp(v)}
    </span>
  );
}

export function Muted({ children }: { children: React.ReactNode }) {
  return <p className="text-[11.5px] text-muted-foreground">{children}</p>;
}

function CoverageGrid({ x, models, datasets, pick }: { x: XNode; models: string[]; datasets: string[]; pick: (cell: string) => boolean }) {
  if (!x.exp || !x.exp.coverage.per_cell) return <Muted>不按模型 × 数据集划分（{x.members.length} 个成员）</Muted>;
  const cells = gridOf(x.exp, models, datasets);
  const extra = x.exp.coverage.extra.filter((e) => pick(e.cell));
  return (
    <div className="space-y-1.5">
      <div className="grid gap-1 text-[10.5px]" style={{ gridTemplateColumns: `minmax(70px,auto) repeat(${datasets.length}, minmax(0,1fr))` }}>
        <span />
        {datasets.map((d) => <span key={d} className="text-center text-muted-foreground">{datasetLabel(d)}</span>)}
        {models.map((m) => (
          <div key={m} className="contents">
            <span className="truncate font-mono text-muted-foreground" title={m}>{m}</span>
            {cells.filter((c) => c.model === m).map((c) => (
              <span key={c.dataset} className="gcell flex h-6 items-center justify-center gap-1 font-mono" data-state={c.state}
                    style={{ ["--gc" as string]: "var(--muted-foreground)", background: c.state === "done" ? "var(--muted)" : undefined }}>
                {STATE_LABEL[c.state]}{c.seeds ? ` ${c.seeds}` : ""}
              </span>
            ))}
          </div>
        ))}
      </div>
      {extra.length > 0 && (
        <p className="text-[11px] text-muted-foreground">格子之外：{extra.map((e) => `${e.cell.replace("|", " × ")}（${e.seeds.length || e.seeds_ok} 份）`).join("，")}</p>
      )}
    </div>
  );
}

function ResultTable({ x, card, doc, pick }: { x: XNode; card: ExpCard | null; doc: GraphDoc; pick: (cell: string) => boolean }) {
  const rows: React.ReactNode[] = [];
  const cardCells = card ? Object.entries(card.cells).filter(([c]) => pick(c)) : [];
  if (x.kind === "read") {
    const cells = x.exp ? Object.entries(x.exp.metrics.cells).filter(([c]) => pick(c)) : x.members.map((m) => [`${m.partition.model}|${m.partition.dataset}`, {
      router_value: num(m.metrics.router_value), router_minus_fixed: num(m.metrics.router_minus_fixed),
      insert_share: num(m.metrics.insert_share), seeds: m.partition.seeds, n: 1, fixed_value: null }] as const);
    if (cells.length) {
      rows.push(
        <div key="read" className="scrollbar-thin overflow-x-auto" data-testid="read-scroll"><table className="w-full min-w-[380px] whitespace-nowrap text-[11.5px]" data-testid="read-table">
          <thead className="text-muted-foreground"><tr className="text-left">
            <th className="font-normal">格子</th><th className="text-right font-normal">router − 不插入</th>
            <th className="text-right font-normal">router − 固定</th><th className="text-right font-normal">插入比例</th>
            <th className="text-right font-normal">种子</th></tr></thead>
          <tbody>
            {cells.map(([c, v]) => (
              <tr key={c} className="border-t border-border/60">
                <td className="py-0.5 font-mono">{c.replace("|", " × ")}</td>
                <td className="text-right"><Signed v={v.router_value} /></td>
                <td className="text-right"><Signed v={v.router_minus_fixed} /></td>
                <td className="text-right font-mono">{pct(v.insert_share)}</td>
                <td className="text-right font-mono">{v.seeds.length}</td>
              </tr>
            ))}
          </tbody>
        </table></div>,
      );
    }
  }
  if (card && x.kind === "answers") {
    const arms = [...new Set(cardCells.flatMap(([, c]) => Object.keys((c.accuracy as Record<string, number>) ?? {})))].slice(0, 6);
    if (arms.length) {
      rows.push(
        <div key="acc" className="scrollbar-thin overflow-x-auto"><table className="w-full min-w-[380px] whitespace-nowrap text-[11.5px]" data-testid="acc-table">
          <thead className="text-muted-foreground"><tr className="text-left"><th className="font-normal">格子（正确率，种子均值）</th>
            {arms.map((a) => <th key={a} className="text-right font-mono font-normal">{a}</th>)}<th className="text-right font-normal">种子</th></tr></thead>
          <tbody>
            {cardCells.map(([c, v]) => (
              <tr key={c} className="border-t border-border/60">
                <td className="py-0.5 font-mono">{c.replace("|", " × ")}</td>
                {arms.map((a) => <td key={a} className="text-right font-mono">{pct((v.accuracy as Record<string, number>)?.[a])}</td>)}
                <td className="text-right font-mono">{v.seeds.length}</td>
              </tr>
            ))}
          </tbody>
        </table></div>,
      );
    }
  }
  if (card && x.kind === "prefill") {
    rows.push(
      <ul key="pf" className="space-y-0.5 text-[11.5px]">
        {cardCells.map(([c, v]) => (
          <li key={c}><span className="font-mono">{c.replace("|", " × ")}</span>：
            {Object.entries((v.verdicts as Record<string, number>) ?? {}).map(([k, n]) => `${k} ${n}`).join("，")}</li>
        ))}
      </ul>,
    );
  }
  const verdicts = x.members.flatMap((m) => m.verdict);
  return (
    <div className="space-y-2.5">
      {rows}
      {verdicts.length > 0 && (
        <ul className="space-y-2 text-[11.5px]" data-testid="verdicts">
          {verdicts.slice(0, 8).map((v, i) => (
            <li key={i}>
              <span className="mr-1.5 rounded bg-secondary px-1 py-px text-[10px]">{VERDICT_LABEL[v.kind]}</span>
              <span>{v.text}</span>
              <div className="font-mono text-[10.5px] text-muted-foreground">{v.source}</div>
            </li>
          ))}
        </ul>
      )}
      {!rows.length && !verdicts.length && <Muted>此节点只产出数据，没有结论</Muted>}
      {doc.nodes.length === 0 && null}
    </div>
  );
}

export function Analysis({ card }: { card: DataCard }) {
  const a = card.analysis as Record<string, unknown>;
  if (!a || !Object.keys(a).length) return null;
  if (card.kind === "answers" && a.arms) {
    const arms = a.arms as Record<string, { questions: number; accuracy: number | null; n_out_mean: number | null; at_max_length: number | null }>;
    const pairs = a.pairs as Record<string, number> | undefined;
    const ex = (a.examples as { arm: string; query: string; response: string }[] | undefined) ?? [];
    return (
      <div className="space-y-2 text-[11.5px]" data-testid="analysis">
        <div className="scrollbar-thin overflow-x-auto"><table className="w-full min-w-[400px] whitespace-nowrap">
          <thead className="text-muted-foreground"><tr className="text-left"><th className="font-normal">臂</th><th className="text-right font-normal">题数</th>
            <th className="text-right font-normal">正确率</th><th className="text-right font-normal">平均回答长度</th><th className="text-right font-normal">到最大长度</th></tr></thead>
          <tbody>
            {Object.entries(arms).map(([k, v]) => (
              <tr key={k} className="border-t border-border/60">
                <td className="font-mono">{k}</td><td className="text-right font-mono">{v.questions}</td>
                <td className="text-right font-mono">{pct(v.accuracy)}</td><td className="text-right font-mono">{v.n_out_mean ?? "–"}</td>
                <td className="text-right font-mono">{v.at_max_length ?? "–"}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
        {pairs && <p className="text-muted-foreground">逐题配对 b0 × b1：都对 {pairs.both_right} · 都错 {pairs.both_wrong} · 只 b0 对 {pairs.only_b0} · 只 b1 对 {pairs.only_b1}</p>}
        {ex.slice(0, 2).map((e, i) => (
          <div key={i} className="rounded-md border bg-card p-2">
            <div className="mb-0.5 font-mono text-[10.5px] text-muted-foreground">样例 {i + 1} · {e.arm}</div>
            <Clamp className="break-words"><b className="font-medium">题：</b>{e.query}</Clamp>
            <Clamp className="break-words text-muted-foreground"><b className="font-medium text-foreground">答：</b>{e.response}</Clamp>
          </div>
        ))}
      </div>
    );
  }
  const flat = Object.entries(a).filter(([, v]) => v != null && (typeof v !== "object" || Array.isArray(v)) && !(Array.isArray(v) && v.length > 12));
  const nested = Object.entries(a).filter(([, v]) => v && typeof v === "object" && !Array.isArray(v)).slice(0, 4);
  return (
    <div className="space-y-1.5 text-[11.5px]" data-testid="analysis">
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
        {flat.map(([k, v]) => (
          <div key={k} className="contents"><dt className="font-mono text-muted-foreground">{k}</dt>
            <dd className="truncate font-mono">{Array.isArray(v) ? v.join(", ") : typeof v === "number" ? (Number.isInteger(v) ? v : v.toFixed(3)) : String(v)}</dd></div>
        ))}
      </dl>
      {nested.map(([k, v]) => (
        <div key={k}>
          <div className="font-mono text-muted-foreground">{k}</div>
          <pre className="scrollbar-thin max-h-32 overflow-auto rounded bg-muted px-2 py-1 font-mono text-[10.5px]">{JSON.stringify(v, null, 1)}</pre>
        </div>
      ))}
    </div>
  );
}

function ArrowCard({ a, label }: { a: GArrow; label: (id: string) => string }) {
  const [open, setOpen] = useState(false);
  const params = JSON.stringify(a.params, null, 1);
  return (
    <div className="space-y-1 rounded-md border bg-card px-2.5 py-2 text-[11.5px]">
      <div className="flex items-center gap-2">
        <span className="font-medium">{VERB[a.type] ?? a.type}</span>
        <svg width="28" height="6" aria-hidden><line x1="0" y1="3" x2="28" y2="3" stroke="var(--edge)" strokeWidth="1.5" strokeDasharray={EDGE_DASH[a.edge_source]} /></svg>
        <span className="text-muted-foreground">{EDGE_LABEL[a.edge_source]}</span>
        <span className="ml-auto" style={{ color: STATUS_VAR[a.status] }}>{STATUS_LABEL[a.status]}</span>
      </div>
      {a.script && <div className="break-all text-[11px] text-muted-foreground">{a.script}</div>}
      {a.script_raw && a.script_raw !== a.script && (
        <div className="break-all font-mono text-[10.5px] text-muted-foreground/80" data-testid="script-raw">原文：{a.script_raw}</div>
      )}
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

function settingText(v: unknown): string {
  if (v === null || v === undefined) return "未读到";
  if (typeof v === "string") return v;
  if (Array.isArray(v)) return v.map((x) => (typeof x === "string" ? x : JSON.stringify(x))).join("，");
  return JSON.stringify(v);
}

/** the "实验设置" table (plan 7.4): what makes the members one experiment, each value with its source file */
/** a part of the panel that is the experiment's own and cannot be split by cell (shown while cells are picked) */
function AllCells({ on }: { on: boolean }) {
  return on ? <span className="rounded bg-secondary px-1 py-px text-[10px] font-normal text-muted-foreground" data-testid="all-cells">全部格子</span> : null;
}

export function SettingTable({ exp, label, allCells }: { exp: Experiment; label: (id: string) => string; allCells: boolean }) {
  const rows = exp.setting ?? [];
  const marks = Object.entries(exp.member_marks ?? {});
  return (
    <div className="mt-3" data-testid="exp-setting">
      <div className="mb-1 flex items-center gap-2 text-[11.5px] font-medium">
        实验设置<AllCells on={allCells} />
        {exp.setting_complete === false && <span className="rounded px-1 text-[10.5px]" style={{ color: "var(--st-partial)", border: "1px solid currentColor" }}>设置未读到</span>}
      </div>
      {rows.length ? (
        <div className="overflow-x-auto rounded-md border" data-testid="setting-scroll">
          <table className="w-full min-w-[420px] text-[11px]">
            <thead className="bg-muted/50 text-muted-foreground"><tr><th className="px-2 py-1 text-left font-normal">字段</th><th className="px-2 py-1 text-left font-normal">值</th><th className="px-2 py-1 text-left font-normal">读自</th></tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.field}-${i}`} className="border-t align-top">
                  <td className="whitespace-nowrap px-2 py-1">{r.label}{!r.in_signature && <span className="text-muted-foreground">（不计入）</span>}</td>
                  <td className="break-all px-2 py-1 font-mono" style={r.value == null ? { color: "var(--st-partial)" } : undefined}>{settingText(r.value)}</td>
                  <td className="break-all px-2 py-1 font-mono text-muted-foreground">{r.from ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Muted>收编时没有读到任何设置字段</Muted>}
      {marks.length > 0 && (
        <div className="mt-2 text-[11px]" data-testid="member-marks">
          <span className="text-muted-foreground">同一格子同一种子只算一次，另外 {marks.length} 个成员：</span>
          <ul className="mt-0.5 space-y-0.5">
            {marks.slice(0, 6).map(([id, m]) => <li key={id} className="break-all"><span className="font-mono">{label(id)}</span> · {m}</li>)}
            {marks.length > 6 && <li className="text-muted-foreground">共 {marks.length} 个</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

function Note({ note }: { note: NoteRef }) {
  return (
    <li className="space-y-0.5">
      <div className="text-[12px] font-medium">{note.title}</div>
      <div className="font-mono text-[10.5px] text-muted-foreground">{note.source}{note.time ? ` · ${fmtTime(note.time)}` : ""}</div>
      {note.excerpt && note.excerpt.length > 0 && (
        <blockquote className="border-l-2 pl-2 text-[11px] leading-snug text-muted-foreground">
          {note.excerpt.slice(0, 3).map((l, i) => <p key={i} className="break-words">{l}</p>)}
        </blockquote>
      )}
    </li>
  );
}

export function useCard<T extends DataCard | ExpCard | StepCard>(id: string | null): T | null | undefined {
  const [state, setState] = useState<{ id: string | null; card: T | null | undefined }>({ id: null, card: undefined });
  useEffect(() => {
    let live = true;
    if (id) loadCard<T>(id).then((c) => live && setState({ id, card: c }));
    return () => { live = false; };
  }, [id]);
  return id && state.id === id ? state.card : undefined;
}

export function CardPanel({ x, doc, view, theme, models, datasets, filter = ALL_FILTER, chain, expanded, onClose, onToggle, onSelect }: {
  x: XNode; doc: GraphDoc; view: XView; theme: Theme; models: string[]; datasets: string[]; filter?: Filter;
  chain: { up: Set<string>; down: Set<string> } | null; expanded: boolean;
  onClose: () => void; onToggle: (id: string) => void; onSelect: (id: string) => void;
}) {
  // plan 7.5: with picked cells, everything that can be split by cell shows those cells only; the rest says 全部格子
  const cellsOn = picksCells(filter);
  const pick = (cell: string) => !cellsOn || cellPicked(filter, cell);
  const times = x.members.map((m) => m.updated ?? m.created).filter((t): t is string => !!t).sort();
  const [memberPick, setMemberPick] = useState<{ card: string; member: string } | null>(null);
  const [withCard, setWithCard] = useState<Set<string> | null>(null);
  useEffect(() => {
    let live = true;
    loadCardIndex().then((s) => live && setWithCard(s));
    return () => { live = false; };
  }, []);
  const firstWithCard = withCard ? x.members.find((m) => withCard.has(m.id))?.id : undefined;
  const member = memberPick && memberPick.card === x.id ? memberPick.member : firstWithCard ?? x.members[0]?.id ?? null;
  const expCard = useCard<ExpCard>(x.type === "exp" ? `exp_${x.id}` : null);
  const card = useCard<DataCard>(member);
  const ids = useMemo(() => new Set(x.members.map((m) => m.id)), [x]);
  const producers = useMemo(() => doc.arrows.filter((a) => a.outputs.some((o) => ids.has(o))), [doc, ids]);
  const nodeById = useMemo(() => new Map(doc.nodes.map((n) => [n.id, n])), [doc]);
  const label = (id: string) => nodeById.get(id)?.label ?? id;
  const titleOf = useMemo(() => new Map(view.nodes.map((n) => [n.id, n.title])), [view]);
  const notes = useMemo(() => {
    const seen = new Set<string>();
    return x.members.flatMap((m) => m.notes).filter((n) => (seen.has(n.source) ? false : (seen.add(n.source), true)))
      .sort((a, b) => (b.time ?? "").localeCompare(a.time ?? ""));
  }, [x]);
  const issues = useMemo(() => {
    const own = x.exp && x.type === "exp" ? x.exp.issues : [...new Set(x.members.flatMap((m) => m.issues))];
    return [...own, ...(card?.issues ?? []).map((i) => `数据卡片：${i}`)];
  }, [x, card]);
  const attachments = (x.type === "exp" && x.exp ? x.exp.attachments : []).map((id) => nodeById.get(id)).filter((n): n is GNode => !!n);
  const Icon = KIND_ICON[x.kind];
  const SIcon = STATUS_ICON[x.status];
  const color = kindColor(x.kind, theme);
  const up = chain ? [...chain.up].filter((id) => titleOf.has(id)) : [];
  const down = chain ? [...chain.down].filter((id) => titleOf.has(id)) : [];

  return (
    <aside className="flex h-full min-h-0 flex-col bg-background" aria-label="卡片详情" data-testid="side-panel">
      <header className="flex items-start gap-2 px-4 pb-3 pt-3.5">
        <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md" style={{ background: `color-mix(in oklch, ${color} 16%, transparent)` }}>
          <Icon className="size-4" style={{ color }} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-[14px] font-semibold leading-snug">{x.title}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
            <span>{KIND_LABEL[x.kind]}{x.type === "member" ? " · 成员" : x.type === "reports" ? " · 报告组" : " · 实验"}</span>
            <span className="flex items-center gap-1" style={{ color: x.status === "ok" ? undefined : STATUS_VAR[x.status] }}>
              <SIcon className={cn("size-3", x.status === "running" && "animate-spin")} />{x.empty ? EMPTY_TEXT : `${STATUS_LABEL[x.status]} · ${x.done}/${x.total}`}
            </span>
            {cellsOn && <span className="rounded border px-1" data-testid="cell-scope">所选 {models.length} 个模型 × {datasets.length} 个数据集</span>}
          </div>
        </div>
        <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="关闭"><X /></Button>
      </header>

      <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto pb-6">
        <Section n={1} title="概要" testid="sec-summary" extra={x.exp && x.type !== "reports" ? (
          <div className="flex gap-1">
            {doc.steps && x.step && (
              <Button variant="outline" size="xs" onClick={() => onToggle(x.step!.id)} data-testid="collapse-step">收起成一步</Button>
            )}
            <Button variant="outline" size="xs" onClick={() => onToggle(x.type === "member" ? x.exp!.id : x.id)}>
              <ChevronsDownUp />{expanded || x.type === "member" ? "收起成员" : "在图上展开成员"}
            </Button>
          </div>) : undefined}>
          <p className="mb-2 text-[12px] leading-relaxed">{x.what}</p>
          {x.empty && (
            <p className="mb-2 rounded-md border border-dashed px-2 py-1.5 text-[12px]" data-testid="empty-note">
              {EMPTY_TEXT}：所选 {models.length} 个模型 × {datasets.length} 个数据集里没有这张卡的成员；放宽模型 / 数据集筛选能看到它跑过的格子。
            </p>
          )}
          <CoverageGrid x={x.type === "member" && x.exp ? { ...x, exp: x.exp } : x} models={models} datasets={datasets} pick={pick} />
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] text-muted-foreground">
            {cellsOn ? (
              <>
                <span>时间 <b className="font-mono font-medium text-foreground">{fmtTime(times[0])} → {fmtTime(times[times.length - 1])}</b></span>
                <span>机器 <b className="font-mono font-medium text-foreground">{[...new Set(x.members.map((m) => m.machine ?? "?"))].join(", ") || "–"}</b></span>
              </>
            ) : (
              <>
                <span>时间 <b className="font-mono font-medium text-foreground">{fmtTime(x.exp?.time.start ?? x.time)} → {fmtTime(x.exp?.time.end ?? x.time)}</b></span>
                <span>机器 <b className="font-mono font-medium text-foreground">{(x.exp?.machines ?? [...new Set(x.members.map((m) => m.machine ?? "?"))]).join(", ") || "–"}</b></span>
              </>
            )}
          </div>
          {x.exp && <SettingTable exp={x.exp} label={label} allCells={cellsOn} />}
        </Section>

        <Section n={2} title="结果说明了什么" testid="sec-results">
          <ResultTable x={x} card={expCard ?? null} doc={doc} pick={pick} />
        </Section>

        <Section n={3} title={`问题（${issues.length}）`} testid="sec-issues" extra={<AllCells on={cellsOn && x.type === "exp"} />}>
          {issues.length ? (
            <ul className="list-disc space-y-0.5 pl-4 text-[11.5px]" style={{ color: "var(--st-partial)" }}>
              {issues.slice(0, 30).map((t) => <li key={t}><span className="text-foreground">{t}</span></li>)}
            </ul>
          ) : <Muted>没有记录到问题</Muted>}
        </Section>

        <Section n={4} title="实际数据" testid="sec-data" extra={x.members.length > 1 ? (
          <select className="max-w-[210px] rounded-md border bg-background px-1.5 py-0.5 font-mono text-[11px]" value={member ?? ""}
                  aria-label="选择成员" onChange={(e) => setMemberPick({ card: x.id, member: e.target.value })} data-testid="member-pick">
            {x.members.slice(0, 200).map((m) => <option key={m.id} value={m.id}>{m.partition.model ?? ""} {m.partition.dataset ?? ""} {m.partition.seeds.length ? `s${m.partition.seeds.join(",")}` : ""} {m.label.slice(-40)}{x.exp?.member_marks?.[m.id] ? ` · ${x.exp.member_marks[m.id].split("：")[0]}` : ""}</option>)}
          </select>) : undefined}>
          {!member ? <Muted>{x.empty ? `${EMPTY_TEXT}：没有成员的数据卡片` : "没有成员"}</Muted>
            : card === undefined ? <Muted>读取数据卡片…</Muted> : card === null ? <Muted>这个成员没有数据卡片（没有数据文件，或卡片还没生成）</Muted> : (
            <div className="space-y-3">
              <Analysis card={card} />
              <DataCardView card={card} />
            </div>
          )}
        </Section>

        <Section n={5} title="怎么生成的" testid="sec-made">
          {x.exp?.scripts && x.exp.scripts.length > 0 && (
            <div className="mb-2 text-[11.5px]" data-testid="exp-scripts">
              <div className="text-muted-foreground">{x.exp.scripts.length > 1 ? `${x.exp.scripts.length} 种脚本` : "脚本"}（模型 / 数据集 / 种子写成 {"{M}"} / {"{D}"} / {"{seed}"}）<AllCells on={cellsOn} />：</div>
              <ul className="space-y-0.5">{x.exp.scripts.map((s) => <li key={s.text} className="break-all">{s.text} <span className="text-muted-foreground">×{s.count}</span></li>)}</ul>
            </div>
          )}
          {producers.length ? (
            <div className="space-y-2">
              {producers.slice(0, 3).map((a) => <ArrowCard key={a.id} a={a} label={label} />)}
              {producers.length > 3 && <Muted>共 {producers.length} 个步骤，按类型：{Object.entries(producers.reduce<Record<string, number>>((s, a) => ({ ...s, [a.type]: (s[a.type] ?? 0) + 1 }), {})).map(([t, n]) => `${VERB[t] ?? t} ×${n}`).join("，")}</Muted>}
            </div>
          ) : <Muted>没有找到生成它的步骤（收编时只有结果文件）</Muted>}
          {(up.length > 0 || down.length > 0) && (
            <div className="mt-2 space-y-1 text-[11.5px]">
              {([["上游", up], ["下游", down]] as const).map(([k, xs]) => xs.length > 0 && (
                <div key={k}><span className="text-muted-foreground">{k} {xs.length}：</span>
                  {xs.slice(0, 8).map((id) => (
                    <button key={id} type="button" className="mr-2 underline decoration-dotted underline-offset-2 hover:text-primary" onClick={() => onSelect(id)}>{titleOf.get(id)}</button>
                  ))}
                </div>
              ))}
            </div>
          )}
          <ul className="mt-2 space-y-0.5 text-[11px]">
            {x.members.flatMap((m) => m.paths).slice(0, 4).map((p) => (
              <li key={p} className="flex items-start gap-1"><span className="min-w-0 flex-1 break-all font-mono">{p}</span>
                <button type="button" aria-label="复制路径" className="opacity-50 hover:opacity-100" onClick={() => navigator.clipboard?.writeText(p)}><Copy className="size-3" /></button></li>
            ))}
          </ul>
        </Section>

        <Section n={6} title={`附件和记录（${attachments.length + notes.length}）`} testid="sec-more"
                 extra={<AllCells on={cellsOn && attachments.length > 0} />}>
          {attachments.length > 0 && (
            <ul className="mb-3 space-y-0.5 text-[11.5px]">
              {attachments.slice(0, 12).map((r) => <li key={r.id} className="truncate font-mono" title={r.paths[0]}>{KIND_LABEL[r.kind]} · {r.label}</li>)}
              {(x.exp?.attachments_total ?? 0) > 12 && <li className="text-muted-foreground">共 {x.exp?.attachments_total} 份</li>}
            </ul>
          )}
          {notes.length ? <ul className="space-y-3">{notes.slice(0, 8).map((n) => <Note key={n.source} note={n} />)}</ul>
            : <Muted>实验记录里没有提到它</Muted>}
        </Section>
      </div>
    </aside>
  );
}

export function EdgePanel({ e, doc, view, onClose, onSelect }: { e: XEdge; doc: GraphDoc; view: XView; onClose: () => void; onSelect: (id: string) => void }) {
  const arrows = useMemo(() => {
    const ids = new Set(e.arrows);
    return doc.arrows.filter((a) => ids.has(a.id));
  }, [doc, e]);
  const nodeById = useMemo(() => new Map(doc.nodes.map((n) => [n.id, n])), [doc]);
  const titleOf = new Map(view.nodes.map((n) => [n.id, n.title]));
  const scripts = Object.entries(arrows.reduce<Record<string, number>>((s, a) => (a.script ? { ...s, [a.script]: (s[a.script] ?? 0) + 1 } : s), {}));
  const outs = arrows.flatMap((a) => a.outputs).map((id) => nodeById.get(id)).filter((n): n is GNode => !!n);
  const ok = outs.filter((n) => n.status === "ok" || n.status === "legacy" || n.status === "foreign").length;
  const failed = outs.filter((n) => n.status === "failed").length;
  const times = [...arrows.flatMap((a) => [a.start, a.end]), ...outs.map((n) => n.updated)].filter((t): t is string => !!t).sort();
  const machines = [...new Set(outs.map((n) => n.machine ?? "?"))];
  const label = (id: string) => nodeById.get(id)?.label ?? id;
  // plan 7.6: an edge between step cards says which variants it connects
  const pairs = useMemo(() => variantPairs(doc, view, e), [doc, view, e]);
  const expTitles = useMemo(() => new Map((doc.experiments ?? []).map((x) => [x.id, x.title])), [doc]);
  const expTitle = (id: string) => expTitles.get(id) ?? label(id);
  return (
    <aside className="flex h-full min-h-0 flex-col bg-background" aria-label="这条线做了什么" data-testid="edge-panel">
      <header className="flex items-start gap-2 px-4 pb-3 pt-3.5">
        <div className="min-w-0 flex-1">
          <h2 className="text-[14px] font-semibold">这条线做了什么</h2>
          <p className="mt-0.5 text-[12px]">{e.label}</p>
        </div>
        <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="关闭"><X /></Button>
      </header>
      <div className="scrollbar-thin min-h-0 flex-1 space-y-3 overflow-y-auto border-t px-4 py-3 pb-6 text-[11.5px]">
        <p>
          从 <button type="button" className="font-medium underline decoration-dotted underline-offset-2" onClick={() => onSelect(e.source)}>{titleOf.get(e.source)}</button>
          {" "}到 <button type="button" className="font-medium underline decoration-dotted underline-offset-2" onClick={() => onSelect(e.target)}>{titleOf.get(e.target)}</button>
        </p>
        <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-muted-foreground">
          <span>步骤 <b className="font-mono text-foreground">{e.count}</b>{e.allCount !== e.count ? `（所选格子；全部格子 ${e.allCount}）` : ""}</span>
          <span>成功 <b className="font-mono text-foreground">{ok}</b> / 失败 <b className="font-mono text-foreground">{failed}</b> / 产出 <b className="font-mono text-foreground">{outs.length}</b></span>
          <span>来源 <b className="text-foreground">{EDGE_LABEL[e.edgeSource]}</b></span>
          <span>机器 <b className="font-mono text-foreground">{machines.join(", ")}</b></span>
          <span>时间 <b className="font-mono text-foreground">{fmtTime(times[0])} → {fmtTime(times[times.length - 1])}</b></span>
        </div>
        {pairs.length > 0 && (
          <div data-testid="variant-pairs"><div className="mb-0.5 text-muted-foreground">连着的变体（{pairs.length} 对）</div>
            <ul className="space-y-1">{pairs.slice(0, 12).map((p) => (
              <li key={`${p.source}>${p.target}`} className="break-words">{expTitle(p.source)} <span className="text-muted-foreground">→</span> {expTitle(p.target)} <span className="font-mono text-muted-foreground">×{p.count}</span></li>
            ))}</ul>
            {pairs.length > 12 && <Muted>还有 {pairs.length - 12} 对</Muted>}
          </div>
        )}
        {scripts.length > 0 && (
          <div><div className="mb-0.5 text-muted-foreground">脚本</div>
            <ul className="space-y-0.5">{scripts.map(([s, n]) => <li key={s} className="break-all font-mono">{s} <span className="text-muted-foreground">×{n}</span></li>)}</ul></div>
        )}
        <div className="space-y-2">{arrows.slice(0, 4).map((a) => <ArrowCard key={a.id} a={a} label={label} />)}</div>
        {arrows.length > 4 && <Muted>还有 {arrows.length - 4} 个步骤</Muted>}
      </div>
    </aside>
  );
}
