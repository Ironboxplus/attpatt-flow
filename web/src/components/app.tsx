"use client";

import { memo, useCallback, useDeferredValue, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ChevronUp, LayoutGrid, LoaderCircle, Moon, Search, SlidersHorizontal, Sun, Workflow } from "lucide-react";
import type { GraphDoc, RunStatus } from "@/lib/types";
import { buildXView, type XView } from "@/lib/graph/xview";
import { ALL_FILTER, type Filter } from "@/lib/graph/filter";
import { lineage } from "@/lib/graph/lineage";
import { focusRange, iso, ms, visibleAt } from "@/lib/graph/timeline";
import { layoutKey, type Placement } from "@/lib/graph/xlayout";
import { runLayout } from "@/lib/graph/runLayout";
import { loadGraph, loadProjects, loadStatus, normalizeDoc, selectProject, type Project } from "@/lib/graph/data";
import { flowStore, useFlow } from "@/lib/graph/store";
import type { Theme } from "@/lib/graph/palette";
import { Canvas } from "@/components/flow/canvas";
import { CellMatrix } from "@/components/panels/cell-matrix";
import { Tray } from "@/components/panels/tray";
import { CardPanel, EdgePanel } from "@/components/panels/detail-panel";
import { StepPanel } from "@/components/panels/step-panel";
import { Timeline } from "@/components/panels/timeline";
import { FilterBar, type FilterOptions } from "@/components/panels/filter-bar";
import { SearchDialog } from "@/components/panels/search";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { TooltipProvider } from "@/components/ui/tooltip";
import { BottomSheet } from "@/components/ui/bottom-sheet";
import { useIsMobile } from "@/lib/use-mobile";

const REPLAY_MS = 14000;

/** the picked values in the vocabulary's order (picked values outside it at the end); nothing picked = all */
function picked(all: string[], pick: string[]): string[] {
  return pick.length ? [...all.filter((x) => pick.includes(x)), ...pick.filter((x) => !all.includes(x))] : all;
}
const MemoCanvas = memo(Canvas);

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

// the side panel follows the store on its own, so a selection does not re-render the page around the canvas
const SideHost = memo(function SideHost({ doc, view, theme, models, datasets, filter, expanded, onSelect, onToggle, mobile }: {
  doc: GraphDoc; view: XView; theme: Theme; models: string[]; datasets: string[]; filter: Filter; expanded: Set<string>;
  onSelect: (id: string | null) => void; onToggle: (id: string) => void; mobile: boolean;
}) {
  const selected = useFlow((s) => s.selected);
  const selectedEdge = useFlow((s) => s.edge);
  const chain = useFlow((s) => s.chain);
  const selectedNode = selected ? view.nodes.find((n) => n.id === selected) ?? null : null;
  const edge = selectedEdge ? view.edges.find((e) => e.id === selectedEdge) ?? null : null;
  const close = useCallback(() => {
    flowStore.getState().select(null);
    flowStore.getState().selectEdge(null);
  }, []);
  // phone: the sheet and the card's title come first (in the card's own font: a new weight / size costs ~90 ms of first
  // text layout on a slowed phone), the panel's sections a render later (a slow phone shows the
  // sheet at once instead of after the whole panel)
  const shownNode = useDeferredValue(selectedNode);
  if (mobile) {
    // the same panels in a bottom sheet (half screen, drag up for full, down to close)
    const pending = selectedNode && shownNode?.id !== selectedNode.id;
    return (
      <BottomSheet open={!!(selectedNode || edge)} onClose={close} label="卡片详情" testid="detail-sheet" closeButton={false}>
        {pending ? (
          <div className="px-4 pt-1" data-testid="sheet-pending">
            <h2 className="text-[12px] font-medium leading-snug">{selectedNode.title}</h2>
            <p className="mt-2 text-[12px] text-muted-foreground">读取…</p>
          </div>
        ) : selectedNode ? (
          selectedNode.type === "step" ? (
            <StepPanel key={selectedNode.id} x={selectedNode} doc={doc} view={view} theme={theme} models={models} datasets={datasets} filter={filter}
                       onClose={close} onToggle={onToggle} onSelect={onSelect} />
          ) : (
            <CardPanel key={selectedNode.id} x={selectedNode} doc={doc} view={view} theme={theme} models={models} datasets={datasets} filter={filter}
                       chain={chain} expanded={expanded.has(selectedNode.id)} onClose={close} onToggle={onToggle} onSelect={onSelect} />
          )
        ) : edge ? (
          <EdgePanel e={edge} doc={doc} view={view} onClose={close} onSelect={onSelect} />
        ) : null}
      </BottomSheet>
    );
  }
  return (
    <AnimatePresence>
      {(selectedNode || edge) && (
        <motion.div key="side" initial={{ x: 40, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: 40, opacity: 0 }}
                    transition={{ duration: 0.2, ease: [0.2, 0.7, 0.2, 1] }}
                    className="absolute inset-y-0 right-0 z-10 w-full border-l shadow-xl sm:w-[480px]">
          {selectedNode ? (
            selectedNode.type === "step" ? (
              <StepPanel key={selectedNode.id} x={selectedNode} doc={doc} view={view} theme={theme} models={models} datasets={datasets} filter={filter}
                         onClose={() => onSelect(null)} onToggle={onToggle} onSelect={onSelect} />
            ) : (
              <CardPanel key={selectedNode.id} x={selectedNode} doc={doc} view={view} theme={theme} models={models} datasets={datasets} filter={filter}
                         chain={chain} expanded={expanded.has(selectedNode.id)} onClose={() => onSelect(null)} onToggle={onToggle} onSelect={onSelect} />
            )
          ) : edge ? (
            <EdgePanel e={edge} doc={doc} view={view} onClose={() => flowStore.getState().selectEdge(null)} onSelect={onSelect} />
          ) : null}
        </motion.div>
      )}
    </AnimatePresence>
  );
});

