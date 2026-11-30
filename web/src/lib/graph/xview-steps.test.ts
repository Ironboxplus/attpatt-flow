// Plan 7.6: the canvas shows one card per step of the flow; a step expands into its variants (setting signatures),
// a variant into its members; the step's table has one column per picked model x dataset.
import { describe, expect, it } from "vitest";
import type { Experiment, GArrow, GNode, GraphDoc, Step, StepCard } from "../types";
import { ALL_FILTER, type Filter } from "./filter";
import { aggTable, buildXView, memberMarks, variantPairs, type XOptions } from "./xview";

const P = (model: string, dataset: string, seeds: number[], split = "train") => ({ model, dataset, split, seeds, range: "all" });

function node(id: string, kind: GNode["kind"], partition: GNode["partition"]): GNode {
  return {
    id, kind, label: id, arms: [], machine: "box-a", paths: [`root_a/${id}`], size: 0, created: null,
    updated: "2026-01-02T00:00:00Z", status: "ok", metrics: {}, verdict: [], notes: [], issues: [], group: null,
    source: "adopted", partition,
  };
}

const arrow = (id: string, type: string, inputs: string[], outputs: string[]): GArrow => ({
  id, type, inputs, outputs, script: null, params: {}, card: null, unit: null, start: null, end: null, rc: null,
  edge_source: "structural", status: "ok",
});

const row = (seeds: number[]) => ({ seeds_ok: seeds.length, seeds_partial: 0, seeds_failed: 0, seeds_running: 0, seeds });

function exp(id: string, kind: GNode["kind"], stage: number, members: string[], cells: Record<string, number[]>): Experiment {
  return {
    id, kind, key: `sig:${kind}:${id}`, stage, title: id, what: "", members,
    coverage: { cells: Object.fromEntries(Object.entries(cells).map(([c, s]) => [c, row(s)])), extra: [], missing: [], per_cell: true },
    done: members.length, total: members.length, status: "ok", time: { start: "2026-01-01T00:00:00Z", end: null },
    machines: [], metrics: { cells: {} }, issues: [], notes: 0, attachments: [], attachments_total: 0,
  };
}

function step(id: string, kind: GNode["kind"], stage: number, variants: Experiment[], up: string[] = []): Step {
  const cells: Record<string, ReturnType<typeof row>> = {};
  for (const e of variants) for (const [c, r] of Object.entries(e.coverage.cells)) cells[c] = row([...(cells[c]?.seeds ?? []), ...r.seeds]);
  const members = variants.flatMap((e) => e.members);
  return {
    id, role: "train", kind, stage, title: `step ${id}`, what: "what it does", variants: variants.map((e) => e.id), members,
    coverage: { cells, extra: [], missing: [], per_cell: true }, done: members.length, total: members.length,
    counts: { ok: members.length, running: 0, failed: 0, partial: 0 }, status: "ok", strategies: null, seeds: [],
    time: { start: "2026-01-01T00:00:00Z", end: null }, machines: [], metrics: { cells: {} }, issues: [], notes: 0,
    family: null, up, tail_members: [],
  };
}

function doc(): GraphDoc {
  const nodes = [
    node("a1", "answers", P("ma", "dsa", [1])), node("a2", "answers", P("mb", "dsa", [1])),
    node("a3", "answers", P("ma", "dsb", [2])),
    node("p1", "prefill", P("ma", "dsa", [1])), node("p3", "prefill", P("ma", "dsb", [2])),
    node("r1", "router", P("ma", "dsa", [1])), node("b1", "probe", P("ma", "dsa", [1])),
  ];
  const arrows = [arrow("f1", "prefill", ["a1"], ["p1"]), arrow("f3", "prefill", ["a3"], ["p3"]),
                  arrow("t1", "train_router", ["p1"], ["r1"]), arrow("b", "probe", ["p1", "p3"], ["b1"])];
  const eA = exp("eA", "answers", 1, ["a1", "a2"], { "ma|dsa": [1], "mb|dsa": [1] });
  const eB = exp("eB", "answers", 1, ["a3"], { "ma|dsb": [2] });
  const eP = exp("eP", "prefill", 2, ["p1", "p3"], { "ma|dsa": [1], "ma|dsb": [2] });
  const eR = exp("eR", "router", 3, ["r1"], { "ma|dsa": [1] });
  const eX = exp("eX", "probe", 3, ["b1"], { "ma|dsa": [1] });
  const steps = [step("sA", "answers", 1, [eA, eB]), step("sP", "prefill", 2, [eP], ["sA"]),
                 step("sR", "router", 3, [eR], ["sP"]), step("sX", "probe", 3, [eX], ["sP"])];
  return {
    schema: 1, nodes, arrows, events: [], experiments: [eA, eB, eP, eR, eX], steps, cells: [],
    unclassified: [], vocab: { models: ["ma", "mb"], datasets: ["dsa", "dsb"], kinds: [], arrow_types: [], statuses: [] },
  };
}

const CELLS: [string, string][] = [["ma", "dsa"], ["ma", "dsb"], ["mb", "dsa"], ["mb", "dsb"]];
const opts = (over: Partial<XOptions> = {}, filter: Partial<Filter> = {}): XOptions =>
  ({ filter: { ...ALL_FILTER, ...filter }, expanded: new Set(), showReports: false, scope: "all", cells: CELLS, ...over });

