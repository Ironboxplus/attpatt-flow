"""One graph = one project.  Data layout (reserved for several projects; one is deployed today):

  <data>/projects.json          [{"id", "name", "path"}], the first one is the default
  <data>/<project>/graph.json   one project's snapshot: graph.json, meta.json, status.json, cell_*.json, cards/

The project comes from the config (`project: {id, name}`; without it: id "default").  Ids of nodes, arrows,
experiments and events are unique within a project only; a reference across projects is written "<project>/<id>"
(selection.py), existing ids and fingerprints are unchanged.

A data directory without projects.json but with a graph.json at its top is the older flat layout: it is read in
place as one project (path "") until migrate_flat() copies it into <data>/<project>/ (the flat files are kept)."""
from __future__ import annotations

import json
import os
import re
import shutil

ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
FILES = ("graph.json", "meta.json", "status.json")


def project_of(cfg: dict) -> dict:
    p = dict(cfg.get("project") or {})
    pid = str(p.get("id") or "default")
    if not ID_RE.fullmatch(pid):
        raise ValueError(f"project id {pid!r}: lower-case letters, digits, '_' and '-' only")
    return {"id": pid, "name": str(p.get("name") or pid)}


def snapshot_dir(data_root: str, cfg: dict) -> str:
    return os.path.join(data_root, project_of(cfg)["id"])


def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def _read_list(data_root: str) -> list[dict] | None:
    p = os.path.join(data_root, "projects.json")
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8") as f:
        lst = json.load(f)
    return [x for x in lst if isinstance(x, dict) and x.get("id")]


def load(data_root: str) -> list[dict]:
    """the projects of a data directory; a flat directory is one project read in place (path "")"""
    lst = _read_list(data_root)
    if lst is not None:
        return lst
    g = os.path.join(data_root, "graph.json")
    if os.path.isfile(g):
        with open(g, encoding="utf-8") as f:
            p = (json.load(f).get("project") or {})
        pid = p.get("id") or "default"
        return [{"id": pid, "name": p.get("name") or pid, "path": ""}]
    return []


def directory(data_root: str, pid: str | None) -> tuple[dict, str] | None:
    """(project, its snapshot directory) for an id; None = the first project; unknown id -> None"""
    lst = load(data_root)
    if not lst:
        return None
    p = lst[0] if not pid else next((x for x in lst if x["id"] == pid), None)
    if p is None:
        return None
    return p, os.path.join(data_root, p["path"]) if p["path"] else data_root


def register(data_root: str, cfg: dict) -> list[dict]:
    """add / rename this config's project in projects.json (order kept, new ones appended)"""
    p = project_of(cfg)
    lst = _read_list(data_root) or []
    for x in lst:
        if x["id"] == p["id"]:
            x.update(name=p["name"], path=p["id"])
            break
    else:
        lst.append({"id": p["id"], "name": p["name"], "path": p["id"]})
    _write_json(os.path.join(data_root, "projects.json"), lst)
    return lst


def migrate_flat(data_root: str, cfg: dict) -> list[str]:
    """copy a flat snapshot (graph.json, meta.json, status.json, cell_*.json, cards/) into <data>/<project>/ and
    register the project; the flat files stay.  Returns the names copied (empty when there was nothing to do)."""
    if _read_list(data_root) is not None or not os.path.isfile(os.path.join(data_root, "graph.json")):
        return []
    dst = snapshot_dir(data_root, cfg)
    tmp = dst + ".migrating"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    names = []
    for name in sorted(os.listdir(data_root)):
        src = os.path.join(data_root, name)
        if name in FILES or (name.startswith("cell_") and name.endswith(".json")):
            shutil.copy2(src, os.path.join(tmp, name))
            names.append(name)
        elif name == "cards" and os.path.isdir(src):
            shutil.copytree(src, os.path.join(tmp, name))
            names.append(name)
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    os.replace(tmp, dst)
    register(data_root, cfg)
    return names
