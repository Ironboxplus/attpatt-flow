"""Command line: python -m flowgraph <command>

  inventory --source out|local --root DIR [--config C] --out INV.json [--count-rows]
  build --inputs INV.json ... [--journal J.md ...] [--config C] --catalog CAT.sqlite
  export OUT_DIR --catalog CAT.sqlite [--config C] [--max-bytes N]
  serve --data DIR [--host H] [--port P]
  status --out-root DIR --out STATUS.json
  snapshot ROOT --out LISTING.txt ;  snapdiff A.txt B.txt ;  invdiff INV_A.json INV_B.json
  sync [--status] [--skip-remote] [--config C]      (local machine; needs config.local.yaml)
  plan REQUEST.md --dry-run --root OUT [--config C] [--json PLAN.json] [--count-rows]   (scheduler, read-only)"""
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


def _plan(a) -> int:
    """plan REQUEST --dry-run: inventory (read-only) + host view (read-only) -> plan, printed.  Nothing else exists
    in this step: without --dry-run the command refuses."""
    from .sched import hosts, planner, report, request
    if not a.dry_run:
        print("plan: only --dry-run is implemented in this step (submit comes after the dry-run is checked)",
              file=sys.stderr)
        return 2
    cfg = config.load(a.config)
    req = request.load(a.request, cfg, now=a.now)
    if a.host_json:
        with open(a.host_json, encoding="utf-8") as f:
            h = json.load(f)
        host = hosts.HostView(units=h["units"], procs=h["procs"], gpu_mem={int(k): v for k, v in h["gpu_mem"].items()},
                              locked=set(h.get("locked") or []), claims=set(h.get("claims") or []),
                              box_cap=h.get("box_cap"), box_held=h.get("box_held", 0))
    else:
        host = hosts.HostView.collect(cfg)
    root = request.attpatt_root(cfg)
    ad = attpatt.load(root, cfg.get("test_names"))
    g = scan_out.inventory(a.root, cfg, adapter=ad, proc_cmdlines=host.procs, count_rows=a.count_rows,
                           check_prefill=planner.prefill_rels(req, cfg))
    p = planner.plan_generate(req, g, host, cfg, a.root)
    sys.stdout.write(report.dry_run_text(p))
    if a.json:
        _write_json(a.json, json.loads(report.dry_run_json(p)))
    return 0 if not req.problems else 3


def _prefill_check(a) -> int:
    """prefill-check REQUEST: the rows-vs-answers validator on every existing prefill directory of the request's
    runs, in every prefill base (read only), one line per directory"""
    from .sched import planner, report, request
    cfg = config.load(a.config)
    req = request.load(a.request, cfg, now=a.now)
    rows = planner.check_request(req, cfg, a.root)
    sys.stdout.write(report.prefill_check_text(rows))
    if a.json:
        _write_json(a.json, {"request": req.path, "dirs": rows})
    return 0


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
    p = sub.add_parser("plan")
    p.add_argument("request")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--config")
    p.add_argument("--root", required=True, help="output root of the experiment machine (read-only)")
    p.add_argument("--json", help="also write the plan as JSON here (outside the output root)")
    p.add_argument("--host-json", help="host view from a file instead of the live machine (tests)")
    p.add_argument("--now", help="'YYYY-MM-DD HH:MM' UTC instead of the clock (tests)")
    p.add_argument("--count-rows", action="store_true", help="read census row counts (parquet footers)")
    p = sub.add_parser("prefill-check")
    p.add_argument("request")
    p.add_argument("--config")
    p.add_argument("--root", required=True, help="output root of the experiment machine (read-only)")
    p.add_argument("--json", help="also write the list as JSON here (outside the output root)")
    p.add_argument("--now", help="'YYYY-MM-DD HH:MM' UTC instead of the clock (tests)")
    a = ap.parse_args(argv)

    if a.cmd == "plan":
        return _plan(a)
    if a.cmd == "prefill-check":
        return _prefill_check(a)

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
