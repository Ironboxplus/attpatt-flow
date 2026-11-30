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
  /** the setting read from the node's own files (backend settings.py) */
  setting?: Record<string, { value: unknown; from: string | null; specs?: Record<string, string>; why?: string }>;
}

export interface GArrow {
  id: string;
  type: string;
  inputs: string[];
  outputs: string[];
  script: string | null;
  /** the scanner's own text (English); script is its Chinese label */
  script_raw?: string | null;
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

export interface CoverageRow {
  seeds_ok: number;
  seeds_partial: number;
  seeds_failed: number;
  seeds_running: number;
  seeds: number[];
}

export interface ReadCell {
  router_value: number | null;
  router_minus_fixed: number | null;
  fixed_value: number | null;
  insert_share: number | null;
  seeds: number[];
  n: number;
}

// one card = one experiment across models x datasets x seeds (backend/flowgraph/experiments.py)
export interface Experiment {
  id: string;
  kind: Kind;
  key: string;
  stage: number;
  title: string;
  what: string;
  /** step descriptions of the producing arrows, each member's model / dataset / seed as placeholders */
  scripts?: { text: string; count: number }[];
  members: string[];
  coverage: { cells: Record<string, CoverageRow>; extra: (CoverageRow & { cell: string })[]; missing: string[]; per_cell: boolean };
  done: number;
  total: number;
  status: Status;
  time: { start: string | null; end: string | null };
  machines: string[];
  metrics: { cells: Record<string, ReadCell> };
  issues: string[];
  notes: number;
  attachments: string[];
  attachments_total: number;
  /** the experiment setting (plan 7.4): every field with the file it was read from */
  setting?: SettingRow[];
  /** false = the setting could not be read; the experiment holds this one node only */
  setting_complete?: boolean;
  /** member id -> "重复：…" / "已被替代：…" (same cell + seed counted once) */
  member_marks?: Record<string, string>;
}

/** plan 7.6: a card on the canvas = one step of the method's flow; its variants are the experiments (signatures) */
export interface Step {
  id: string;
  role: string;
  kind: Kind;
  stage: number;
  title: string;
  what: string;
  variants: string[];
  members: string[];
  coverage: Experiment["coverage"];
  done: number;
  total: number;
  counts: { ok: number; running: number; failed: number; partial: number };
  status: Status;
  strategies: number | null;
  seeds: number[];
  time: { start: string | null; end: string | null };
  machines: string[];
  metrics: { cells: Record<string, ReadCell> };
  issues: string[];
  notes: number;
  /** the method family (router / routing / read / probe / screen), without parameters */
  family?: string | null;
  /** the upstream steps (the inputs of the arrows that made the members) */
  up?: string[];
  /** members whose upstream combination was rare (or not recorded), merged into this step: "上游不同" */
  tail_members?: string[];
  /** of those, the members with no recorded upstream at all: "上游未记录" */
  unrecorded_members?: string[];
}

/** cards/step_<id>.json: the step's table, rows by kind, columns = model|dataset cells */
export interface StepCard {
  id: string;
  kind: Kind;
  role: string | null;
  metric: "accuracy" | "router_minus_fixed" | null;
  skipped_arms?: number;
  rows: { key: string; label: string; variants: string[] }[];
  cells: Record<string, Record<string, { value: number | null; seeds: number[]; n: number }>>;
}

export interface SettingRow {
  field: string;
  label: string;
  value: unknown;
  from: string | null;
  in_signature: boolean;
}

export interface ExpEdge {
  id: string;
  source: string;
  target: string;
  types: string[];
  count: number;
  arrows: string[];
  edge_source: EdgeSource;
  label: string;
}

export interface GraphDoc {
  schema: number;
  nodes: GNode[];
  arrows: GArrow[];
  events: GEvent[];
  experiments?: Experiment[];
  experiment_edges?: ExpEdge[];
  steps?: Step[];
  cells: Cell[];
  unclassified: { id: string; label: string; issues: string[]; paths: string[] }[];
  vocab: { models: string[]; datasets: string[]; kinds: Kind[]; arrow_types: string[]; statuses: Status[] };
  meta?: Record<string, unknown>;
  sharded?: boolean;
  shards?: { file: string; model: string; dataset: string; nodes: number; arrows: number }[];
}

// data cards (backend/flowgraph/datacard.py): HF /statistics field names
export interface Histogram { hist: number[]; bin_edges: number[] }
export interface ColumnStats {
  nan_count?: number;
  nan_proportion?: number;
  min?: number | null;
  max?: number | null;
  mean?: number | null;
  median?: number | null;
  std?: number | null;
  histogram?: Histogram | null;
  n_unique?: number;
  frequencies?: Record<string, number>;
}
export interface ColumnInfo {
  column_name: string;
  column_type: "int" | "float" | "bool" | "string_label" | "string_text" | "list" | "class_label" | "datetime";
  column_statistics: ColumnStats;
}
export interface DataCard {
  id: string;
  kind: Kind;
  label: string | null;
  files: { path: string; format: string; rows: number | null; bytes: number; mtime: string }[];
  files_total: number;
  statistics: { num_examples: number; partial: boolean; statistics: ColumnInfo[]; skipped_columns?: string[] } | null;
  sample: Record<string, unknown>[];
  analysis: Record<string, unknown>;
  issues: string[];
}
export interface ExpCard {
  id: string;
  kind: Kind;
  cells: Record<string, Record<string, unknown> & { members: string[]; seeds: number[]; rows: number }>;
  rows: (Record<string, unknown> & { id: string; cell: string; seeds: number[] })[];
}

export interface RunStatus {
  time?: string;
  running: { unit: string; card: number | null; paths: string[]; command: string }[];
  /** this tool's own units and timers: listed, never counted as running tasks */
  services?: { unit: string; type: "service" | "timer" }[];
  cards:{ card: number; mem_used_mib: number; mem_total_mib: number; util: number }[];
}
