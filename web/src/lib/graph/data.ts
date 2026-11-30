// Loading the snapshot: static files under /data (default) or the flowgraph API (NEXT_PUBLIC_FLOWGRAPH_API).
import type { DataCard, ExpCard, GArrow, GNode, GraphDoc, RunStatus, StepCard } from "../types";
import { singletonExperiments } from "./xview";

export function mergeShards(doc: GraphDoc, shards: { nodes: GNode[]; arrows: GArrow[] }[]): GraphDoc {
  const nodes = new Map(doc.nodes.map((n) => [n.id, n]));
  const arrows = new Map(doc.arrows.map((a) => [a.id, a]));
  for (const s of shards) {
    for (const n of s.nodes) if (!nodes.has(n.id)) nodes.set(n.id, n);
    for (const a of s.arrows) if (!arrows.has(a.id)) arrows.set(a.id, a);
  }
  return { ...doc, nodes: [...nodes.values()], arrows: [...arrows.values()] };
}

/** older snapshots may lack partition keys or empty lists; the view code relies on them */
export function normalizeDoc(doc: GraphDoc): GraphDoc {
  const nodes = doc.nodes.map((n) => ({
    ...n,
    partition: {
      model: n.partition?.model ?? null, dataset: n.partition?.dataset ?? null, split: n.partition?.split ?? null,
      range: n.partition?.range ?? "all", seeds: n.partition?.seeds ?? [],
    },
    arms: n.arms ?? [], paths: n.paths ?? [], notes: n.notes ?? [], issues: n.issues ?? [], verdict: n.verdict ?? [],
    metrics: n.metrics ?? {},
  }));
  const arrows = doc.arrows.map((a) => ({ ...a, inputs: a.inputs ?? [], outputs: a.outputs ?? [], params: a.params ?? {} }));
  const fixed = { ...doc, nodes, arrows, events: doc.events ?? [], cells: doc.cells ?? [], unclassified: doc.unclassified ?? [] };
  // a snapshot without steps (older exports) shows its experiments as cards (buildXView)
  return { ...fixed, experiments: doc.experiments ?? singletonExperiments(fixed), experiment_edges: doc.experiment_edges ?? [] };
}

const API = process.env.NEXT_PUBLIC_FLOWGRAPH_API ?? "";
const BASE = process.env.NEXT_PUBLIC_FLOWGRAPH_DATA ?? "/data";

async function json<T>(url: string): Promise<T> {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return (await r.json()) as T;
}

/** one graph = one project (plan 7.2): data/projects.json lists them, each snapshot under data/<path>/ */
export interface Project { id: string; name: string; path: string }

let current: Project = { id: "", name: "", path: "" };

/** the project list; a flat data directory (no projects.json) is one project read in place */
export async function loadProjects(): Promise<Project[]> {
  try {
    const lst = API ? (await json<{ projects: Project[] }>(`${API}/api/projects`)).projects
      : await json<Project[]>(`${BASE}/projects.json`);
    if (Array.isArray(lst) && lst.length) return lst;
  } catch { /* flat layout */ }
  return [{ id: "", name: "", path: "" }];
}

/** pick the project whose files the loaders read; the caches of the previous one are dropped */
export function selectProject(p: Project): void {
  current = p;
  indexPromise = null;
  cardCache.clear();
}

export function currentProject(): Project {
  return current;
}

function dir(): string {
  return current.path ? `${BASE}/${current.path}` : BASE;
}

function api(path: string): string {
  return current.id ? `${API}${path}?project=${encodeURIComponent(current.id)}` : `${API}${path}`;
}

export async function loadGraph(): Promise<GraphDoc> {
  if (API) {
    const [g, meta] = await Promise.all([json<GraphDoc>(api("/api/graph")), json<Record<string, unknown>>(api("/api/meta"))]);
    return { ...g, meta: { ...(g.meta ?? {}), export: meta } };
  }
  const base = dir();
  const [doc, meta] = await Promise.all([json<GraphDoc>(`${base}/graph.json`), json<Record<string, unknown>>(`${base}/meta.json`).catch(() => ({}))]);
  const withMeta = { ...doc, meta: { ...(doc.meta ?? {}), export: meta } };
  if (!doc.sharded || !doc.shards?.length) return withMeta;
  const parts = await Promise.all(doc.shards.map((s) => json<{ nodes: GNode[]; arrows: GArrow[] }>(`${base}/${s.file}`)));
  return mergeShards(withMeta, parts);
}

export async function loadStatus(): Promise<RunStatus | null> {
  try {
    return await json<RunStatus>(API ? api("/api/status") : `${dir()}/status.json`);
  } catch {
    return null;
  }
}

// which nodes have a card (cards/index.json), fetched once per project
let indexPromise: Promise<Set<string>> | null = null;

export function loadCardIndex(): Promise<Set<string>> {
  indexPromise ??= fetch(`${dir()}/cards/index.json`, { cache: "no-store" })
    .then((r) => (r.ok ? (r.json() as Promise<{ nodes?: Record<string, unknown> }>) : { nodes: {} }))
    .then((d) => new Set(Object.keys(d.nodes ?? {}))).catch(() => new Set<string>());
  return indexPromise;
}

// data cards are fetched when a side panel needs them, once per id
const cardCache = new Map<string, Promise<DataCard | ExpCard | StepCard | null>>();

export function loadCard<T extends DataCard | ExpCard | StepCard>(id: string): Promise<T | null> {
  let p = cardCache.get(id);
  if (!p) {
    p = fetch(`${dir()}/cards/${encodeURIComponent(id)}.json`, { cache: "no-store" })
      .then((r) => (r.ok ? (r.json() as Promise<DataCard | ExpCard | StepCard>) : null)).catch(() => null);
    cardCache.set(id, p);
  }
  return p as Promise<T | null>;
}
