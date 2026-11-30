// Plan 7.5: the model / dataset filter picks the cells to look at; it never removes or splits a card.
import { describe, expect, it } from "vitest";
import type { Experiment, GArrow, GNode, GraphDoc } from "../types";
import { ALL_FILTER, type Filter } from "./filter";
import { buildXView, type XOptions } from "./xview";
import { elkGraph, layoutKey } from "./xlayout";

const P = (model: string, dataset: string, seeds: number[], split = "train") => ({ model, dataset, split, seeds, range: "all" });

function node(id: string, kind: GNode["kind"], partition: GNode["partition"], over: Partial<GNode> = {}): GNode {
  return {
    id, kind, label: id, arms: [], machine: "box-a", paths: [`root_a/${id}`], size: 0, created: null,
    updated: "2026-01-02T00:00:00Z", status: "ok", metrics: {}, verdict: [], notes: [], issues: [], group: null,
    source: "adopted", partition, ...over,
  };
}

const arrow = (id: string, type: string, inputs: string[], outputs: string[]): GArrow => ({
  id, type, inputs, outputs, script: null, params: {}, card: null, unit: null, start: null, end: null, rc: null,
  edge_source: "structural", status: "ok",
});

const row = (ok: number, running = 0, seeds: number[] = []) => ({ seeds_ok: ok, seeds_partial: 0, seeds_failed: 0, seeds_running: running, seeds });

function exp(id: string, kind: GNode["kind"], stage: number, members: string[], over: Partial<Experiment> = {}): Experiment {
  return {
    id, kind, key: `sig:${kind}:${id}`, stage, title: id, what: "", members,
    coverage: { cells: {}, extra: [], missing: [], per_cell: true }, done: members.length, total: members.length,
    status: "ok", time: { start: "2026-01-01T00:00:00Z", end: null }, machines: [], metrics: { cells: {} }, issues: [],
    notes: 0, attachments: [], attachments_total: 0, ...over,
  };
}

function doc(): GraphDoc {
  const nodes = [
    node("a1", "answers", P("ma", "dsa", [1])),
    node("a2", "answers", P("mb", "dsa", [1]), { status: "running" }),
    node("a3", "answers", P("ma", "dsb", [2])),
    node("p1", "prefill", P("ma", "dsa", [1])),
    node("p2", "prefill", P("mb", "dsa", [1])),
    node("p3", "prefill", P("ma", "dsb", [2])),
    node("r1", "read", P("ma", "dsa", [11], "test")),
    node("rep", "report", P("ma", "dsb", []), { paths: ["root_b/r.json"] }),
  ];
  const arrows = [
    arrow("f1", "prefill", ["a1"], ["p1"]), arrow("f2", "prefill", ["a2"], ["p2"]), arrow("f3", "prefill", ["a3"], ["p3"]),
    arrow("rd", "read", ["p2"], ["r1"]),
  ];
  const experiments = [
    exp("eA", "answers", 1, ["a1", "a2", "a3"], { status: "running", done: 2, total: 3, coverage: { cells: {
      "ma|dsa": row(1, 0, [1]), "mb|dsa": row(0, 1, [1]), "ma|dsb": row(1, 0, [2]) }, extra: [], missing: [], per_cell: true } }),
    exp("eP", "prefill", 2, ["p1", "p2", "p3"], { coverage: { cells: {
      "ma|dsa": row(1, 0, [1]), "mb|dsa": row(1, 0, [1]), "ma|dsb": row(1, 0, [2]) }, extra: [], missing: [], per_cell: true } }),
    exp("eR", "read", 5, ["r1"], { coverage: { cells: { "ma|dsa": row(1, 0, [11]) }, extra: [], missing: [], per_cell: true } }),
  ];
  return {
    schema: 1, nodes, arrows, events: [], experiments, cells: [],
    unclassified: [], vocab: { models: ["ma", "mb"], datasets: ["dsa", "dsb"], kinds: [], arrow_types: [], statuses: [] },
  };
}

const CELLS: [string, string][] = [["ma", "dsa"], ["ma", "dsb"], ["mb", "dsa"], ["mb", "dsb"]];
const opts = (filter: Partial<Filter> = {}, over: Partial<XOptions> = {}): XOptions =>
  ({ filter: { ...ALL_FILTER, ...filter }, expanded: new Set(), showReports: false, scope: "all", cells: CELLS, ...over });
