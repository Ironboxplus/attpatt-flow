"""Merge inventories (output tree of one machine + local checkout), fold duplicate reads, attach the journals."""
from __future__ import annotations

from . import journal, labels
from . import model as M


def _same_read(a: M.Node, b: M.Node) -> bool:
    pa, pb = a.partition, b.partition
    if (pa.get("model"), pa.get("dataset"), pa.get("seeds")) != (pb.get("model"), pb.get("dataset"), pb.get("seeds")):
        return False
    ra, rb = a.metrics.get("router_value"), b.metrics.get("router_value")
    return ra is not None and rb is not None and abs(ra - rb) < 1e-6


def fold_foreign_reads(g: M.Graph) -> dict:
    """a read listed in the local collection whose file is also in the scanned tree with the same value is the same
    read: its path joins the tree node (as "also listed in"), the foreign node goes"""
    by_label: dict[str, list[M.Node]] = {}
    for n in g.nodes.values():
        if n.kind == "read" and n.source != "foreign":
            by_label.setdefault(n.label, []).append(n)
    folded, differ = 0, 0
    for nid in sorted(list(g.nodes)):
        n = g.nodes[nid]
        if n.kind != "read" or n.source != "foreign":
            continue
        cands = by_label.get(n.label, [])
        same = [c for c in cands if _same_read(c, n)]
        if same:
            t = same[0]
            for p in n.paths:
                if p not in t.paths:
                    t.paths.append(p)
            t.metrics.setdefault("listed_on", [])
            if n.machine and n.machine not in t.metrics["listed_on"]:
                t.metrics["listed_on"].append(n.machine)
            del g.nodes[nid]
            g.events = [e for e in g.events if e["ref"] != nid]
            folded += 1
        elif cands:
            n.issues.append("a file of the same name in the tree has another value: " + cands[0].id)
            differ += 1
    return {"folded": folded, "differ": differ}


def build(inventories: list[dict], cfg: dict, journal_paths: list[str]) -> tuple[M.Graph, dict]:
    g = M.Graph()
    meta = {}
    for inv in inventories:
        part = M.Graph.from_dict(inv)
        for n in part.nodes.values():
            g.add_node(n)
        for a in part.arrows.values():
            g.add_arrow(a)
        g.events.extend(part.events)
        meta[part.meta.get("source", f"inventory{len(meta)}")] = part.meta
    labels.label_arrows(g)
    fold = fold_foreign_reads(g)
    jstats = journal.attach(g, journal_paths, cfg)
    g.meta.update({"inventories": meta, "fold": fold, "journal": jstats})
    g.sort_events()
    return g, {"fold": fold, "journal": jstats, "problems": g.problems()}
