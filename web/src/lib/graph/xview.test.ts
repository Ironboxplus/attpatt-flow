import { describe, expect, it } from "vitest";
import type { Experiment, GArrow, GNode, GraphDoc } from "../types";
import { ALL_FILTER } from "./filter";
import { buildXView, cellState, edgeLabel, gridOf, type XOptions } from "./xview";
import { elkGraph, NODE_SIZE, placement } from "./xlayout";
import { canvasFlags, createFlowStore, nodeFlags, edgeFlags } from "./store";

function node(id: string, kind: GNode["kind"], over: Partial<GNode> = {}): GNode {
  return {
    id, kind, label: id, arms: [], machine: "box-a", paths: [id], size: 0, created: null,
    updated: "2026-01-02T00:00:00Z", status: "ok", metrics: {}, verdict: [], notes: [], issues: [], group: null,
    source: "adopted",
    ...over,
    partition: { model: "m1", dataset: "d1", split: "train", seeds: [], range: "all", ...(over.partition ?? {}) },
  };
}

function arrow(id: string, inputs: string[], outputs: string[], over: Partial<GArrow> = {}): GArrow {
  return {
    id, type: "generate", inputs, outputs, script: null, params: {}, card: null, unit: null, start: null, end: null,
    rc: null, edge_source: "structural", status: "ok", ...over,
  };
}

function exp(id: string, kind: GNode["kind"], members: string[], over: Partial<Experiment> = {}): Experiment {
  return {
    id, kind, key: `${kind}:${id}`, stage: { answers: 1, prefill: 2, read: 5, router: 3, routing: 4 }[kind as string] ?? 6,
    title: id, what: "", members,
    coverage: { cells: {}, extra: [], missing: [], per_cell: true }, done: members.length, total: members.length,
    status: "ok", time: { start: null, end: null }, machines: [], metrics: { cells: {} }, issues: [], notes: 0,
    attachments: [], attachments_total: 0, ...over,
  };
}

const P = (model: string, dataset: string, split: string, seeds: number[]) => ({ model, dataset, split, seeds, range: "all" });

function doc(): GraphDoc {
  const nodes = [
    node("a3", "answers", { partition: P("m1", "d1", "train", [3]), updated: "2026-01-03T00:00:00Z" }),
    node("a4", "answers", { partition: P("m2", "d1", "train", [4]), status: "running", updated: "2026-01-05T00:00:00Z" }),
    node("p3", "prefill", { partition: P("m1", "d1", "train", [3]) }),
    node("p4", "prefill", { partition: P("m2", "d1", "train", [4]) }),
    node("x11", "read", { partition: P("m1", "d1", "test", [11]), metrics: { router_value: 2 } }),
    node("x12", "read", { partition: P("m1", "d1", "test", [12]), metrics: { router_value: -1 } }),
    node("o", "answers", { partition: P("m9", "d9", "train", []) }),
    node("rep1", "report", { paths: ["root_a/r1.json"], partition: P("", "", "", []) }),
    node("rep2", "report", { paths: ["root_a/r2.json"], partition: P("", "", "", []) }),
    node("note", "note", { paths: ["root_b/x.log"], partition: P("", "", "", []) }),
  ];
  const arrows = [
    arrow("f3", ["a3"], ["p3"], { type: "prefill" }), arrow("f4", ["a4"], ["p4"], { type: "prefill" }),
    arrow("rd", ["p3", "p4"], ["x11", "x12"], { type: "read", edge_source: "convention" }),
  ];
  const experiments = [
    exp("eA", "answers", ["a3", "a4"], { coverage: { cells: {
      "m1|d1": { seeds_ok: 1, seeds_partial: 0, seeds_failed: 0, seeds_running: 0, seeds: [3] },
      "m2|d1": { seeds_ok: 0, seeds_partial: 0, seeds_failed: 0, seeds_running: 1, seeds: [4] } }, extra: [], missing: ["m1|d2"], per_cell: true },
      status: "running", done: 1, total: 2, time: { start: "2026-01-03T00:00:00Z", end: "2026-01-05T00:00:00Z" } }),
    exp("eP", "prefill", ["p3", "p4"]),
    exp("eX", "read", ["x11", "x12"], { metrics: { cells: { "m1|d1": { router_value: 0.5, router_minus_fixed: 0.2, fixed_value: null, insert_share: null, seeds: [11, 12], n: 2 } } } }),
    exp("eO", "answers", ["o"], { coverage: { cells: {}, extra: [{ cell: "m9|d9", seeds_ok: 1, seeds_partial: 0, seeds_failed: 0, seeds_running: 0, seeds: [] }], missing: [], per_cell: true } }),
  ];
  return {
    schema: 1, nodes, arrows, events: [], experiments, cells: [],
    unclassified: [], vocab: { models: ["m1", "m2"], datasets: ["d1", "d2"], kinds: [], arrow_types: [], statuses: [] },
  };
}

