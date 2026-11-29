import { describe, expect, it } from "vitest";
import type { GArrow, GNode, GraphDoc } from "../types";
import { buildXView } from "./xview";
import { matchesFilter, nodeTime, type Filter, ALL_FILTER } from "./filter";
import { bins, eventRange, visibleAt } from "./timeline";
import { lineage } from "./lineage";
import { divergingColor, KIND_ORDER } from "./palette";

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

function doc(): GraphDoc {
  const nodes = [
    node("q", "qset", { partition: { model: "m1", dataset: "d1", split: "train", seeds: [], range: "all" } }),
    node("a3", "answers", { group: "gA", partition: { model: "m1", dataset: "d1", split: "train", seeds: [3], range: "all" }, updated: "2026-01-03T00:00:00Z" }),
    node("a4", "answers", { group: "gA", status: "running", partition: { model: "m1", dataset: "d1", split: "train", seeds: [4], range: "all" }, updated: "2026-01-05T00:00:00Z" }),
    node("p3", "prefill", { group: "gP", partition: { model: "m1", dataset: "d1", split: "train", seeds: [3], range: "all" } }),
    node("p4", "prefill", { group: "gP", partition: { model: "m1", dataset: "d1", split: "train", seeds: [4], range: "all" } }),
    node("r", "router", { group: "gR" }),
    node("x11", "read", { group: "gX", metrics: { router_value: 2 }, partition: { model: "m1", dataset: "d1", split: "test", seeds: [11], range: "all" } }),
    node("x12", "read", { group: "gX", metrics: { router_value: -1 }, partition: { model: "m1", dataset: "d1", split: "test", seeds: [12], range: "all" } }),
    node("o", "answers", { partition: { model: "m2", dataset: "d9", split: "train", seeds: [], range: "all" } }),
    node("rep", "report", { partition: { model: null, dataset: null, split: null, seeds: [], range: "all" } }),
  ];
  const arrows = [
    arrow("g3", ["q"], ["a3"]), arrow("g4", ["q"], ["a4"], { status: "running" }),
    arrow("f3", ["a3"], ["p3"], { type: "prefill" }), arrow("f4", ["a4"], ["p4"], { type: "prefill" }),
    arrow("t", ["p3", "p4"], ["r"], { type: "train_router" }),
    arrow("rd11", ["r"], ["x11"], { type: "read", edge_source: "convention" }),
    arrow("rd12", ["r"], ["x12"], { type: "read" }),
  ];
  return {
    schema: 1, nodes, arrows, events: [
      { time: "2026-01-01T00:00:00Z", kind: "journal", ref: "log:1", label: "a" },
      { time: "2026-01-03T00:00:00Z", kind: "node", ref: "a3", label: "a3" },
      { time: "2026-01-05T12:00:00Z", kind: "node", ref: "a4", label: "a4" },
    ],
    cells: [], unclassified: [], vocab: { models: ["m1"], datasets: ["d1"], kinds: [], arrow_types: [], statuses: [] },
  };
}

describe("filter", () => {
  it("matches by model, dataset, split, kind and machine", () => {
    const f: Filter = { ...ALL_FILTER, models: ["m1"], splits: ["test"], kinds: ["read"] };
    expect(matchesFilter(node("x", "read", { partition: { model: "m1", dataset: "d1", split: "test", seeds: [], range: "all" } }), f)).toBe(true);
    expect(matchesFilter(node("x", "answers", { partition: { model: "m1", dataset: "d1", split: "test", seeds: [], range: "all" } }), f)).toBe(false);
    expect(matchesFilter(node("x", "read"), f)).toBe(false);
    expect(matchesFilter(node("x", "read", { machine: "box-b", partition: { model: "m1", dataset: "d1", split: "test", seeds: [], range: "all" } }), { ...f, machines: ["box-a"] })).toBe(false);
  });

  it("time window uses the node time", () => {
    const n = node("x", "answers", { updated: "2026-01-05T00:00:00Z" });
    expect(nodeTime(n)).toBe("2026-01-05T00:00:00Z");
    expect(matchesFilter(n, { ...ALL_FILTER, since: "2026-01-06T00:00:00Z" })).toBe(false);
    expect(matchesFilter(n, { ...ALL_FILTER, until: "2026-01-04T00:00:00Z" })).toBe(false);
    expect(matchesFilter(n, { ...ALL_FILTER, since: "2026-01-01T00:00:00Z", until: "2026-01-06T00:00:00Z" })).toBe(true);
  });
});

describe("timeline", () => {
  it("bins events per day and kind, range spans all events", () => {
    const d = doc();
    const r = eventRange(d.events);
    expect(r).toEqual(["2026-01-01T00:00:00Z", "2026-01-05T12:00:00Z"]);
    const b = bins(d.events, r, 5);
    expect(b).toHaveLength(5);
    expect(b.reduce((s, x) => s + x.total, 0)).toBe(3);
    expect(b[0].journal).toBe(1);
  });

  it("replay cursor reveals nodes up to the time", () => {
    const d = doc();
    const shown = visibleAt(d.nodes, "2026-01-04T00:00:00Z");
    expect(shown.has("a3")).toBe(true);
    expect(shown.has("a4")).toBe(false);
  });
});

describe("lineage and palette", () => {
  it("upstream and downstream of a node in the view", () => {
    const d = doc();
    const one = (id: string, kind: GNode["kind"]) => ({ id: `e_${id}`, kind, key: id, stage: 1, title: id, what: "", members: [id],
      coverage: { cells: {}, extra: [], missing: [], per_cell: false }, done: 1, total: 1, status: "ok" as const,
      time: { start: null, end: null }, machines: [], metrics: { cells: {} }, issues: [], notes: 0, attachments: [], attachments_total: 0 });
    d.experiments = [one("q", "qset"), { ...one("a3", "answers"), members: ["a3", "a4"] }, { ...one("p3", "prefill"), members: ["p3", "p4"] },
      one("r", "router"), { ...one("x11", "read"), members: ["x11", "x12"] }];
    const v = buildXView(d, { filter: ALL_FILTER, expanded: new Set(), showReports: false, cells: [["m1", "d1"]], scope: "all" });
    const l = lineage(v.edges, "e_r");
    expect([...l.up].sort()).toEqual(["e_a3", "e_p3", "e_q"]);
    expect([...l.down]).toEqual(["e_x11"]);
  });

  it("kind order is fixed and diverging colours have a neutral midpoint", () => {
    expect(KIND_ORDER[0]).toBe("qset");
    expect(new Set(KIND_ORDER).size).toBe(KIND_ORDER.length);
    expect(divergingColor(0, "light")).toBe(divergingColor(0.0001, "light"));
    expect(divergingColor(3, "light")).not.toBe(divergingColor(-3, "light"));
  });
});
