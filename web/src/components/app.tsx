"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { AnimatePresence, motion } from "motion/react";
import { LayoutGrid, LoaderCircle, Moon, Search, Sun, Workflow } from "lucide-react";
import type { GraphDoc, RunStatus } from "@/lib/types";
import { buildView } from "@/lib/graph/view";
import { ALL_FILTER, type Filter } from "@/lib/graph/filter";
import { lineage } from "@/lib/graph/lineage";
import { focusRange, iso, ms, visibleAt } from "@/lib/graph/timeline";
import type { Placement } from "@/lib/graph/layout";
import { runLayout } from "@/lib/graph/runLayout";
import { loadGraph, loadStatus, normalizeDoc } from "@/lib/graph/data";
import type { Theme } from "@/lib/graph/palette";
import { Canvas } from "@/components/flow/canvas";
import { CellMatrix } from "@/components/panels/cell-matrix";
import { Tray } from "@/components/panels/tray";
import { SidePanel } from "@/components/panels/side-panel";
import { Timeline } from "@/components/panels/timeline";
import { FilterBar, type FilterOptions } from "@/components/panels/filter-bar";
import { SearchDialog } from "@/components/panels/search";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { TooltipProvider } from "@/components/ui/tooltip";

const REPLAY_MS = 14000;

// the theme lives on <html class="dark"> (set before paint by the inline script in layout.tsx)
function subscribeTheme(cb: () => void) {
  const mo = new MutationObserver(cb);
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => mo.disconnect();
}

function useTheme(): [Theme, () => void] {
  const theme = useSyncExternalStore<Theme>(subscribeTheme,
    () => (document.documentElement.classList.contains("dark") ? "dark" : "light"), () => "light");
  const toggle = useCallback(() => {
    const n: Theme = document.documentElement.classList.contains("dark") ? "light" : "dark";
    document.documentElement.classList.toggle("dark", n === "dark");
    document.documentElement.dataset.theme = n;
    try { localStorage.setItem("flow-theme", n); } catch { /* private mode */ }
  }, []);
  return [theme, toggle];
}

