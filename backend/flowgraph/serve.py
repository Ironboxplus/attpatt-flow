"""Read-only HTTP API over an exported snapshot (standard library http.server).

Why the standard library and not FastAPI: four GET endpoints over one in-memory document; the production
environment must not get new packages, and a separate venv for this alone is not worth it.

  GET /api/graph?model=&dataset=&split=&kind=&since=&until=&q=&machine=   filtered nodes + arrows (+ events)
  GET /api/node/{id}         node, producing arrows, upstream / downstream chains
  GET /api/events?since=&until=
  GET /api/status            running arrows / units and card use (status.json next to the snapshot, or status_fn)
The snapshot is reloaded when graph.json changes on disk."""
from __future__ import annotations

import json
import os
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from . import export, query


class Store:
    def __init__(self, data_dir: str):
        self.dir = data_dir
        self.lock = threading.Lock()
        self.mtime = None
        self.doc: dict = {}
        self.reload()

    def reload(self) -> dict:
        p = os.path.join(self.dir, "graph.json")
        m = os.path.getmtime(p)
        with self.lock:
            if m != self.mtime:
                self.doc = export.load(self.dir)
                self.mtime = m
            return self.doc


def make_server(data_dir: str, host: str = "127.0.0.1", port: int = 8765,
                status_fn: Callable[[], dict] | None = None) -> ThreadingHTTPServer:
    store = Store(data_dir)

    def default_status() -> dict:
        p = os.path.join(data_dir, "status.json")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        return {"running": [], "cards": []}

    status = status_fn or default_status

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code: int, obj) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):                                  # noqa: N802
            u = urllib.parse.urlparse(self.path)
            qs = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
            try:
                doc = store.reload()
                if u.path == "/api/graph":
                    keys = ("model", "dataset", "split", "kind", "since", "until", "q", "machine")
                    r = query.filter_graph(doc, **{k: qs.get(k) or None for k in keys})
                    r["cells"] = doc.get("cells", [])
                    return self.send(200, r)
                if u.path.startswith("/api/node/"):
                    nid = urllib.parse.unquote(u.path[len("/api/node/"):])
                    lin = query.lineage(doc, nid)
                    if lin["node"] is None:
                        return self.send(404, {"error": f"no node {nid}"})
                    return self.send(200, lin)
                if u.path == "/api/events":
                    ev = [e for e in doc.get("events", [])
                          if (not qs.get("since") or e["time"] >= qs["since"])
                          and (not qs.get("until") or e["time"] <= qs["until"])]
                    return self.send(200, {"events": ev})
                if u.path == "/api/status":
                    return self.send(200, status())
                if u.path == "/api/meta":
                    p = os.path.join(data_dir, "meta.json")
                    with open(p, encoding="utf-8") as f:
                        return self.send(200, json.load(f))
                return self.send(404, {"error": "unknown endpoint"})
            except Exception as e:                         # noqa: BLE001 (reported to the client)
                return self.send(500, {"error": f"{type(e).__name__}: {e}"})

    return ThreadingHTTPServer((host, port), Handler)