describe("one card per step", () => {
  it("collapsed: one card per step, numbers over all its variants, edges between steps (a branch stays two edges)", () => {
    const v = buildXView(doc(), opts());
    expect(v.nodes.map((n) => [n.id, n.type])).toEqual([["sA", "step"], ["sP", "step"], ["sR", "step"], ["sX", "step"]]);
    const a = v.nodes.find((n) => n.id === "sA")!;
    expect(a.members.map((m) => m.id)).toEqual(["a1", "a2", "a3"]);
    expect(a.variants).toBe(2);
    expect(a.cells).toBe(3);
    expect(v.edges.map((e) => e.id).sort()).toEqual(["sA->sP", "sP->sR", "sP->sX"]);
    expect(v.edges.find((e) => e.id === "sA->sP")!.count).toBe(2);
  });

  it("expanding a step shows only its variants; expanding a variant shows its members", () => {
    const v = buildXView(doc(), opts({ expanded: new Set(["sA"]) }));
    expect(v.nodes.map((n) => [n.id, n.type])).toEqual([["eA", "exp"], ["eB", "exp"], ["sP", "step"], ["sR", "step"], ["sX", "step"]]);
    expect(v.nodes.find((n) => n.id === "eA")!.step?.id).toBe("sA");
    expect(v.edges.map((e) => e.id).sort()).toEqual(["eA->sP", "eB->sP", "sP->sR", "sP->sX"]);
    const m = buildXView(doc(), opts({ expanded: new Set(["sA", "eA"]) }));
    expect(m.nodes.map((n) => n.id)).toEqual(["a1", "a2", "eB", "sP", "sR", "sX"]);
    // a variant id without its step expanded changes nothing
    expect(buildXView(doc(), opts({ expanded: new Set(["eA"]) })).nodes.map((n) => n.id)).toEqual(["sA", "sP", "sR", "sX"]);
  });

  it("the model / dataset filter keeps the step cards", () => {
    const all = buildXView(doc(), opts()).nodes.map((n) => n.id);
    const mb = buildXView(doc(), opts({}, { models: ["mb"] }));
    expect(mb.nodes.map((n) => n.id)).toEqual(all);
    expect(mb.nodes.filter((n) => n.empty).map((n) => n.id)).toEqual(["sP", "sR", "sX"]);
    expect(mb.nodes.find((n) => n.id === "sA")!.members.map((m) => m.id)).toEqual(["a2"]);
  });
});

describe("members and edges of a step", () => {
  it("member marks: trial run, repeat, replaced, unread setting, copied from another machine", () => {
    const d = doc();
    const n = (over: Partial<GNode>) => ({ ...d.nodes[0], ...over });
    const e = { ...d.experiments![0], member_marks: { a1: "重复：同一格子和种子已有 x", a2: "已被替代：失败，同一格子和种子用 y" } };
    expect(memberMarks(n({ partition: P("ma", "dsa", [1]) }), e)).toEqual(["重复"]);
    expect(memberMarks(n({ id: "a2", partition: { ...P("ma", "dsa", [1]), range: "first50" } }), e)).toEqual(["试跑", "已被替代"]);
    expect(memberMarks(n({ id: "z", partition: { ...P("ma", "dsa", [1]), range: "first200" } }), e)).toEqual([]);
    expect(memberMarks(n({ id: "z", paths: ["root_smoke_1/ma/x.jsonl"] }), e)).toEqual(["试跑"]);
    expect(memberMarks(n({ id: "z", source: "foreign" }), { ...e, setting_complete: false })).toEqual(["设置未读到", "从别的机器拷来"]);
  });

  it("an edge lists the variant pairs it connects", () => {
    const d = doc();
    const v = buildXView(d, opts());
    const pairs = variantPairs(d, v, v.edges.find((e) => e.id === "sA->sP")!);
    expect(pairs).toEqual([{ source: "eA", target: "eP", count: 1 }, { source: "eB", target: "eP", count: 1 }]);
  });
});

describe("step table", () => {
  const card: StepCard = {
    id: "sA", kind: "answers", role: "train", metric: "accuracy",
    rows: [{ key: "BaselineStrategy", label: "不插入", variants: ["eA", "eB"] }, { key: "recipe:pad", label: "pad", variants: ["eA"] },
           { key: "recipe:eot", label: "eot", variants: ["eB"] }],
    cells: {
      BaselineStrategy: { "ma|dsa": { value: 0.5, seeds: [1, 2], n: 2 }, "ma|dsb": { value: 0.25, seeds: [2], n: 1 } },
      "recipe:pad": { "ma|dsa": { value: 0.75, seeds: [1], n: 1 } },
      "recipe:eot": { "ma|dsb": { value: 0.4, seeds: [2], n: 1 } },
    },
  };

  it("columns = picked models x datasets; rows in the backend's order; empty cells null", () => {
    const t = aggTable(card, ["ma", "mb"], ["dsa", "dsb"]);
    expect(t.columns).toEqual(["ma|dsa", "ma|dsb", "mb|dsa", "mb|dsb"]);
    expect(t.rows.map((r) => r.label)).toEqual(["不插入", "pad", "eot"]);
    expect(t.rows[0].cells).toEqual([{ value: 0.5, seeds: 2, n: 2 }, { value: 0.25, seeds: 1, n: 1 }, null, null]);
  });

  it("a row with no value in the picked cells is left out", () => {
    const t = aggTable(card, ["ma"], ["dsa"]);
    expect(t.columns).toEqual(["ma|dsa"]);
    expect(t.rows.map((r) => r.label)).toEqual(["不插入", "pad"]);
  });
});
