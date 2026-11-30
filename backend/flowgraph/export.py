"""graph.json + meta.json for the web view; per-cell summaries (never across datasets); sharding over a size."""
from __future__ import annotations

import collections
import datetime
import json
import os

from . import experiments as X
from . import model as M
from . import projects

MAX_BYTES = 5 * 2 ** 20


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False, default=str)


def _clean(x):
    """JSON without NaN / inf (the browser's JSON.parse rejects them)"""
    if isinstance(x, float) and (x != x or x in (float("inf"), float("-inf"))):
        return str(x)
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_clean(v) for v in x]
    return x


def cells(d: dict, cfg: dict) -> list[dict]:
    spec = cfg.get("cells") or {}
    models, datasets = spec.get("models") or [], spec.get("datasets") or []
    by_cell = collections.defaultdict(list)
    for n in d["nodes"]:
        p = n["partition"]
        if p.get("model") and p.get("dataset"):
            by_cell[(p["model"], p["dataset"])].append(n)
    notes = (d.get("meta") or {}).get("cell_notes") or {}
    out = []
    for m in models:
        for ds in datasets:
            ns = by_cell.get((m, ds), [])
            counts = collections.Counter(n["kind"] for n in ns)
            reads = [n for n in ns if n["kind"] == "read" and n["metrics"].get("router_value") is not None]
            groups = collections.defaultdict(list)
            for r in reads:
                groups[r.get("group") or r["id"]].append(r)
            latest = None
            if groups:
                gkey = max(groups, key=lambda k: max((r.get("updated") or "") for r in groups[k]))
                rs = sorted(groups[gkey], key=lambda r: (r["partition"].get("seeds") or [0])[0] if r["partition"].get("seeds") else 0)

                def mean(key):
                    xs = [r["metrics"][key] for r in rs if isinstance(r["metrics"].get(key), (int, float))]
                    return round(sum(xs) / len(xs), 4) if xs else None
                latest = {"group": gkey, "reads": len(rs), "labels": [r["label"] for r in rs],
                          "seeds": sorted({s for r in rs for s in (r["partition"].get("seeds") or [])}),
                          "router_value": mean("router_value"), "router_minus_fixed": mean("router_minus_fixed"),
                          "fixed_value": mean("fixed_value"), "insert_share": mean("insert_share"),
                          "per_seed": [{"seed": (r["partition"].get("seeds") or [None])[0],
                                        "router_value": r["metrics"].get("router_value"),
                                        "router_minus_fixed": r["metrics"].get("router_minus_fixed"),
                                        "id": r["id"]} for r in rs],
                          "updated": max((r.get("updated") or "") for r in rs),
                          "machines": sorted({r.get("machine") or "?" for r in rs})}
            out.append({"model": m, "dataset": ds, "counts": dict(sorted(counts.items())),
                        "running": sum(1 for n in ns if n["status"] == "running"),
                        "failed": sum(1 for n in ns if n["status"] == "failed"),
                        "read_groups": len(groups), "latest": latest,
                        "notes": (notes.get(f"{m}|{ds}") or [])[-12:]})
    return out


def document(g: M.Graph, cfg: dict) -> dict:
    d = _clean(g.to_dict())
    d["cells"] = cells(d, cfg)
    d["unclassified"] = [{"id": n["id"], "label": n["label"], "issues": n["issues"], "paths": n["paths"]}
                         for n in d["nodes"] if n["kind"] == "unclassified"]
    d["vocab"] = {"models": list((cfg.get("cells") or {}).get("models") or []),
                  "datasets": list((cfg.get("cells") or {}).get("datasets") or []),
                  "kinds": list(M.NODE_KINDS), "arrow_types": list(M.ARROW_TYPES), "statuses": list(M.STATUSES)}
    ex = _clean(X.group(g, cfg))
    d["experiments"], d["experiment_edges"], d["steps"] = ex["experiments"], ex["edges"], ex["steps"]
    d["project"] = projects.project_of(cfg)
    d["sharded"] = False
    return d


def counts(d: dict) -> dict:
    return {"nodes": len(d["nodes"]), "arrows": len(d["arrows"]), "events": len(d["events"]),
            "unclassified": len(d["unclassified"]),
            "by_kind": dict(sorted(collections.Counter(n["kind"] for n in d["nodes"]).items())),
            "by_status": dict(sorted(collections.Counter(n["status"] for n in d["nodes"]).items())),
            "by_edge_source": dict(sorted(collections.Counter(a["edge_source"] for a in d["arrows"]).items()))}


