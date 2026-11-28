"""Command line: python -m flowgraph <command>

  inventory --source out|local --root DIR [--config C] --out INV.json [--count-rows]
  build --inputs INV.json ... [--journal J.md ...] [--config C] --catalog CAT.sqlite
  export OUT_DIR --catalog CAT.sqlite [--config C] [--max-bytes N]
  serve --data DIR [--host H] [--port P]
  status --out-root DIR --out STATUS.json
  snapshot ROOT --out LISTING.txt ;  snapdiff A.txt B.txt ;  invdiff INV_A.json INV_B.json
  sync [--status] [--skip-remote] [--config C]      (local machine; needs config.local.yaml)"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import attpatt, build, catalog, config, export, scan_local, scan_out, serve, snapshot, status, sync


def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, sort_keys=True, indent=0, default=str)
    os.replace(path + ".tmp", path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="flowgraph", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("inventory")
    p.add_argument("--source", choices=("out", "local"), required=True)
    p.add_argument("--root", required=True)
    p.add_argument("--config")
    p.add_argument("--out", required=True)
    p.add_argument("--count-rows", action="store_true")
    p = sub.add_parser("build")
    p.add_argument("--inputs", nargs="+", required=True)
    p.add_argument("--journal", nargs="*", default=[])
    p.add_argument("--config")
    p.add_argument("--catalog", required=True)
    p = sub.add_parser("export")
    p.add_argument("out_dir")
    p.add_argument("--catalog", required=True)
    p.add_argument("--config")
    p.add_argument("--max-bytes", type=int, default=export.MAX_BYTES)
    p = sub.add_parser("serve")
    p.add_argument("--data", required=True)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p = sub.add_parser("status")
    p.add_argument("--out-root", required=True)
    p.add_argument("--out", required=True)
    p = sub.add_parser("snapshot")
    p.add_argument("root")
    p.add_argument("--out", required=True)
    p = sub.add_parser("snapdiff")
    p.add_argument("a")
    p.add_argument("b")
    p = sub.add_parser("invdiff")
    p.add_argument("a")
    p.add_argument("b")
    p = sub.add_parser("sync")
    p.add_argument("--status", action="store_true")
    p.add_argument("--skip-remote", action="store_true")
    p.add_argument("--config")
    p.add_argument("--data")
    a = ap.parse_args(argv)

    if a.cmd == "inventory":
        cfg = config.load(a.config)
        t0 = time.time()
        if a.source == "out":
            ad = attpatt.load(os.environ.get("ATTPATT_ROOT"), cfg.get("test_names"))
            g = scan_out.inventory(a.root, cfg, adapter=ad, count_rows=a.count_rows)
        else:
            g = scan_local.inventory(a.root, cfg)
        d = g.to_dict()
        _write_json(a.out, d)
        kinds = {}
        for n in d["nodes"]:
            kinds[n["kind"]] = kinds.get(n["kind"], 0) + 1
        print(json.dumps({"nodes": len(d["nodes"]), "arrows": len(d["arrows"]), "events": len(d["events"]),
                          "by_kind": dict(sorted(kinds.items())), "seconds": round(time.time() - t0, 1),
                          "adapter": d["meta"].get("adapter")}, ensure_ascii=False))
        return 0
    if a.cmd == "build":
        cfg = config.load(a.config)
        invs = []
        for p in a.inputs:
            with open(p, encoding="utf-8") as f:
                invs.append(json.load(f))
        g, stats = build.build(invs, cfg, a.journal)
        catalog.save(a.catalog, g, meta={"journal": stats["journal"]})
        print(json.dumps({"nodes": len(g.nodes), "arrows": len(g.arrows), "journal": stats["journal"],
                          "problems": len(stats["problems"])}, ensure_ascii=False))
        return 0
    if a.cmd == "export":
        cfg = config.load(a.config)
        g, _m = catalog.load(a.catalog)
        meta = export.write(g, cfg, a.out_dir, sources={"catalog": os.path.basename(a.catalog)}, max_bytes=a.max_bytes)
        print(json.dumps(meta["counts"], ensure_ascii=False))
        return 0
    if a.cmd == "serve":
        srv = serve.make_server(a.data, a.host, a.port)
        print(f"serving {a.data} on http://{a.host}:{srv.server_address[1]}/api/graph")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    if a.cmd == "status":
        _write_json(a.out, status.collect(a.out_root))
        return 0
    if a.cmd == "snapshot":
        print(snapshot.write(a.root, a.out))
        return 0
    if a.cmd == "snapdiff":
        print(json.dumps(snapshot.diff(a.a, a.b), ensure_ascii=False, indent=1))
        return 0
    if a.cmd == "invdiff":
        with open(a.a, encoding="utf-8") as fa, open(a.b, encoding="utf-8") as fb:
            print(json.dumps(snapshot.inventory_diff(json.load(fa), json.load(fb)), ensure_ascii=False, indent=1))
        return 0
    if a.cmd == "sync":
        path = a.config or config.find()
        if not path:
            print("no config.local.yaml (copy config.example.yaml and fill it in)", file=sys.stderr)
            return 2
        sync.run(config.load(path), a.data, status_only=a.status, skip_remote=a.skip_remote)
        return 0
    return 1
