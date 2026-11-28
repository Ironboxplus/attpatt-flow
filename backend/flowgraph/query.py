"""Graph queries on an exported document: condition filters (review item 4) and lineage."""
from __future__ import annotations

import collections


def _match(n: dict, model, dataset, split, kinds, since, until, q, machine) -> bool:
    p = n.get("partition") or {}
    if model and p.get("model") != model:
        return False
    if dataset and p.get("dataset") != dataset:
        return False
    if split and p.get("split") != split:
        return False
    if kinds and n.get("kind") not in kinds:
        return False
    if machine and n.get("machine") != machine:
        return False
    t = n.get("updated") or n.get("created") or ""
    if since and (not t or t < since):
        return False
    if until and (not t or t > until):
        return False
    if q:
        ql = q.lower()
        hay = [n.get("label", "")] + list(n.get("paths") or []) + [x.get("title", "") for x in n.get("notes") or []]
        if not any(ql in str(h).lower() for h in hay):
            return False
    return True


def filter_graph(d: dict, model=None, dataset=None, split=None, kind=None, since=None, until=None, q=None,
                 machine=None) -> dict:
    kinds = set(kind.split(",")) if isinstance(kind, str) and kind else (set(kind) if kind else None)
    nodes = [n for n in d["nodes"] if _match(n, model, dataset, split, kinds, since, until, q, machine)]
    ids = {n["id"] for n in nodes}
    arrows = []
    for a in d["arrows"]:
        outs = [o for o in a["outputs"] if o in ids]
        ins = [i for i in a["inputs"] if i in ids]
        if outs:
            arrows.append(dict(a, inputs=ins, outputs=outs))
    evs = [e for e in d.get("events", []) if e.get("ref") in ids or e.get("kind") == "journal"]
    return {"nodes": nodes, "arrows": arrows, "events": evs, "count": len(nodes)}


def lineage(d: dict, nid: str) -> dict:
    nodes = {n["id"]: n for n in d["nodes"]}
    producers = collections.defaultdict(list)
    consumers = collections.defaultdict(list)
    for a in d["arrows"]:
        for o in a["outputs"]:
            producers[o].append(a)
        for i in a["inputs"]:
            consumers[i].append(a)

    def walk(start, step):
        seen, order, stack, arrows = {start}, [], [start], {}
        while stack:
            cur = stack.pop()
            for a in step(cur):
                arrows[a["id"]] = a
                nxt = a["inputs"] if step is up else a["outputs"]
                for x in nxt:
                    if x not in seen:
                        seen.add(x)
                        order.append(x)
                        stack.append(x)
        return order, arrows

    def up(x):
        return producers.get(x, [])

    def down(x):
        return consumers.get(x, [])

    u, ua = walk(nid, up)
    dn, da = walk(nid, down)
    return {"node": nodes.get(nid), "producer": producers.get(nid, []),
            "upstream": [nodes[x] for x in u if x in nodes], "downstream": [nodes[x] for x in dn if x in nodes],
            "arrows": sorted({**ua, **da}.values(), key=lambda a: a["id"])}
