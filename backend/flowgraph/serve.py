"""Read-only HTTP server over an exported snapshot (standard library http.server): the API, the data files and,
with a static directory, the web view's static export.

Why the standard library and not FastAPI: a handful of GET endpoints over one in-memory document and files; the
production environment must not get new packages, and a separate venv for this alone is not worth it.

  GET /api/projects          {"projects": [{id, name, path}]} (projects.json; a flat data directory = one project)
  GET /api/graph?model=&dataset=&split=&kind=&since=&until=&q=&machine=   filtered nodes + arrows (+ events)
  GET /api/node/{id}         node, producing arrows, upstream / downstream chains
  GET /api/events?since=&until=
  GET /api/status            running tasks, services and card use (the project's status.json, or status_fn)
  GET /api/meta              meta.json
  GET /api/select?spec=<url-encoded JSON>   selection spec -> manifest (selection.py), read-only
  GET /data/<file>           files of the data directory (projects.json, <project>/graph.json, meta.json,
                             status.json, cards/<id>.json); /data/projects.json is answered for a flat directory too
Every /api/ endpoint except projects / select takes the project as ?project=<id> or as /api/p/<id>/<endpoint>;
without one it answers for the first project of projects.json; an unknown project is a 404.  Projects never mix.
  GET /<anything else>       with static_dir: the file under it (dir -> its index.html, "x" -> "x.html"), else
                             index.html (client-side routes); without static_dir: 404
Paths are resolved below their directory on every request (a "current" symlink switched by deploy takes effect at
once); anything that would leave the directory is a 404.  The snapshot is reloaded when graph.json changes."""
from __future__ import annotations

import json
import mimetypes
import os
import posixpath
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from . import export, projects, query, selection

TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript",
         ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
         ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8",
         ".map": "application/json"}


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


def safe_join(base: str, rel: str) -> str | None:
    """base/rel when rel stays inside base (after unquoting and normalising), else None"""
    rel = urllib.parse.unquote(rel).replace("\\", "/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or any("\x00" in p for p in parts):
        return None
    norm = posixpath.normpath("/" + "/".join(parts)).lstrip("/")
    return os.path.join(base, *norm.split("/")) if norm else base


def make_server(data_dir: str, host: str, port: int = 8765, status_fn: Callable[[], dict] | None = None,
                static_dir: str | None = None) -> ThreadingHTTPServer:
    stores: dict[str, Store] = {}
    stores_lock = threading.Lock()

    def store_for(pdir: str) -> Store:
        with stores_lock:
            if pdir not in stores:
                stores[pdir] = Store(pdir)
            return stores[pdir]

    def default_status(pdir: str) -> dict:
        for p in (os.path.join(pdir, "status.json"), os.path.join(data_dir, "status.json")):
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    return json.load(f)
        return {"running": [], "cards": []}

    def status(pdir: str) -> dict:
        return status_fn() if status_fn else default_status(pdir)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code: int, obj) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_file(self, path: str, cache: str) -> None:
            ext = os.path.splitext(path)[1].lower()
            ctype = TYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
            with open(path, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def api(self, u, qs) -> None:
            path = u.path
            m = re.match(r"/api/p/([^/]+)(/.*)$", path)          # /api/p/<project>/graph == /api/graph?project=
            if m:
                qs = dict(qs, project=urllib.parse.unquote(m.group(1)))
                path = "/api" + m.group(2)
            if path == "/api/projects":
                return self.send(200, {"projects": projects.load(data_dir)})
            if path == "/api/select":
                try:
                    spec = json.loads(qs.get("spec") or "")
                except ValueError:
                    return self.send(400, {"error": "spec: not JSON"})
                errs = selection.validate_spec(spec)
                if errs:
                    return self.send(400, {"error": "; ".join(errs)})
                return self.send(200, selection.resolve(spec, data_dir))
            found = projects.directory(data_dir, qs.get("project"))
            if found is None:
                return self.send(404, {"error": f"no project {qs.get('project') or '(none)'}"})
            _proj, pdir = found
            doc = store_for(pdir).reload()
            u = u._replace(path=path)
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
                return self.send(200, status(pdir))
            if u.path == "/api/meta":
                with open(os.path.join(pdir, "meta.json"), encoding="utf-8") as f:
                    return self.send(200, json.load(f))
            return self.send(404, {"error": "unknown endpoint"})

        def static(self, path: str) -> None:
            if not static_dir:
                return self.send(404, {"error": "unknown path"})
            p = safe_join(static_dir, path)
            if p is None:
                return self.send(404, {"error": "outside the site"})
            cands = [p, os.path.join(p, "index.html"), p + ".html"] if p != static_dir else \
                [os.path.join(static_dir, "index.html")]
            for c in cands:
                if os.path.isfile(c):
                    immutable = "/_next/static/" in path
                    return self.send_file(c, "public, max-age=31536000, immutable" if immutable else "no-cache")
            idx = os.path.join(static_dir, "index.html")
            if os.path.isfile(idx) and "." not in posixpath.basename(path):
                return self.send_file(idx, "no-cache")
            return self.send(404, {"error": f"no file {path}"})

        def do_GET(self):                                  # noqa: N802
            u = urllib.parse.urlparse(self.path)
            qs = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
            try:
                if u.path == "/api" or u.path.startswith("/api/"):
                    return self.api(u, qs)
                if u.path == "/data/projects.json" and not os.path.isfile(os.path.join(data_dir, "projects.json")):
                    return self.send(200, projects.load(data_dir))          # flat layout: one project in place
                if u.path.startswith("/data/"):
                    p = safe_join(data_dir, u.path[len("/data/"):])
                    if p is None or not os.path.isfile(p):
                        return self.send(404, {"error": f"no data file {u.path}"})
                    return self.send_file(p, "no-store")
                return self.static(u.path)
            except Exception as e:                         # noqa: BLE001 (reported to the client)
                return self.send(500, {"error": f"{type(e).__name__}: {e}"})

    return ThreadingHTTPServer((host, port), Handler)
