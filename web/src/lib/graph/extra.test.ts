import { describe, expect, it } from "vitest";
import type { GArrow, GNode, GraphDoc } from "../types";
import { buildView, STAGE } from "./view";
import { ALL_FILTER } from "./filter";
import { buildSearch, search } from "./search";
import { mergeShards, normalizeDoc } from "./data";
import { visibleEdges } from "./edges";
import { lineage } from "./lineage";
import { cellTone, formatPp } from "./cells";
import { focusRange } from "./timeline";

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

function doc(nodes: GNode[], arrows: GArrow[]): GraphDoc {
  return {
    schema: 1, nodes, arrows, events: [], cells: [], unclassified: [],
    vocab: { models: ["m1"], datasets: ["d1"], kinds: [], arrow_types: [], statuses: [] },
  };
}

describe("routed answers", () => {
  it("answers produced from a routing sit between routing and read", () => {
    const d = doc(
      [node("rt", "routing"), node("ra", "answers"), node("x", "read")],
      [arrow("g", ["rt"], ["ra"], { type: "generate_routed" }), arrow("r", ["ra"], ["x"], { type: "read" })],
    );
    const v = buildView(d, { filter: ALL_FILTER, expanded: new Set(), cells: [["m1", "d1"]], scope: "all" });
    const ra = v.nodes.find((n) => n.id === "ra")!;
    expect(ra.stage).toBeGreaterThan(STAGE.routing);
    expect(ra.stage).toBeLessThan(STAGE.read);
  });
});

describe("search", () => {
  const d = doc(
    [
      node("a", "answers", { label: "run_alpha/suite_x", paths: ["runs/run_alpha/suite_x"] }),
      node("b", "read", {
        label: "beta_read", paths: ["reads/beta.read.json"],
        notes: [{ source: "log_a.md:12", time: "2026-01-01T00:00:00Z", title: "beta router read", excerpt: ["x"] }],
      }),
    ],
    [],
  );
  const idx = buildSearch(d);

  it("finds nodes by label and by path", () => {
    expect(search(idx, "alpha", 10).map((r) => r.ref)).toContain("a");
    expect(search(idx, "beta.read", 10).some((r) => r.ref === "b" && r.kind === "path")).toBe(true);
  });

  it("finds journal entries by title and points to the node", () => {
    const r = search(idx, "router read", 10).find((x) => x.kind === "journal");
    expect(r).toBeDefined();
    expect(r!.ref).toBe("b");
    expect(r!.detail).toContain("log_a.md:12");
  });

  it("all words must match, results are limited", () => {
    expect(search(idx, "alpha beta", 10)).toHaveLength(0);
    expect(search(idx, "", 10)).toHaveLength(0);
    expect(search(idx, "a", 1)).toHaveLength(1);
  });
});

describe("shards", () => {
  it("merges shard nodes and arrows into the document without duplicates", () => {
    const base = doc([node("a", "answers")], []);
    const m = mergeShards({ ...base, sharded: true }, [
      { nodes: [node("b", "read"), node("a", "answers")], arrows: [arrow("x", ["a"], ["b"])] },
    ]);
    expect(m.nodes.map((n) => n.id).sort()).toEqual(["a", "b"]);
    expect(m.arrows).toHaveLength(1);
  });
});

describe("normalise", () => {
  it("fills missing partition keys and lists of older snapshots", () => {
    const raw = { ...doc([node("a", "answers")], []) };
    (raw.nodes[0] as unknown as Record<string, unknown>).partition = {};
    delete (raw.nodes[0] as unknown as Record<string, unknown>).notes;
    const d = normalizeDoc(raw);
    expect(d.nodes[0].partition.seeds).toEqual([]);
    expect(d.nodes[0].partition.model).toBeNull();
    expect(d.nodes[0].notes).toEqual([]);
  });
});

describe("visible edges", () => {
  it("cross-lane edges only show on the selected chain", () => {
    const d = doc(
      [node("a", "answers"), node("p", "probe", { partition: { model: null, dataset: null, split: null, seeds: [], range: "all" } }),
       node("b", "prefill")],
      [arrow("x", ["a"], ["p"], { type: "probe" }), arrow("y", ["a"], ["b"], { type: "prefill" })],
    );
    const v = buildView(d, { filter: ALL_FILTER, expanded: new Set(), cells: [["m1", "d1"]], scope: "all" });
    expect(visibleEdges(v.edges, null).map((e) => e.id)).toEqual(["a->b"]);
    const lin = lineage(v.edges, "p");
    expect(visibleEdges(v.edges, lin).map((e) => e.id).sort()).toEqual(["a->b", "a->p"]);
  });
});

describe("timeline focus range", () => {
  it("starts where the bulk of events starts and counts the earlier ones", () => {
    const ev = [
      { time: "2026-01-01T00:00:00Z", kind: "node", ref: "a", label: "a" },
      ...Array.from({ length: 99 }, (_, i) => ({ time: `2026-06-${String(1 + (i % 28)).padStart(2, "0")}T00:00:00Z`, kind: "node", ref: `b${i}`, label: "b" })),
    ];
    const r = focusRange(ev, 0.02);
    expect(r!.range[0] >= "2026-06-01").toBe(true);
    expect(r!.range[1]).toBe("2026-06-28T00:00:00Z");
    expect(r!.before).toBe(1);
    expect(focusRange([], 0.02)).toBeNull();
  });
});

describe("cell matrix", () => {
  it("tone follows the sign of router minus fixed, neutral when missing", () => {
    expect(cellTone(1.2)).toBe("up");
    expect(cellTone(-0.3)).toBe("down");
    expect(cellTone(0.01)).toBe("flat");
    expect(cellTone(null)).toBe("none");
  });

  it("formats signed points with one sign and two decimals", () => {
    expect(formatPp(1.234)).toBe("+1.23");
    expect(formatPp(-0.5)).toBe("−0.50");
    expect(formatPp(0)).toBe("0.00");
    expect(formatPp(null)).toBe("–");
  });
});
