"""Listing of a tree (path, type, size, mtime_ns) to prove a scan changed nothing: take one before and one after,
then compare.  Paths that running jobs write to are expected to change; diff() reports them grouped by their
first two path components so they can be checked against the running units."""
from __future__ import annotations

import collections
import os


def listing(root: str) -> list[str]:
    out = []
    for dp, dn, fn in os.walk(root):
        dn.sort()
        for n in sorted(dn + fn):
            p = os.path.join(dp, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            kind = "d" if n in dn else "f"
            out.append(f"{rel}\t{kind}\t{st.st_size if kind == 'f' else 0}\t{st.st_mtime_ns}")
    return out


def write(root: str, path: str) -> int:
    lines = listing(root)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return len(lines)


def inventory_diff(a: dict, b: dict) -> dict:
    """node-level difference of two inventories (labels of added / removed / changed nodes, arrow counts)"""
    na = {n["id"]: n for n in a["nodes"]}
    nb = {n["id"]: n for n in b["nodes"]}
    changed = [nb[k]["label"] for k in sorted(set(na) & set(nb)) if na[k] != nb[k]]
    return {"nodes": [len(na), len(nb)], "arrows": [len(a["arrows"]), len(b["arrows"])],
            "added": sorted(nb[k]["label"] for k in set(nb) - set(na)),
            "removed": sorted(na[k]["label"] for k in set(na) - set(nb)), "changed": sorted(changed)}


def diff(a_path: str, b_path: str) -> dict:
    def read(p):
        d = {}
        with open(p, encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) == 4:
                    d[parts[0]] = tuple(parts[1:])
        return d
    a, b = read(a_path), read(b_path)
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k] and a[k][0] == "f")
    groups = collections.Counter("/".join(p.split("/")[:2]) for p in added + removed + changed)
    return {"before": len(a), "after": len(b), "added": len(added), "removed": len(removed), "changed": len(changed),
            "by_dir": dict(groups.most_common()), "examples": (added + removed + changed)[:20]}