def validate(d: dict, extra_ids: set | None = None) -> list[str]:
    errs = []
    for k in ("schema", "nodes", "arrows", "events", "cells", "unclassified"):
        if k not in d:
            errs.append(f"missing key {k}")
    if errs:
        return errs
    ids = {n.get("id") for n in d["nodes"]} | (extra_ids or set())
    for n in d["nodes"]:
        if n.get("kind") not in M.NODE_KINDS:
            errs.append(f"node {n.get('id')}: kind {n.get('kind')!r}")
        if n.get("status") not in M.STATUSES:
            errs.append(f"node {n.get('id')}: status {n.get('status')!r}")
        for key in ("id", "label", "partition", "paths", "metrics", "notes", "verdict", "issues"):
            if key not in n:
                errs.append(f"node {n.get('id')}: missing {key}")
    for a in d["arrows"]:
        if a.get("type") not in M.ARROW_TYPES:
            errs.append(f"arrow {a.get('id')}: type {a.get('type')!r}")
        if a.get("edge_source") not in M.EDGE_SOURCES:
            errs.append(f"arrow {a.get('id')}: edge_source {a.get('edge_source')!r}")
        for i in list(a.get("inputs", [])) + list(a.get("outputs", [])):
            if i not in ids:
                errs.append(f"arrow {a.get('id')}: missing node {i}")
    for e in d["events"]:
        if not {"time", "kind", "ref"} <= set(e):
            errs.append(f"event without time / kind / ref: {e}")
    seen: set = set()
    exp_ids = set()
    for x in d.get("experiments") or []:
        exp_ids.add(x.get("id"))
        for m in x.get("members") or []:
            if m in seen:
                errs.append(f"node {m} in two experiments")
            seen.add(m)
            if m not in ids:
                errs.append(f"experiment {x.get('id')}: missing node {m}")
    for x in d.get("experiment_edges") or []:
        if x.get("source") not in exp_ids or x.get("target") not in exp_ids:
            errs.append(f"experiment edge {x.get('id')}: missing experiment")
    in_step: set = set()
    for s in d.get("steps") or []:
        for v in s.get("variants") or []:
            if v not in exp_ids:
                errs.append(f"step {s.get('id')}: missing variant {v}")
            if v in in_step:
                errs.append(f"variant {v} in two steps")
            in_step.add(v)
    # every experiment is a variant of a step, except the unclassified items (not steps of the flow, plan 7.7)
    stepped = {x["id"] for x in d.get("experiments") or [] if x.get("kind") != "unclassified"}
    if d.get("steps") is not None and in_step != stepped:
        errs.append(f"{len(stepped - in_step)} experiments in no step")
    return errs


def write(g: M.Graph, cfg: dict, out_dir: str, sources: dict | None = None, max_bytes: int = MAX_BYTES,
          cards_dir: str | None = None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    d = document(g, cfg)
    errs = validate(d)
    if errs:
        raise ValueError("export does not validate: " + "; ".join(errs[:5]))
    exp_cards = None
    if cards_dir and os.path.isdir(cards_dir):
        from . import datacard
        exp_cards = datacard.experiment_cards(d, cards_dir)
        datacard.step_cards(d, cards_dir)
    text = _dump(d)
    shards = []
    for old in os.listdir(out_dir):                   # shards of an earlier export must not outlive it
        if old.startswith("cell_") and old.endswith(".json"):
            os.remove(os.path.join(out_dir, old))
    if len(text.encode()) > max_bytes:
        cell_of = {}
        for n in d["nodes"]:
            p = n["partition"]
            if p.get("model") and p.get("dataset") and n["kind"] not in ("qset",):
                cell_of[n["id"]] = (p["model"], p["dataset"])
        groups = collections.defaultdict(list)
        for n in d["nodes"]:
            if n["id"] in cell_of:
                groups[cell_of[n["id"]]].append(n)
        keep_nodes = [n for n in d["nodes"] if n["id"] not in cell_of]
        arrows_by_cell = collections.defaultdict(list)
        keep_arrows = []
        for a in d["arrows"]:
            outs = [cell_of.get(o) for o in a["outputs"]]
            c = outs[0] if outs and outs[0] is not None and all(x == outs[0] for x in outs) else None
            (arrows_by_cell[c] if c else keep_arrows).append(a)
        for (m, ds), ns in sorted(groups.items()):
            fname = f"cell_{m}__{ds}.json".replace("/", "_")
            body = {"model": m, "dataset": ds, "nodes": ns, "arrows": arrows_by_cell.get((m, ds), [])}
            with open(os.path.join(out_dir, fname + ".tmp"), "w", encoding="utf-8") as f:
                f.write(_dump(body))
            os.replace(os.path.join(out_dir, fname + ".tmp"), os.path.join(out_dir, fname))
            shards.append({"file": fname, "model": m, "dataset": ds, "nodes": len(ns),
                           "arrows": len(arrows_by_cell.get((m, ds), []))})
        full_counts = counts(d)
        d = dict(d, nodes=keep_nodes, arrows=keep_arrows, sharded=True, shards=shards)
        text = _dump(d)
    else:
        full_counts = counts(d)
    with open(os.path.join(out_dir, "graph.json.tmp"), "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(os.path.join(out_dir, "graph.json.tmp"), os.path.join(out_dir, "graph.json"))
    meta = {"generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sources": sources or {}, "counts": full_counts, "sharded": bool(shards), "shards": shards,
            "bytes": len(text.encode()), "graph_meta": g.meta, "experiment_cards": exp_cards,
            "experiments": len(d.get("experiments") or []), "project": d["project"]}
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as f:
        f.write(json.dumps(_clean(meta), ensure_ascii=False, indent=1, sort_keys=True, default=str))
    return meta


def load(data_dir: str) -> dict:
    """graph.json with its shards merged back"""
    with open(os.path.join(data_dir, "graph.json"), encoding="utf-8") as f:
        d = json.load(f)
    for s in d.get("shards") or []:
        with open(os.path.join(data_dir, s["file"]), encoding="utf-8") as f:
            body = json.load(f)
        d["nodes"] = d["nodes"] + body["nodes"]
        d["arrows"] = d["arrows"] + body["arrows"]
    return d
