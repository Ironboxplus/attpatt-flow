"""Selection spec -> manifest: pick experiment data across projects (read only; for a later skill / MCP / scheduler
request to refer to; the scheduler is not changed).

Spec (JSON):

  {"items": [
     {"project": "<id>", "experiment": "<experiment id>"},          every member of one experiment
     {"project": "<id>", "node": "<node id>"}  or  {"node": "<project>/<node id>"},
     {"project": "<id>", "filter": {"kind": ..., "model": ..., "dataset": ..., "split": ..., "seeds": [...],
                                     "machine": ..., "status": ...}}
  ]}

Every filter field takes a value or a list of values (any of them); "seeds" matches a node that has any of the
given seeds; an empty filter takes every node of the project except reports and notes.

Manifest:

  {"project": <the one project, or null when the items span several>, "projects": [...],
   "items": [{"ref": "<project>/<node id>", "kind", "label", "partition", "arms", "paths", "machine", "status"}],
   "unresolved": [{"item": <the spec item>, "reason": "..."}]}

Items are in spec order without repeats (a node picked twice appears once).  Nothing is dropped silently: a spec
item that names an unknown project / experiment / node, or a filter that matches nothing, is listed in unresolved."""
from __future__ import annotations

from . import export, projects

FILTER_KEYS = ("kind", "model", "dataset", "split", "seeds", "machine", "status")
PARTITION_KEYS = ("model", "dataset", "split")
SKIP_KINDS = ("report", "note")

_VAL = {"anyOf": [{"type": ["string", "integer"]}, {"type": "array", "items": {"type": ["string", "integer"]}}]}
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "flowgraph selection spec",
    "type": "object",
    "required": ["items"],
    "properties": {
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "experiment": {"type": "string"},
                "node": {"type": "string", "description": "node id, or <project>/<node id>"},
                "filter": {"type": "object", "additionalProperties": False,
                           "properties": {k: _VAL for k in FILTER_KEYS}},
            },
            "additionalProperties": False,
        }},
    },
    "additionalProperties": False,
}


def ref(project: str, node_id: str) -> str:
    return f"{project}/{node_id}"


def split_ref(r: str) -> tuple[str | None, str]:
    return tuple(r.split("/", 1)) if "/" in r else (None, r)      # type: ignore[return-value]


def validate_spec(spec) -> list[str]:
    if not isinstance(spec, dict) or not isinstance(spec.get("items"), list):
        return ["spec: an object with an items list"]
    errs = []
    for i, it in enumerate(spec["items"]):
        if not isinstance(it, dict):
            errs.append(f"items[{i}]: not an object")
            continue
        extra = set(it) - {"project", "experiment", "node", "filter"}
        if extra:
            errs.append(f"items[{i}]: unknown field(s) {sorted(extra)}")
        picks = [k for k in ("experiment", "node", "filter") if k in it]
        if len(picks) != 1:
            errs.append(f"items[{i}]: exactly one of experiment / node / filter")
            continue
        proj = it.get("project")
        if picks[0] == "node" and not proj and "/" not in str(it["node"]):
            errs.append(f"items[{i}]: a node needs a project (project field or <project>/<node id>)")
        if picks[0] in ("experiment", "filter") and not proj:
            errs.append(f"items[{i}]: {picks[0]} needs a project")
        if picks[0] == "filter":
            f = it["filter"]
            if not isinstance(f, dict):
                errs.append(f"items[{i}].filter: not an object")
            else:
                bad = set(f) - set(FILTER_KEYS)
                if bad:
                    errs.append(f"items[{i}].filter: unknown key(s) {sorted(bad)} (known: {', '.join(FILTER_KEYS)})")
    return errs


def _as_set(v) -> set:
    return {str(x) for x in (v if isinstance(v, list) else [v])}


def _match(n: dict, f: dict) -> bool:
    if n["kind"] in SKIP_KINDS and "kind" not in f:
        return False
    p = n.get("partition") or {}
    for k, v in f.items():
        if k == "seeds":
            if not _as_set(v) & {str(s) for s in p.get("seeds") or []}:
                return False
        elif k in PARTITION_KEYS:
            if str(p.get(k)) not in _as_set(v):
                return False
        elif str(n.get(k)) not in _as_set(v):
            return False
    return True


def _item(pid: str, n: dict) -> dict:
    return {"ref": ref(pid, n["id"]), "kind": n["kind"], "label": n.get("label"), "partition": n.get("partition") or {},
            "arms": n.get("arms") or [], "paths": n.get("paths") or [], "machine": n.get("machine"),
            "status": n.get("status")}


def resolve(spec: dict, data_root: str) -> dict:
    errs = validate_spec(spec)
    if errs:
        raise ValueError("; ".join(errs))
    docs: dict[str, dict | None] = {}

    def doc_of(pid: str) -> dict | None:
        if pid not in docs:
            found = projects.directory(data_root, pid)
            docs[pid] = export.load(found[1]) if found and found[0]["id"] == pid else None
        return docs[pid]

    items: dict[str, dict] = {}
    unresolved = []
    for it in spec["items"]:
        pid = it.get("project")
        if "node" in it:
            p2, nid = split_ref(str(it["node"]))
            pid = p2 or pid
        d = doc_of(pid)
        if d is None:
            unresolved.append({"item": it, "reason": f"no project {pid}"})
            continue
        nodes = {n["id"]: n for n in d["nodes"]}
        picked: list[dict] = []
        if "node" in it:
            n = nodes.get(nid)
            if n is None:
                unresolved.append({"item": it, "reason": f"no node {nid} in project {pid}"})
                continue
            picked = [n]
        elif "experiment" in it:
            e = next((x for x in d.get("experiments") or [] if x["id"] == it["experiment"]), None)
            if e is None:
                unresolved.append({"item": it, "reason": f"no experiment {it['experiment']} in project {pid}"})
                continue
            picked = [nodes[m] for m in e["members"] if m in nodes]
        else:
            picked = [n for n in d["nodes"] if _match(n, it["filter"])]
            if not picked:
                unresolved.append({"item": it, "reason": "the filter matched nothing"})
                continue
        for n in picked:
            items.setdefault(ref(pid, n["id"]), _item(pid, n))
    pids = list(dict.fromkeys(split_ref(r)[0] for r in items))
    return {"project": pids[0] if len(pids) == 1 else None, "projects": pids, "items": list(items.values()),
            "unresolved": unresolved}