const SELECTIONS: Partial<Filter>[] = [
  {}, { datasets: ["dsa"] }, { datasets: ["dsb"] }, { datasets: ["dsa", "dsb"] }, { models: ["ma"] }, { models: ["mb"] },
  { models: ["ma", "mb"] }, { models: ["mb"], datasets: ["dsb"] },
];

describe("model / dataset filter = which cells, not which cards", () => {
  it("the same card ids under 0 / 1 / 2 / all datasets and 1 / several models", () => {
    const d = doc();
    const ids = (f: Partial<Filter>, over: Partial<XOptions> = {}) => buildXView(d, opts(f, over)).nodes.map((n) => n.id).sort();
    const base = ids({});
    expect(base).toEqual(["eA", "eP", "eR"]);
    for (const f of SELECTIONS) expect(ids(f)).toEqual(base);
    const reports = ids({}, { showReports: true });
    for (const f of SELECTIONS) expect(ids(f, { showReports: true })).toEqual(reports);
    const expanded = ids({}, { expanded: new Set(["eA"]) });
    for (const f of SELECTIONS) expect(ids(f, { expanded: new Set(["eA"]) })).toEqual(expanded);
  });

  it("members, seeds, done / total and status count the picked cells only", () => {
    const d = doc();
    const a = (f: Partial<Filter>) => buildXView(d, opts(f)).nodes.find((n) => n.id === "eA")!;
    expect(a({}).members.map((m) => m.id)).toEqual(["a1", "a2", "a3"]);
    expect([a({}).done, a({}).total]).toEqual([2, 3]);
    const ma = a({ models: ["ma"] });
    expect(ma.members.map((m) => m.id)).toEqual(["a1", "a3"]);
    expect([ma.done, ma.total, ma.status, ma.running]).toEqual([2, 2, "ok", false]);
    expect(ma.seeds).toEqual([1, 2]);
    const mb = a({ models: ["mb"] });
    expect([mb.done, mb.total, mb.status, mb.running]).toEqual([0, 1, "running", true]);
    const dsb = a({ datasets: ["dsb"] });
    expect(dsb.members.map((m) => m.id)).toEqual(["a3"]);
    expect([dsb.done, dsb.total]).toEqual([1, 1]);
  });

  it("a card with no member in the picked cells stays, marked empty", () => {
    const d = doc();
    const v = buildXView(d, opts({ models: ["mb"], datasets: ["dsb"] }));
    for (const n of v.nodes) {
      expect(n.empty).toBe(true);
      expect(n.members).toEqual([]);
      expect([n.done, n.total]).toEqual([0, 0]);
    }
    const r = buildXView(d, opts({ datasets: ["dsb"] })).nodes.find((n) => n.id === "eR")!;
    expect(r.empty).toBe(true);
    expect(buildXView(d, opts()).nodes.every((n) => !n.empty)).toBe(true);
    const m = buildXView(d, opts({ models: ["ma"] }, { expanded: new Set(["eA"]) })).nodes.find((n) => n.id === "a2")!;
    expect(m.empty).toBe(true);
  });

  it("edges stay; their counts take arrows with both ends in the picked cells", () => {
    const d = doc();
    const edge = (f: Partial<Filter>, s: string, t: string) => buildXView(d, opts(f)).edges.find((e) => e.source === s && e.target === t);
    expect(edge({}, "eA", "eP")!.count).toBe(3);
    expect(edge({ models: ["ma"] }, "eA", "eP")!.count).toBe(2);
    expect(edge({ models: ["ma"] }, "eA", "eP")!.label).toBe("预填充 ×2");
    const z = edge({ models: ["ma"] }, "eP", "eR")!;                       // p2 (mb) -> r1 (ma): not both picked
    expect(z.count).toBe(0);
    expect(z.allCount).toBe(1);
    expect(z.arrows).toEqual([]);
    const ids = (f: Partial<Filter>) => buildXView(d, opts(f)).edges.map((e) => e.id).sort();
    for (const f of SELECTIONS) expect(ids(f)).toEqual(ids({}));
  });

  it("the layout input does not change with the cells, so the layout is reused", () => {
    const d = doc();
    const key = (f: Partial<Filter>) => layoutKey(buildXView(d, opts(f)));
    for (const f of SELECTIONS) {
      expect(key(f)).toBe(key({}));
      expect(elkGraph(buildXView(d, opts(f)))).toEqual(elkGraph(buildXView(d, opts())));
    }
    expect(layoutKey(buildXView(d, opts({}, { expanded: new Set(["eA"]) })))).not.toBe(key({}));
  });
});