export function App() {
  const [doc, setDoc] = useState<GraphDoc | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [theme, toggleTheme] = useTheme();
  const [filter, setFilter] = useState<Filter>(ALL_FILTER);
  const [scope, setScope] = useState<"cells" | "all">("all");
  const [showReports, setShowReports] = useState(false);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [focusCell, setFocusCell] = useState<string | null>(null);
  const [focusNode, setFocusNode] = useState<{ id: string; nonce: number } | null>(null);
  const [pendingPick, setPendingPick] = useState<{ id: string; nonce: number } | null>(null);
  const [placement, setPlacement] = useState<Placement | null>(null);
  const [layingOut, setLayingOut] = useState(false);
  const [cursor, setCursor] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [leftOpen, setLeftOpen] = useState(false);
  const [projects, setProjects] = useState<Project[]>([]);
  const mobile = useIsMobile();
  const [filterOpen, setFilterOpen] = useState(false);
  const [timelineOpen, setTimelineOpen] = useState(false);
  const [project, setProject] = useState<Project | null>(null);

  // one graph = one project: the project of ?project=, else the first of projects.json
  useEffect(() => {
    let t: ReturnType<typeof setInterval> | undefined;
    loadProjects().then((lst) => {
      const want = new URLSearchParams(window.location.search).get("project");
      const p = lst.find((x) => x.id === want) ?? lst[0];
      selectProject(p);
      setProjects(lst);
      setProject(p);
      loadGraph().then(normalizeDoc).then(setDoc).catch((e: Error) => setError(e.message));
      const poll = () => loadStatus().then((s) => s && setStatus(s));
      poll();
      t = setInterval(poll, 30000);
    }).catch((e: Error) => setError(e.message));
    return () => clearInterval(t);
  }, []);
  // switching loads the other project's page (nothing of the current graph is kept)
  const switchProject = useCallback((id: string) => {
    const u = new URL(window.location.href);
    u.searchParams.set("project", id);
    window.location.assign(u.toString());
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((o) => !o);
      } else if (e.key === "Escape" && !searchOpen) {
        flowStore.getState().select(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [searchOpen]);

  const cells = useMemo<[string, string][]>(() => (doc?.cells ?? []).map((c) => [c.model, c.dataset]), [doc]);
  const models = useMemo(() => doc?.vocab.models ?? [], [doc]);
  const datasets = useMemo(() => doc?.vocab.datasets ?? [], [doc]);
  const runningPaths = useMemo(() => (status?.running ?? []).flatMap((r) => r.paths), [status]);
  const view = useMemo(() => doc ? buildXView(doc, { filter, expanded, showReports, scope, cells, runningPaths }) : null,
    [doc, filter, expanded, showReports, scope, cells, runningPaths]);
  // the grid of a card and the panel show the picked models x datasets only (plan 7.5)
  const pickedModels = useMemo(() => picked(models, filter.models), [models, filter.models]);
  const pickedDatasets = useMemo(() => picked(datasets, filter.datasets), [datasets, filter.datasets]);

  // layout in the worker when the set of cards changes (not when the model / dataset filter only changes the numbers
  // on them: same key, the layout stays); the old layout stays on screen meanwhile
  const lkey = useMemo(() => (view ? layoutKey(view) : ""), [view]);
  const layoutSeq = useRef(0);
  useEffect(() => {
    if (!view) return;
    const seq = ++layoutSeq.current;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLayingOut(true);
    runLayout(view, lkey).then((p) => {
      if (seq !== layoutSeq.current || !p) return;
      setPlacement(p);
      setLayingOut(false);
    }).catch((e: Error) => setError(`layout: ${e.message}`));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lkey]);

  // a selection that is not on the canvas any more is dropped
  useEffect(() => {
    if (!view) return;
    const s = flowStore.getState();
    if (s.selected && !view.nodes.some((n) => n.id === s.selected)) s.select(null);
  }, [view]);

  const onSelect = useCallback((id: string | null) => {
    if (!id || !view) return flowStore.getState().select(null);
    flowStore.getState().select(id, lineage(view.edges, id));
  }, [view]);
  const onSelectEdge = useCallback((id: string) => flowStore.getState().selectEdge(id), []);
  const onToggle = useCallback((id: string) => {
    // a step card opens into its variants, a variant card into its members; a member card closes its variant; a step
    // id from a variant's panel closes the step
    const x = view?.nodes.find((n) => n.id === id);
    const target = x?.type === "member" ? x.exp?.id : x?.type === "reports" ? null : id;
    if (!target) return;
    setExpanded((s) => {
      const n = new Set(s);
      if (n.has(target)) n.delete(target); else n.add(target);
      return n;
    });
  }, [view]);

  // resolve a pick (search, tray) once the node is on the canvas
  if (pendingPick && view) {
    const vid = view.viewOf.get(pendingPick.id) ?? (view.nodes.some((n) => n.id === pendingPick.id) ? pendingPick.id : undefined);
    if (vid) {
      setPendingPick(null);
      setFocusNode({ id: vid, nonce: pendingPick.nonce });
      queueMicrotask(() => flowStore.getState().select(vid, lineage(view.edges, vid)));
    } else if (scope !== "all" || filter !== ALL_FILTER || !showReports) {
      setScope("all");
      setFilter(ALL_FILTER);
      setShowReports(true);
    } else {
      setPendingPick(null);
    }
  }
  const pickSeq = useRef(0);
  const pick = useCallback((nodeId: string) => setPendingPick({ id: nodeId, nonce: ++pickSeq.current }), []);

  const focus = useMemo(() => (doc ? focusRange(doc.events, 0.1) : null), [doc]);
  const range = focus?.range ?? null;

  // replay: the cards that exist at the cursor; others fade out (store, so only changing cards re-render)
  useEffect(() => {
    if (!cursor || !doc || !view) {
      flowStore.getState().setFuture(null);
      return;
    }
    const raw = visibleAt(doc.nodes, cursor);
    flowStore.getState().setFuture(new Set(view.nodes.filter((v) => v.members.some((m) => raw.has(m.id))).map((v) => v.id)));
  }, [cursor, doc, view]);

  useEffect(() => {
    if (!playing || !range) return;
    const a = ms(range[0]), z = ms(range[1]);
    const startCursor = cursor && ms(cursor) < z ? ms(cursor) : a;
    const t0 = performance.now() - ((startCursor - a) / (z - a)) * REPLAY_MS;
    let raf = 0;
    let last = 0;
    const step = (now: number) => {
      const f = Math.min(1, (now - t0) / REPLAY_MS);
      if (now - last > 80 || f >= 1) {            // ~12 updates a second are enough for a replay
        last = now;
        setCursor(iso(a + f * (z - a)));
      }
      if (f < 1) raf = requestAnimationFrame(step);
      else setPlaying(false);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, range]);

  // the cell matrix highlights the experiments that cover the cell
  useEffect(() => {
    if (!focusCell || !view) {
      flowStore.getState().setHighlight(null);
      return;
    }
    const [m, d] = focusCell.split("|");
    // step cards by the step's coverage, variant cards by theirs, member cards by their own cell
    flowStore.getState().setHighlight(new Set(view.nodes.filter((x) => {
      if (x.type === "member") return !!x.members[0] && x.members[0].partition.model === m && x.members[0].partition.dataset === d;
      const cov = x.type === "step" ? x.step : x.exp;
      return cov ? !!cov.coverage.cells[focusCell] : false;
    }).map((x) => x.id)));
  }, [focusCell, view]);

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
    setFocusCell(lane);
    if (!mobile) setLeftOpen(false);              // phone: the sheet stays and shows the cell's numbers
  }, [mobile]);
  const onLocateCell = useCallback(() => setLeftOpen(false), []);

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
      <CellMatrix cells={doc.cells} models={doc.vocab.models} datasets={doc.vocab.datasets} focus={focusCell} onFocus={onFocusCell}
                  onLocate={mobile ? onLocateCell : undefined} />
      <Tray doc={doc} onPick={(id) => { pick(id); setLeftOpen(false); }} />
    </div>
  );
  const shownMembers = view.nodes.reduce((s, v) => s + v.members.length, 0);
  const filterCount = filter.models.length + filter.datasets.length + filter.splits.length + filter.kinds.length + filter.machines.length;

  return (
    <TooltipProvider delayDuration={250}>
      <div className="flex h-dvh flex-col overflow-hidden">
        <header className={mobile ? "flex h-14 shrink-0 items-center gap-1 border-b px-2" : "flex h-12 shrink-0 items-center gap-3 border-b px-4"}>
          <Button variant="ghost" size={mobile ? "icon" : "icon-sm"} className={mobile ? "size-11" : "lg:hidden"} onClick={() => setLeftOpen((o) => !o)}
                  aria-label="单元总览" data-testid="overview-open">
            <LayoutGrid />
          </Button>
          {!mobile && <Workflow className="size-4 text-primary" />}
          <h1 className={mobile ? "sr-only" : "text-[14px] font-semibold"}>实验数据流</h1>
          {projects.length > 1 ? (
            <select className={mobile ? "h-11 min-w-0 max-w-[40vw] rounded-md border bg-background px-1.5 text-[13px]" : "h-8 max-w-[180px] rounded-md border bg-background px-1.5 text-[12px]"} value={project?.id ?? ""}
                    aria-label="项目" data-testid="project-switch" onChange={(e) => switchProject(e.target.value)}>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.name || p.id}</option>)}
            </select>
          ) : project?.name ? <span className={mobile ? "min-w-0 truncate text-[13px] font-medium" : "truncate text-[12px] text-muted-foreground"} data-testid="project-name">{project.name}</span> : null}
          <span className={mobile ? "hidden" : "hidden font-mono text-[11px] text-muted-foreground sm:inline"} data-testid="snapshot-time">
            快照 {exportMeta.generated ? exportMeta.generated.replace("T", " ").slice(0, 16) : "–"} · {doc.experiments?.length ?? 0} 个实验 · {doc.nodes.length} 个数据节点
          </span>
          <div className={mobile ? "ml-auto flex shrink-0 items-center gap-0.5" : "ml-auto flex items-center gap-2"}>
            {runningUnits > 0 && (
              <span className="hidden items-center gap-1 text-[11.5px] sm:flex" style={{ color: "var(--st-running)" }} data-testid="running">
                <LoaderCircle className="size-3.5 animate-spin" />{runningUnits} 个任务在跑
              </span>
            )}
            {(status?.services?.length ?? 0) > 0 && (
              <span className="hidden text-[11px] text-muted-foreground md:inline" data-testid="services"
                    title={status!.services!.map((s) => s.unit).join("\n")}>
                服务正常 · {status!.services!.length}
              </span>
            )}
            {mobile ? (
              <>
                <Button variant="ghost" size="icon" className="size-11" onClick={() => setSearchOpen(true)} aria-label="搜索" data-testid="search"><Search /></Button>
                <Button variant="outline" className="h-11 gap-1.5 px-3 text-[13px]" onClick={() => setFilterOpen(true)} data-testid="filter-open">
                  <SlidersHorizontal />筛选{filterCount ? ` · ${filterCount}` : ""}
                </Button>
              </>
            ) : (
              <Button variant="outline" size="sm" className="h-8 gap-2 text-[12px] font-normal text-muted-foreground" onClick={() => setSearchOpen(true)} data-testid="search">
                <Search />搜索<Kbd className="hidden sm:inline-flex">Ctrl K</Kbd>
              </Button>
            )}
            <Button variant="ghost" size={mobile ? "icon" : "icon-sm"} className={mobile ? "size-11" : undefined} onClick={toggleTheme} aria-label={theme === "dark" ? "浅色" : "深色"} data-testid="theme">
              {theme === "dark" ? <Sun /> : <Moon />}
            </Button>
          </div>
        </header>
        {mobile ? (
          <BottomSheet open={filterOpen} onClose={() => setFilterOpen(false)} label="筛选" testid="filter-sheet" modal>
            <FilterBar layout="sheet" filter={filter} setFilter={setFilter} scope={scope} setScope={setScope} showReports={showReports} setShowReports={setShowReports}
                       options={options} theme={theme} shown={view.nodes.length} members={shownMembers} total={doc.experiments?.length ?? 0} />
          </BottomSheet>
        ) : (
          <FilterBar filter={filter} setFilter={setFilter} scope={scope} setScope={setScope} showReports={showReports} setShowReports={setShowReports}
                     options={options} theme={theme} shown={view.nodes.length} members={shownMembers} total={doc.experiments?.length ?? 0} />
        )}
        <div className="relative flex min-h-0 flex-1">
          {!mobile && <aside className="hidden w-[300px] shrink-0 border-r lg:block">{left}</aside>}
          {mobile && (
            <BottomSheet open={leftOpen} onClose={() => setLeftOpen(false)} label="单元总览" testid="overview-sheet" modal>
              {left}
            </BottomSheet>
          )}
          <AnimatePresence>
            {leftOpen && !mobile && (
              <motion.aside key="left" initial={{ x: -320 }} animate={{ x: 0 }} exit={{ x: -320 }} transition={{ type: "spring", damping: 30, stiffness: 300 }}
                            className="absolute inset-y-0 left-0 z-20 w-[300px] border-r bg-background shadow-lg lg:hidden">
                {left}
              </motion.aside>
            )}
          </AnimatePresence>
          <main className="relative min-w-0 flex-1">
            <MemoCanvas view={view} placement={placement} layingOut={layingOut} theme={theme} models={pickedModels} datasets={pickedDatasets}
                        focusNode={focusNode} onSelect={onSelect} onSelectEdge={onSelectEdge} onToggle={onToggle} mobile={mobile} />
          </main>
          <SideHost doc={doc} view={view} theme={theme} models={pickedModels} datasets={pickedDatasets} filter={filter} expanded={expanded}
                    onSelect={onSelect} onToggle={onToggle} mobile={mobile} />
        </div>
        {mobile && (
          <button type="button" className="flex h-11 shrink-0 items-center gap-2 border-t px-4 text-left text-[12px] text-muted-foreground"
                  onClick={() => setTimelineOpen((o) => !o)} aria-expanded={timelineOpen} data-testid="timeline-toggle">
            <ChevronUp className={timelineOpen ? "size-4 rotate-180 transition-transform" : "size-4 transition-transform"} />
            时间轴{range ? ` · ${range[0].slice(0, 10)} → ${range[1].slice(0, 10)}` : ""}
          </button>
        )}
        <footer className={mobile ? (timelineOpen ? "h-[108px] shrink-0" : "hidden") : "h-[108px] shrink-0 border-t"}>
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
