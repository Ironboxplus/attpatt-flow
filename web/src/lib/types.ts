// Shapes of the exported snapshot (backend/flowgraph/export.py)

export type Kind =
  | "qset" | "answers" | "prefill" | "ptail" | "screen" | "router" | "routing" | "read" | "probe" | "report" | "note"
  | "unclassified";
export type Status = "ok" | "partial" | "failed" | "legacy" | "foreign" | "running";
export type EdgeSource = "structural" | "convention" | "journal";

export interface Partition {
  model: string | null;
  dataset: string | null;
  split: string | null;
  seeds: number[];
  range: string;
}

export interface NoteRef {
  source: string;
  file?: string;
  line?: number;
  time: string | null;
  title: string;
  tokens?: string[];
  excerpt?: string[];
}

export interface Verdict {
  kind: "registered" | "judgment" | "result";
  text: string;
  source: string;
  entry: string;
}

export interface GNode {
  id: string;
  kind: Kind;
  label: string;
  partition: Partition;
  arms: string[];
  machine: string | null;
  paths: string[];
  size: number | null;
  created: string | null;
  updated: string | null;
  status: Status;
  metrics: Record<string, unknown>;
  verdict: Verdict[];
  notes: NoteRef[];
  issues: string[];
  group: string | null;
  source: string;
}

export interface GArrow {
  id: string;
  type: string;
  inputs: string[];
  outputs: string[];
  script: string | null;
  params: Record<string, unknown>;
  card: string | null;
  unit: string | null;
  start: string | null;
  end: string | null;
  rc: number | null;
  edge_source: EdgeSource;
  status: Status;
}

export interface GEvent {
  time: string;
  kind: string;
  ref: string;
  label: string;
}

export interface CellLatest {
  group: string;
  reads: number;
  labels: string[];
  seeds: number[];
  router_value: number | null;
  router_minus_fixed: number | null;
  fixed_value: number | null;
  insert_share: number | null;
  per_seed: { seed: number | null; router_value: number | null; router_minus_fixed: number | null; id: string }[];
  updated: string;
  machines: string[];
}

export interface Cell {
  model: string;
  dataset: string;
  counts: Record<string, number>;
  running: number;
  failed: number;
  read_groups: number;
  latest: CellLatest | null;
  notes: { source: string; time: string | null; title: string }[];
}

export interface GraphDoc {
  schema: number;
  nodes: GNode[];
  arrows: GArrow[];
  events: GEvent[];
  cells: Cell[];
  unclassified: { id: string; label: string; issues: string[]; paths: string[] }[];
  vocab: { models: string[]; datasets: string[]; kinds: Kind[]; arrow_types: string[]; statuses: Status[] };
  meta?: Record<string, unknown>;
  sharded?: boolean;
  shards?: { file: string; model: string; dataset: string; nodes: number; arrows: number }[];
}

export interface RunStatus {
  time?: string;
  running: { unit: string; card: number | null; paths: string[]; command: string }[];
  cards: { card: number; mem_used_mib: number; mem_total_mib: number; util: number }[];
}