const CELLS: [string, string][] = [["m1", "d1"], ["m1", "d2"], ["m2", "d1"], ["m2", "d2"]];
const opts = (over: Partial<XOptions> = {}): XOptions =>
  ({ filter: ALL_FILTER, expanded: new Set(), showReports: false, scope: "all", cells: CELLS, ...over });

describe("experiment view", () => {
  it("one card per experiment; edges between experiments aggregated with a label", () => {
    const v = buildXView(doc(), opts());
    expect(v.nodes.map((n) => n.id).sort()).toEqual(["eA", "eO", "eP", "eX"]);
    const a = v.nodes.find((n) => n.id === "eA")!;
    expect(a.members.map((m) => m.id)).toEqual(["a3", "a4"]);
    expect(a.running).toBe(true);
    const e = v.edges.find((x) => x.source === "eA" && x.target === "eP")!;
    expect(e.count).toBe(2);
    expect(e.label).toBe("预填充 ×2");
    const r = v.edges.find((x) => x.source === "eP" && x.target === "eX")!;
    expect(r.count).toBe(1);
    expect(r.edgeSource).toBe("convention");
    expect(r.arrows).toEqual(["rd"]);
  });

  it("double-click expands an experiment into its members and collapses it again", () => {
    const d = doc();
    const v = buildXView(d, opts({ expanded: new Set(["eA"]) }));
    const ids = v.nodes.map((n) => n.id).sort();
    expect(ids).toEqual(["a3", "a4", "eO", "eP", "eX"]);
    const m = v.nodes.find((n) => n.id === "a3")!;
    expect(m.type).toBe("member");
    expect(m.exp?.id).toBe("eA");
    expect(m.stage).toBe(1);
    expect(v.edges.filter((x) => x.target === "eP").map((x) => x.source).sort()).toEqual(["a3", "a4"]);
    expect(v.edges.every((x) => x.label === "预填充 ×1" || x.target !== "eP")).toBe(true);
    const back = buildXView(d, opts());
    expect(back.nodes.find((n) => n.id === "eA")?.type).toBe("exp");
  });

  it("reports are off the canvas by default, grouped by run root when shown", () => {
    expect(buildXView(doc(), opts()).nodes.some((n) => n.type === "reports")).toBe(false);
    const v = buildXView(doc(), opts({ showReports: true }));
    const reps = v.nodes.filter((n) => n.type === "reports");
    expect(reps.map((n) => n.id).sort()).toEqual(["rep:root_a", "rep:root_b"]);
    expect(reps.find((n) => n.id === "rep:root_a")!.members.length).toBe(2);
  });

  it("filters keep an experiment when any member matches; cell scope drops experiments outside the cells", () => {
    // a split filter drops cards; a model filter only picks cells (plan 7.5: xview-cells.test.ts)
    const f = { ...ALL_FILTER, splits: ["test"] };
    const v = buildXView(doc(), opts({ filter: f }));
    expect(v.nodes.map((n) => n.id).sort()).toEqual(["eX"]);
    const m = buildXView(doc(), opts({ filter: { ...ALL_FILTER, models: ["m2"] } }));
    expect(m.nodes.map((n) => n.id).sort()).toEqual(["eA", "eO", "eP", "eX"]);
    expect(m.nodes.filter((n) => n.empty).map((n) => n.id).sort()).toEqual(["eO", "eX"]);
    const c = buildXView(doc(), opts({ scope: "cells" }));
    expect(c.nodes.map((n) => n.id)).not.toContain("eO");
    const k = buildXView(doc(), opts({ filter: { ...ALL_FILTER, kinds: ["read"] } }));
    expect(k.nodes.map((n) => n.id)).toEqual(["eX"]);
  });

  it("card grid: state per cell from the coverage, read values per cell (no mean across cells)", () => {
    expect(cellState(undefined)).toBe("none");
    expect(cellState({ seeds_ok: 3, seeds_partial: 0, seeds_failed: 0, seeds_running: 0, seeds: [] })).toBe("done");
    expect(cellState({ seeds_ok: 3, seeds_partial: 1, seeds_failed: 0, seeds_running: 0, seeds: [] })).toBe("partial");
    expect(cellState({ seeds_ok: 0, seeds_partial: 0, seeds_failed: 0, seeds_running: 2, seeds: [] })).toBe("running");
    expect(cellState({ seeds_ok: 2, seeds_partial: 1, seeds_failed: 1, seeds_running: 1, seeds: [] })).toBe("failed");
    const d = doc();
    const g = gridOf(d.experiments![0], ["m1", "m2"], ["d1", "d2"]);
    expect(g.map((c) => `${c.model}|${c.dataset}:${c.state}`)).toEqual(["m1|d1:done", "m1|d2:none", "m2|d1:running", "m2|d2:none"]);
    const x = gridOf(d.experiments![2], ["m1", "m2"], ["d1", "d2"]);
    expect(x[0].value).toBe(0.5);
    expect(x[1].value).toBeNull();
  });

  it("edge label: verb and count per arrow type, most frequent first", () => {
    expect(edgeLabel({ prefill: 61 })).toBe("预填充 ×61");
    expect(edgeLabel({ copy: 1, read: 3 })).toBe("读数 ×3 · 复制 ×1");
    expect(edgeLabel({ mystery: 2 })).toBe("mystery ×2");
  });
});

