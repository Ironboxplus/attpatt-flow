"""Data model: nodes (data and its format), arrows (processing), events (timeline).

Borrowed from W3C PROV: node = Entity, arrow = Activity, arrow.inputs = used, arrow.outputs = wasGeneratedBy.
Identity (fingerprint, as in the scheduler design 2.3, plus the partition):
  arrow id = "a_" + sha256(type, sorted input ids, normalised params, partition)[:16]
  node id produced by an arrow = "n_" + sha256(arrow id, output role)[:16]
  root question set id = "n_" + sha256("qset", partition)[:16]
  nodes without a structural producer (histories, reports, notes) = "n_" + sha256(kind, source, path)[:16]
So the same request gives the same id, and "already exists" is a lookup by id."""
from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

NODE_KINDS = ("qset", "answers", "prefill", "ptail", "screen", "router", "routing", "read", "probe", "report", "note",
              "unclassified")
ARROW_TYPES = ("generate", "prefill", "ptail", "screen", "train_router", "route", "generate_routed", "read", "probe",
               "copy", "unknown")
STATUSES = ("ok", "partial", "failed", "legacy", "foreign", "running")
# structural = read from the file layout or a JSON field; convention = joined by a naming convention (the file does
# not record the link); journal = inferred from an experiment-log entry
EDGE_SOURCES = ("structural", "convention", "journal")
SCHEMA = 1


def h(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def partition(model: str | None = None, dataset: str | None = None, split: str | None = None,
              seeds: list[int] | None = None, qrange: str | None = "all") -> dict:
    """the partition of a node: part of its identity (review item 1)"""
    return {"model": model, "dataset": dataset, "split": split,
            "seeds": sorted({int(s) for s in seeds}) if seeds else [], "range": qrange or "all"}


def qset_id(part: dict) -> str:
    p = dict(part, seeds=[])
    return "n_" + h(["qset", p])


def arrow_id(atype: str, inputs: list[str], params: dict | None = None, part: dict | None = None) -> str:
    return "a_" + h([atype, sorted(inputs), params or {}, part or {}])


def output_id(aid: str, role: str) -> str:
    return "n_" + h([aid, role])


def plain_id(kind: str, source: str, path: str) -> str:
    return "n_" + h([kind, source, path])


@dataclass
class Node:
    id: str
    kind: str
    label: str
    partition: dict = field(default_factory=dict)
    arms: list = field(default_factory=list)
    machine: str | None = None
    paths: list = field(default_factory=list)
    size: int | None = None
    created: str | None = None
    updated: str | None = None
    status: str = "ok"
    metrics: dict = field(default_factory=dict)
    verdict: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    group: str | None = None
    source: str = "adopted"          # adopted (scanned) / foreign (numbers from another machine) / produced
    # the experiment setting read from the node's own files (settings.py): {field: {"value": v, "from": rel path}};
    # a field whose value could not be read has value None.  Model, dataset, seeds, directory and machine are not
    # settings (they are what differs between the members of one experiment).
    setting: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        # every node carries all partition keys (notes / unclassified have none set)
        p = self.partition or {}
        self.partition = partition(p.get("model"), p.get("dataset"), p.get("split"), p.get("seeds"), p.get("range"))

    def validate(self) -> None:
        if self.kind not in NODE_KINDS:
            raise ValueError(f"{self.id}: kind {self.kind!r} not in {NODE_KINDS}")
        if self.status not in STATUSES:
            raise ValueError(f"{self.id}: status {self.status!r} not in {STATUSES}")
        if not self.id.startswith("n_"):
            raise ValueError(f"{self.id}: node ids start with n_")


@dataclass
class Arrow:
    id: str
    type: str
    inputs: list = field(default_factory=list)
    outputs: list = field(default_factory=list)
    script: str | None = None
    params: dict = field(default_factory=dict)
    card: str | None = None
    unit: str | None = None
    start: str | None = None
    end: str | None = None
    rc: int | None = None
    edge_source: str = "structural"
    status: str = "ok"
    script_raw: str | None = None      # the scanner's own (English) text; script holds the Chinese label (labels.py)

    def validate(self) -> None:
        if self.type not in ARROW_TYPES:
            raise ValueError(f"{self.id}: type {self.type!r} not in {ARROW_TYPES}")
        if self.edge_source not in EDGE_SOURCES:
            raise ValueError(f"{self.id}: edge_source {self.edge_source!r} not in {EDGE_SOURCES}")
        if self.status not in STATUSES:
            raise ValueError(f"{self.id}: status {self.status!r} not in {STATUSES}")


def _merge_list(a: list, b: list) -> list:
    out = list(a)
    for x in b:
        if x not in out:
            out.append(x)
    return out


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self.arrows: dict[str, Arrow] = {}
        self.events: list[dict] = []
        self.meta: dict = {}

    def add_node(self, n: Node) -> Node:
        n.validate()
        old = self.nodes.get(n.id)
        if old is None:
            self.nodes[n.id] = n
            return n
        old.paths = _merge_list(old.paths, n.paths)
        old.issues = _merge_list(old.issues, n.issues)
        old.notes = _merge_list(old.notes, n.notes)
        old.verdict = _merge_list(old.verdict, n.verdict)
        for k, v in n.metrics.items():
            old.metrics.setdefault(k, v)
        return old

    def add_arrow(self, a: Arrow) -> Arrow:
        a.validate()
        old = self.arrows.get(a.id)
        if old is None:
            self.arrows[a.id] = a
            return a
        old.inputs = _merge_list(old.inputs, a.inputs)
        old.outputs = _merge_list(old.outputs, a.outputs)
        return old

    def add_event(self, time: str | None, kind: str, ref: str, label: str = "") -> None:
        if time:
            self.events.append({"time": time, "kind": kind, "ref": ref, "label": label})

    def sort_events(self) -> None:
        uniq = {(e["time"], e["kind"], e["ref"]): e for e in self.events}
        self.events = [uniq[k] for k in sorted(uniq)]

    def problems(self) -> list[str]:
        out = []
        for a in self.arrows.values():
            for i in a.inputs + a.outputs:
                if i not in self.nodes:
                    out.append(f"arrow {a.id} ({a.type}) names missing node {i}")
        return out

    def to_dict(self) -> dict:
        self.sort_events()
        return {"schema": SCHEMA,
                "nodes": [dataclasses.asdict(self.nodes[k]) for k in sorted(self.nodes)],
                "arrows": [dataclasses.asdict(self.arrows[k]) for k in sorted(self.arrows)],
                "events": list(self.events), "meta": self.meta}

    @classmethod
    def from_dict(cls, d: dict) -> "Graph":
        g = cls()
        names_n = {f.name for f in dataclasses.fields(Node)}
        names_a = {f.name for f in dataclasses.fields(Arrow)}
        for n in d.get("nodes", []):
            g.add_node(Node(**{k: v for k, v in n.items() if k in names_n}))
        for a in d.get("arrows", []):
            g.add_arrow(Arrow(**{k: v for k, v in a.items() if k in names_a}))
        g.events = list(d.get("events", []))
        g.meta = dict(d.get("meta") or {})
        return g