export function App() {
  const [doc, setDoc] = useState<GraphDoc | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [theme, toggleTheme] = useTheme();
  const [filter, setFilter] = useState<Filter>(ALL_FILTER);
  const [scope, setScope] = useState<"cells" | "all">("cells");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<string | null>(null);
  const [focusLane, setFocusLane] = useState<string | null>(null);
  const [focusNode, setFocusNode] = useState<{ id: string; nonce: number } | null>(null);
  const [pendingPick, setPendingPick] = useState<{ id: string; nonce: number } | null>(null);
  const [placement, setPlacement] = useState<Placement | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [leftOpen, setLeftOpen] = useState(false);

  useEffect(() => {
    loadGraph().then(normalizeDoc).then(setDoc).catch((e: Error) => setError(e.message));
    const poll = () => loadStatus().then((s) => s && setStatus(s));
    poll();
    const t = setInterval(poll, 30000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((o) => !o);
      } else if (e.key === "Escape" && !searchOpen) {
        setSelected(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [searchOpen]);

  const cells = useMemo<[string, string][]>(() => (doc?.cells ?? []).map((c) => [c.model, c.dataset]), [doc]);
  const runningPaths = useMemo(() => (status?.running ?? []).flatMap((r) => r.paths), [status]);
  const view = useMemo(() => doc ? buildView(doc, { filter, expanded, cells, scope, runningPaths }) : null,
    [doc, filter, expanded, cells, scope, runningPaths]);

  // layout runs when the set of visible nodes changes (not on selection or replay)
  const layoutSeq = useRef(0);
  useEffect(() => {
    if (!view) return;
    const seq = ++layoutSeq.current;
    runLayout(view).then((p) => { if (seq === layoutSeq.current) setPlacement(p); })
      .catch((e: Error) => setError(`layout: ${e.message}`));
  }, [view]);

  const vnodeOf = useMemo(() => {
    const m = new Map<string, string>();
    for (const v of view?.nodes ?? []) for (const x of v.members) m.set(x.id, v.id);
    return m;
  }, [view]);

  // resolve a pick (search, tray, member list) once the node is in the view: adjusting state during render
  if (pendingPick && view) {
    const vid = vnodeOf.get(pendingPick.id);
    if (vid) {
      setPendingPick(null);
      setSelected(vid);
      setFocusLane(null);
      setFocusNode({ id: vid, nonce: pendingPick.nonce });
    } else if (scope !== "all" || filter !== ALL_FILTER) {
      setScope("all");
      setFilter(ALL_FILTER);
    } else {
      setPendingPick(null);
    }
  }

  const pickSeq = useRef(0);
  const pick = useCallback((nodeId: string) => setPendingPick({ id: nodeId, nonce: ++pickSeq.current }), []);
  const toggleStack = useCallback((id: string) => setExpanded((s) => {
    const n = new Set(s);
    if (n.has(id)) n.delete(id); else n.add(id);
    return n;
  }), []);

  const chain = useMemo(() => (selected && view ? lineage(view.edges, selected) : null), [selected, view]);
  const selectedNode = useMemo(() => view?.nodes.find((n) => n.id === selected) ?? null, [view, selected]);
  const focus = useMemo(() => (doc ? focusRange(doc.events, 0.1) : null), [doc]);
  const range = focus?.range ?? null;
  const future = useMemo(() => {
    if (!cursor || !doc || !view) return null;
    const raw = visibleAt(doc.nodes, cursor);
    return new Set(view.nodes.filter((v) => v.members.some((m) => raw.has(m.id))).map((v) => v.id));
  }, [cursor, doc, view]);

  // replay: move the cursor from the first to the last event
  useEffect(() => {
    if (!playing || !range) return;
    const a = ms(range[0]), z = ms(range[1]);
    const startCursor = cursor && ms(cursor) < z ? ms(cursor) : a;
    const t0 = performance.now() - ((startCursor - a) / (z - a)) * REPLAY_MS;
    let raf = 0;
    const step = (now: number) => {
      const f = Math.min(1, (now - t0) / REPLAY_MS);
      setCursor(iso(a + f * (z - a)));
      if (f < 1) raf = requestAnimationFrame(step);
      else setPlaying(false);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, range]);

  const options = useMemo<FilterOptions>(() => {
    if (!doc) return { models: [], datasets: [], splits: [], machines: [] };
    const pool = scope === "cells" ? doc.nodes.filter((n) => cells.some(([m, d]) => m === n.partition.model && d === n.partition.dataset)) : doc.nodes;
    const uniq = (xs: (string | null)[]) => [...new Set(xs.filter((x): x is string => !!x))].sort();
    const order = (xs: string[], pref: string[]) => [...pref.filter((x) => xs.includes(x)), ...xs.filter((x) => !pref.includes(x))];
    return {
      models: order(uniq(pool.map((n) => n.partition.model)), doc.vocab.models),
      datasets: order(uniq(pool.map((n) => n.partition.dataset)), doc.vocab.datasets),
      splits: uniq(pool.map((n) => n.partition.split)),
      machines: uniq(pool.map((n) => n.machine)),
    };
  }, [doc, scope, cells]);

  const onFocusCell = useCallback((lane: string | null) => {
    setFocusLane(lane);
    setSelected(null);
    setLeftOpen(false);
    if (lane) {
      const [m, d] = lane.split("|");
      setFilter((f) => ((f.models.length && !f.models.includes(m)) || (f.datasets.length && !f.datasets.includes(d))
        ? { ...f, models: [], datasets: [] } : f));
    }
  }, []);

  if (error) {
    return <div className="flex h-dvh items-center justify-center p-8 text-[13px]"><div className="max-w-lg"><b>读不到快照</b><p className="mt-1 font-mono text-muted-foreground">{error}</p></div></div>;
  }
  if (!doc || !view) {
    return <div className="flex h-dvh items-center justify-center gap-2 text-[13px] text-muted-foreground"><LoaderCircle className="size-4 animate-spin" />读取快照…</div>;
  }

  const exportMeta = (doc.meta?.export ?? {}) as { generated?: string };
  const runningUnits = status?.running.length ?? 0;
  const left = (
    <div className="flex h-full min-h-0 flex-col gap-5 overflow-hidden p-4">
      <CellMatrix cells={doc.cells} models={doc.vocab.models} datasets={doc.vocab.datasets} focus={focusLane} onFocus={onFocusCell} />
      <Tray doc={doc} onPick={(id) => { pick(id); setLeftOpen(false); }} />
    </div>
  );

  return (
    <TooltipProvider delayDuration={250}>
      <div className="flex h-dvh flex-col overflow-hidden">
        <header className="flex h-12 shrink-0 items-center gap-3 border-b px-4">
          <Button variant="ghost" size="icon-sm" className="lg:hidden" onClick={() => setLeftOpen((o) => !o)} aria-label="单元总览">
            <LayoutGrid />
          </Button>
          <Workflow className="size-4 text-primary" />
          <h1 className="text-[14px] font-semibold">实验数据流</h1>
          <span className="hidden font-mono text-[11px] text-muted-foreground sm:inline" data-testid="snapshot-time">
            快照 {exportMeta.generated ? exportMeta.generated.replace("T", " ").slice(0, 16) : "–"} · {doc.nodes.length} 节点 · {doc.arrows.length} 箭头
          </span>
          <div className="ml-auto flex items-center gap-2">
            {runningUnits > 0 && (
              <span className="hidden items-center gap-1 text-[11.5px] sm:flex" style={{ color: "var(--st-running)" }} data-testid="running">
                <LoaderCircle className="size-3.5 animate-spin" />{runningUnits} 个任务在跑
              </span>
            )}
            <Button variant="outline" size="sm" className="h-8 gap-2 text-[12px] font-normal text-muted-foreground" onClick={() => setSearchOpen(true)} data-testid="search">
              <Search />搜索<Kbd className="hidden sm:inline-flex">Ctrl K</Kbd>
            </Button>
            <Button variant="ghost" size="icon-sm" onClick={toggleTheme} aria-label={theme === "dark" ? "浅色" : "深色"} data-testid="theme">
              {theme === "dark" ? <Sun /> : <Moon />}
            </Button>
          </div>
        </header>
        <FilterBar filter={filter} setFilter={(f) => { setFilter(f); setFocusLane(null); }} scope={scope} setScope={(s) => { setScope(s); setFocusLane(null); }}
                   options={options} theme={theme} shown={view.nodes.reduce((s, v) => s + v.members.length, 0)} total={doc.nodes.length} />
        <div className="relative flex min-h-0 flex-1">
          <aside className="hidden w-[300px] shrink-0 border-r lg:block">{left}</aside>
          <AnimatePresence>
            {leftOpen && (
              <motion.aside key="left" initial={{ x: -320 }} animate={{ x: 0 }} exit={{ x: -320 }} transition={{ type: "spring", damping: 30, stiffness: 300 }}
                            className="absolute inset-y-0 left-0 z-20 w-[300px] border-r bg-background shadow-lg lg:hidden">
                {left}
              </motion.aside>
            )}
          </AnimatePresence>
          <main className="relative min-w-0 flex-1">
            <Canvas view={view} placement={placement} cells={doc.cells} theme={theme} selected={selected} chain={chain} future={future}
                    focusLane={focusLane} focusNode={focusNode} onSelect={setSelected} onToggleStack={toggleStack} />
          </main>
          <AnimatePresence>
            {selectedNode && (
              <motion.div key="side" initial={{ x: 40, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: 40, opacity: 0 }}
                          transition={{ duration: 0.22, ease: [0.2, 0.7, 0.2, 1] }}
                          className="absolute inset-y-0 right-0 z-10 w-full border-l shadow-xl sm:w-[420px] xl:static xl:shadow-none">
                <SidePanel v={selectedNode} doc={doc} theme={theme} chain={chain} expanded={expanded.has(selectedNode.id)}
                           onClose={() => setSelected(null)} onToggleStack={() => toggleStack(selectedNode.id)}
                           onSelectMember={(id) => { setExpanded((s) => new Set(s).add(selectedNode.id)); pick(id); }} />
              </motion.div>
            )}
          </AnimatePresence>
        </div>
        <footer className="h-[108px] shrink-0 border-t">
          <Timeline events={doc.events} range={range} before={focus?.before ?? 0} theme={theme} brush={filter.since && filter.until ? [filter.since, filter.until] : null}
                    cursor={cursor} playing={playing}
                    onBrush={(b) => { setCursor(null); setFilter((f) => ({ ...f, since: b?.[0] ?? null, until: b?.[1] ?? null })); }}
                    onCursor={(t) => { setPlaying(false); setCursor(t); }}
                    onPlay={() => { if (!cursor || (range && cursor >= range[1])) setCursor(range?.[0] ?? null); setPlaying(true); }}
                    onStop={() => { setPlaying(false); }} />
        </footer>
        <SearchDialog doc={doc} open={searchOpen} setOpen={setSearchOpen} theme={theme} onPick={pick} />
      </div>
    </TooltipProvider>
  );
}
