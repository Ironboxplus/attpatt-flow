import { describe, expect, it } from "vitest";
import type { GArrow, GNode, GraphDoc } from "../types";
import { buildView, laneOf, nodeTime, STAGE } from "./view";
import { matchesFilter, type Filter, ALL_FILTER } from "./filter";
import { bins, eventRange, visibleAt } from "./timeline";
import { elkInput, partitionOf, placeLanes } from "./layout";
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

describe("view: seed stacks and edges", () => {
  it("stacks nodes of one group into one card with members", () => {
    const v = buildView(doc(), { filter: ALL_FILTER, expanded: new Set(), cells: [["m1", "d1"]], scope: "all" });
    const ids = v.nodes.map((n) => n.id).sort();
    expect(ids).toContain("stack:gA");
    expect(ids).not.toContain("a3");
    const s = v.nodes.find((n) => n.id === "stack:gA")!;
    expect(s.members.map((m) => m.id)).toEqual(["a3", "a4"]);
    expect(s.status).toBe("running");
    const x = v.nodes.find((n) => n.id === "stack:gX")!;
    expect(x.value).toBeCloseTo(0.5);
  });

  it("aggregates edges between stacks once, weakest source wins", () => {
    const v = buildView(doc(), { filter: ALL_FILTER, expanded: new Set(), cells: [["m1", "d1"]], scope: "all" });
    const e = v.edges.filter((e) => e.source === "r" && e.target === "stack:gX");
    expect(e).toHaveLength(1);
    expect(e[0].edgeSource).toBe("convention");
    expect(e[0].count).toBe(2);
    expect(v.edges.find((e) => e.source === "q" && e.target === "stack:gA")!.running).toBe(true);
    expect(v.edges.some((e) => e.source === e.target)).toBe(false);
  });

  it("expanding a stack shows its members", () => {
    const v = buildView(doc(), { filter: ALL_FILTER, expanded: new Set(["stack:gA"]), cells: [["m1", "d1"]], scope: "all" });
    const ids = v.nodes.map((n) => n.id);
    expect(ids).toContain("a3");
    expect(ids).toContain("a4");
    expect(v.edges.some((e) => e.source === "a3" && e.target === "stack:gP")).toBe(true);
  });

  it("cell scope keeps only nodes of the listed cells", () => {
    const v = buildView(doc(), { filter: ALL_FILTER, expanded: new Set(), cells: [["m1", "d1"]], scope: "cells" });
    expect(v.nodes.some((n) => n.id === "o")).toBe(false);
    expect(v.nodes.some((n) => n.id === "rep")).toBe(false);
  });

  it("lanes: cell lanes, other-dataset lanes and a lane without a cell", () => {
    const cells: [string, string][] = [["m1", "d1"]];
    expect(laneOf(node("z", "answers"), cells)).toBe("m1|d1");
    expect(laneOf(node("z", "answers", { partition: { model: "m2", dataset: "d9", split: "train", seeds: [], range: "all" } }), cells)).toBe("m2|*");
    expect(laneOf(node("z", "report", { partition: { model: null, dataset: null, split: null, seeds: [], range: "all" } }), cells)).toBe("*");
  });

  it("stage columns follow the data flow", () => {
    expect(STAGE.qset).toBeLessThan(STAGE.answers);
    expect(STAGE.answers).toBeLessThan(STAGE.prefill);
    expect(STAGE.prefill).toBeLessThan(STAGE.router);
    expect(STAGE.router).toBeLessThan(STAGE.routing);
    expect(STAGE.routing).toBeLessThan(STAGE.read);
  });
});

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

describe("layout input", () => {
  it("one ELK graph per lane with stage partitions", () => {
    const v = buildView(doc(), { filter: ALL_FILTER, expanded: new Set(), cells: [["m1", "d1"]], scope: "all" });
    const lanes = elkInput(v);
    const lane = lanes.find((l) => l.id === "m1|d1")!;
    expect(lane.children.length).toBeGreaterThan(0);
    const part = lane.children.find((c) => c.id === "stack:gA")!.layoutOptions!["elk.partitioning.partition"];
    expect(part).toBe(String(partitionOf(STAGE.answers)));
    expect(lane.edges.every((e) => lane.children.some((c) => c.id === e.sources[0]))).toBe(true);
  });

  it("lanes are stacked without overlap and columns are shared across lanes", () => {
    const placed = placeLanes([
      { id: "a", height: 100, nodes: [{ id: "n1", stage: 1, y: 10 }] },
      { id: "b", height: 50, nodes: [{ id: "n2", stage: 1, y: 0 }] },
    ], { colWidth: 300, gap: 40, header: 30 });
    expect(placed.lanes[1].y).toBeGreaterThanOrEqual(placed.lanes[0].y + placed.lanes[0].height + 40);
    expect(placed.positions.n1.x).toBe(placed.positions.n2.x);
  });

  it("a half stage gets its own full column, cards never overlap horizontally", () => {
    const placed = placeLanes([
      { id: "a", height: 100, nodes: [{ id: "r", stage: 4, y: 0 }, { id: "ra", stage: 4.5, y: 0 }, { id: "x", stage: 5, y: 0 }] },
    ], { colWidth: 300, gap: 40, header: 30 });
    expect(placed.positions.ra.x - placed.positions.r.x).toBe(300);
    expect(placed.positions.x.x - placed.positions.ra.x).toBe(300);
  });
});

describe("lineage and palette", () => {
  it("upstream and downstream of a node in the view", () => {
    const v = buildView(doc(), { filter: ALL_FILTER, expanded: new Set(), cells: [["m1", "d1"]], scope: "all" });
    const l = lineage(v.edges, "r");
    expect([...l.up].sort()).toEqual(["q", "stack:gA", "stack:gP"]);
    expect([...l.down]).toEqual(["stack:gX"]);
  });

  it("kind order is fixed and diverging colours have a neutral midpoint", () => {
    expect(KIND_ORDER[0]).toBe("qset");
    expect(new Set(KIND_ORDER).size).toBe(KIND_ORDER.length);
    expect(divergingColor(0, "light")).toBe(divergingColor(0.0001, "light"));
    expect(divergingColor(3, "light")).not.toBe(divergingColor(-3, "light"));
  });
});
