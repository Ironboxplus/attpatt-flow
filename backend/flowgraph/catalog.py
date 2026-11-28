"""sqlite catalog of one built graph (nodes, arrows, events, meta).  save() replaces the whole content in one
transaction; the scheduler (P4) adds its own tables next to these."""
from __future__ import annotations

import json
import sqlite3

from . import model as M

SCHEMA = """
create table if not exists nodes (id text primary key, kind text not null, status text not null, model text,
                                  dataset text, split text, body text not null);
create table if not exists arrows (id text primary key, type text not null, edge_source text not null, body text not null);
create table if not exists edges (arrow text not null, node text not null, role text not null);
create table if not exists events (seq integer primary key, time text not null, kind text not null, ref text not null,
                                   label text);
create table if not exists meta (key text primary key, value text not null);
create index if not exists nodes_cell on nodes (model, dataset);
create index if not exists edges_node on edges (node);
"""


def save(path: str, g: M.Graph, meta: dict | None = None) -> None:
    con = sqlite3.connect(path)
    try:
        con.executescript(SCHEMA)
        with con:
            for t in ("nodes", "arrows", "edges", "events", "meta"):
                con.execute(f"delete from {t}")
            d = g.to_dict()
            for n in d["nodes"]:
                p = n["partition"]
                con.execute("insert into nodes values (?,?,?,?,?,?,?)",
                            (n["id"], n["kind"], n["status"], p.get("model"), p.get("dataset"), p.get("split"),
                             json.dumps(n, ensure_ascii=False, sort_keys=True)))
            for a in d["arrows"]:
                con.execute("insert into arrows values (?,?,?,?)",
                            (a["id"], a["type"], a["edge_source"], json.dumps(a, ensure_ascii=False, sort_keys=True)))
                con.executemany("insert into edges values (?,?,?)",
                                [(a["id"], i, "in") for i in a["inputs"]] + [(a["id"], o, "out") for o in a["outputs"]])
            con.executemany("insert into events (time, kind, ref, label) values (?,?,?,?)",
                            [(e["time"], e["kind"], e["ref"], e.get("label", "")) for e in d["events"]])
            con.execute("insert into meta values (?,?)", ("graph_meta", json.dumps(d.get("meta") or {}, sort_keys=True)))
            con.execute("insert into meta values (?,?)", ("meta", json.dumps(meta or {}, sort_keys=True)))
    finally:
        con.close()


def load(path: str) -> tuple[M.Graph, dict]:
    con = sqlite3.connect(path)
    try:
        nodes = [json.loads(r[0]) for r in con.execute("select body from nodes order by id")]
        arrows = [json.loads(r[0]) for r in con.execute("select body from arrows order by id")]
        events = [{"time": t, "kind": k, "ref": r, "label": lab or ""}
                  for t, k, r, lab in con.execute("select time, kind, ref, label from events order by seq")]
        m = dict(con.execute("select key, value from meta").fetchall())
    finally:
        con.close()
    g = M.Graph.from_dict({"nodes": nodes, "arrows": arrows, "events": events,
                           "meta": json.loads(m.get("graph_meta", "{}"))})
    return g, json.loads(m.get("meta", "{}"))