describe("layout input", () => {
  it("one global graph, stage partitions, children ordered by stage then time", () => {
    const v = buildXView(doc(), opts());
    const g = elkGraph(v);
    // eO and eA are both answers (stage 1); eO has no time, eA started 2026-01-03: timed cards first
    expect(g.children.map((c) => c.id)).toEqual(["eA", "eO", "eP", "eX"]);
    const stages = g.children.map((c) => v.nodes.find((n) => n.id === c.id)!.stage);
    expect([...stages].sort((a, b) => a - b)).toEqual(stages);
    expect(g.children[0].width).toBe(NODE_SIZE.exp.w);
    expect(g.children.find((c) => c.id === "eX")!.layoutOptions!["elk.partitioning.partition"]).toBe("10");
    expect(g.edges.length).toBe(v.edges.length);
    expect(g.layoutOptions["elk.layered.considerModelOrder.strategy"]).toBe("NODES_AND_EDGES");
  });
});

describe("placement", () => {
  it("a tall layer is wrapped into sub-columns in ELK's order, later layers move right, nothing overlaps", () => {
    const d = doc();
    const many = Array.from({ length: 7 }, (_, i) => exp(`a${i}`, "answers", ["o"]));
    d.experiments = [...many, exp("eP", "prefill", ["p3"])];
    const v = buildXView({ ...d, arrows: [] }, opts());
    const r = {
      width: 1000, height: 1000,
      children: [...many.map((e, i) => ({ id: e.id, x: 0, y: i * 130 })), { id: "eP", x: 372, y: 0 }],
    };
    const p = placement(v, r, 40, 3);
    const xs = many.map((e) => p.positions[e.id].x);
    expect(new Set(xs).size).toBe(3);                        // 7 cards, 3 per sub-column
    expect(p.positions.a0.y).toBeLessThan(p.positions.a1.y);
    expect(p.positions.a3.x).toBeGreaterThan(p.positions.a2.x);
    expect(p.positions.eP.x).toBeGreaterThan(Math.max(...xs) + NODE_SIZE.exp.w);
    const boxes = Object.entries(p.positions).map(([id, q]) => ({ id, ...q, w: NODE_SIZE.exp.w, h: NODE_SIZE.exp.h }));
    for (const a of boxes) for (const b of boxes) {
      if (a.id >= b.id) continue;
      const overlap = a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
      expect(overlap, `${a.id} ${b.id}`).toBe(false);
    }
    expect(p.columns.map((c) => c.stage)).toEqual([1, 2]);
  });
});

describe("selection store", () => {
  it("a selection change only changes the flags of the cards whose state changes", () => {
    const store = createFlowStore();
    const ids = ["a", "b", "c", "d", "e"];
    const snap = () => ids.map((id) => JSON.stringify(nodeFlags(store.getState(), id)));
    const before = snap();
    store.getState().select("b", { up: new Set(["a"]), down: new Set(["c"]), edges: new Set(["a->b", "b->c"]) });
    const mid = snap();
    // the selected card and its chain change; the others fade through one canvas attribute, not their own flags
    expect(ids.filter((_, i) => mid[i] !== before[i])).toEqual(["a", "b", "c"]);
    expect(canvasFlags(store.getState())).toEqual({ sel: true, hl: false });
    store.getState().select("c", { up: new Set(["a", "b"]), down: new Set(), edges: new Set(["a->b", "b->c"]) });
    const after = snap();
    // a stays on the chain, d and e stay off it: only b and c re-render
    expect(ids.filter((_, i) => after[i] !== mid[i])).toEqual(["b", "c"]);
    expect(edgeFlags(store.getState(), "a->b")).toEqual(edgeFlags(store.getState(), "b->c"));
    store.getState().select(null);
    expect(snap()).toEqual(before);
    expect(canvasFlags(store.getState())).toEqual({ sel: false, hl: false });
  });

  it("replay and cell highlight are separate flags", () => {
    const store = createFlowStore();
    store.getState().setFuture(new Set(["a"]));
    expect(nodeFlags(store.getState(), "a").future).toBe(false);
    expect(nodeFlags(store.getState(), "b").future).toBe(true);
    store.getState().setHighlight(new Set(["b"]));
    expect(nodeFlags(store.getState(), "a").lit).toBe(false);
    expect(nodeFlags(store.getState(), "b").lit).toBe(true);
    expect(canvasFlags(store.getState())).toEqual({ sel: false, hl: true });
  });
});
