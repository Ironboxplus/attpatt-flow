"""Command line: python -m flowgraph <command>

  inventory --source out|local --root DIR [--config C] --out INV.json [--count-rows]
  build --inputs INV.json ... [--journal J.md ...] [--config C] --catalog CAT.sqlite
  export OUT_DIR --catalog CAT.sqlite [--config C] [--max-bytes N] [--cards DIR]
  serve --data DIR --host H [--port P] [--static DIR]
  datacard --inventory INV.json --root OUT --out CARDS [--cache C] [--workers N] [--limit N]   (read-only on OUT)
  refresh --config C --data DIR          (remote machine: inventory + cards + export; the refresh timer runs it)
  deploy --artifact web-out.tgz --sha SHA --sha256 HEX [--install-code] ;  deploy --timers ;  deploy --print
  status --out-root DIR --out STATUS.json [--config C]   (running = experiment tasks; this tool's units = services)
  projects --data DIR [--migrate --config C]   (list; copy a flat data directory into DIR/<project>/, originals kept)
  select --spec SPEC.json --data DIR ;  select --schema       (selection spec -> manifest, read-only)
  snapshot ROOT --out LISTING.txt ;  snapdiff A.txt B.txt ;  invdiff INV_A.json INV_B.json
  sync [--status] [--skip-remote] [--no-cards] [--deploy] [--config C]   (local machine; needs config.local.yaml)
  plan REQUEST.md --dry-run --root OUT [--config C] [--json PLAN.json] [--count-rows]   (scheduler, read-only)
  prefill-check REQUEST.md --root OUT [--config C] [--json J]                           (read-only)
  submit REQUEST.md --root OUT [--config C] ;  run [--once] [--allow-gpu 0|1] --root OUT [--config C]
  status [--config C] ;  retry ARROW --reason R [--config C] ;  cancel REQUEST_ID [--stop] [--config C]"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import attpatt, build, catalog, config, export, projects, scan_local, scan_out, serve, snapshot, status, sync


def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, sort_keys=True, indent=0, default=str)
    os.replace(path + ".tmp", path)


def _host(host_json: str | None, cfg: dict):
    """the live host view, or one from a file (tests)"""
    from .sched import hosts
    if not host_json:
        return hosts.HostView.collect(cfg)
    with open(host_json, encoding="utf-8") as f:
        h = json.load(f)
    return hosts.HostView(units=h["units"], procs=h["procs"], gpu_mem={int(k): v for k, v in h["gpu_mem"].items()},
                          locked=set(h.get("locked") or []), claims=set(h.get("claims") or []),
                          box_cap=h.get("box_cap"), box_held=h.get("box_held", 0))


def _sched(a) -> int:
    """submit / run / status (scheduler) / retry / cancel"""
    from .sched import runner
    cfg = config.load(a.config)
    try:
        if a.cmd == "submit":
            r = runner.submit(a.request, cfg, a.root, _host(a.host_json, cfg), req_now=a.now)
            print(f"submitted {r['request']}: {r['new']} new arrows, {r['existing']} already in the catalog")
        elif a.cmd == "run":
            runner.run(cfg, a.root, lambda: _host(a.host_json, cfg), allow_gpu=a.allow_gpu == "1",
                       interval=a.interval, once=a.once, max_dispatch=a.max_dispatch)
        elif a.cmd == "status" and a.brief:
            print(runner.brief(cfg))
        elif a.cmd == "status":
            s = runner.status(cfg, _host(a.host_json, cfg) if not a.no_host else None)
            print(json.dumps(s, ensure_ascii=False, indent=1, default=str))
        elif a.cmd == "retry":
            runner.retry(cfg, a.arrow, a.reason)
            print(f"{a.arrow} planned again")
        elif a.cmd == "cancel":
            runner.cancel(cfg, a.request_id, stop=a.stop)
            print(f"{a.request_id} cancelled")
    except runner.Refused as e:
        print(f"{a.cmd}: refused: {e}", file=sys.stderr)
        return 2
    return 0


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
    host = _host(a.host_json, cfg)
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
    p.add_argument("--cards", help="cards directory: also write the experiment cards (exp_<id>.json) there")
    p = sub.add_parser("serve")
    p.add_argument("--data", required=True)
    p.add_argument("--host", required=True, help="the one address to listen on (no default: never all interfaces)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--static", help="static export of the web view (index.html fallback)")
    p = sub.add_parser("datacard", help="data cards of the nodes of an inventory (read-only on the output tree)")
    p.add_argument("--inventory", required=True)
    p.add_argument("--root", required=True, help="output root the inventory was taken of (read-only)")
    p.add_argument("--out", required=True, help="cards directory")
    p.add_argument("--cache", help="sqlite cache (path, size, mtime) -> card")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--timeout", type=float, default=60.0, help="seconds per file")
    p.add_argument("--limit", type=int, help="only this many nodes, spread over the kinds (trial runs)")
    p.add_argument("--no-check", action="store_true", help="skip the prefill rows-vs-answers validator")
    p = sub.add_parser("refresh", help="remote machine: inventory + data cards + export into a data directory")
    p.add_argument("--config", required=True)
    p.add_argument("--data", required=True)
    p.add_argument("--workers", type=int, default=16)
    p = sub.add_parser("deploy", help="local machine: switch the remote web view to a built static export")
    p.add_argument("--artifact", help="web-out.tgz from the CI run")
    p.add_argument("--sha", help="commit the artifact was built from")
    p.add_argument("--sha256", help="sha256 of the artifact as recorded by the CI run")
    p.add_argument("--config")
    p.add_argument("--install-code", action="store_true", help="also install this package into deploy.code")
    p.add_argument("--timers", action="store_true", help="(re)start the refresh and status timers instead")
    p.add_argument("--print", action="store_true", help="print the unit / timer commands, run nothing")
    p = sub.add_parser("status", help="with --out-root/--out: output status JSON; else the scheduler's status")
    p.add_argument("--out-root")
    p.add_argument("--out")
    p.add_argument("--config")
    p.add_argument("--host-json")
    p.add_argument("--no-host", action="store_true", help="scheduler status without reading the machine")
    p.add_argument("--brief", action="store_true", help="one line: counts, running arrows + cards, last IDLE, failures")
    p = sub.add_parser("projects", help="projects of a data directory; --migrate copies a flat one into <project>/")
    p.add_argument("--data", required=True)
    p.add_argument("--migrate", action="store_true")
    p.add_argument("--register", action="store_true", help="add / rename the config's project in projects.json")
    p.add_argument("--config")
    p = sub.add_parser("select", help="selection spec -> manifest of nodes across projects (read-only)")
    p.add_argument("--spec")
    p.add_argument("--data")
    p.add_argument("--schema", action="store_true", help="print the JSON schema of a spec")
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
    p.add_argument("--no-cards", action="store_true", help="skip the remote data cards")
    p.add_argument("--deploy", action="store_true", help="also upload the snapshot and the local inputs to deploy.data")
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
    p = sub.add_parser("submit")
    p.add_argument("request")
    p.add_argument("--config")
    p.add_argument("--root", required=True)
    p.add_argument("--host-json")
    p.add_argument("--now", help="'YYYY-MM-DD HH:MM' UTC for the request's written time check (tests)")
    p = sub.add_parser("run")
    p.add_argument("--config")
    p.add_argument("--root", required=True)
    p.add_argument("--host-json")
    p.add_argument("--once", action="store_true")
    p.add_argument("--allow-gpu", choices=("0", "1"), default="0")
    p.add_argument("--interval", type=float, default=20.0)
    p.add_argument("--max-dispatch", type=int, help="at most this many arrows started per round (the GPU smoke: 1)")
    p = sub.add_parser("retry")
    p.add_argument("arrow")
    p.add_argument("--reason", required=True)
    p.add_argument("--config")
    p = sub.add_parser("cancel")
    p.add_argument("request_id")
    p.add_argument("--stop", action="store_true", help="also stop the request's running units (by unit name)")
    p.add_argument("--config")
    a = ap.parse_args(argv)

    if a.cmd == "plan":
        return _plan(a)
    if a.cmd == "prefill-check":
        return _prefill_check(a)
    if a.cmd in ("submit", "run", "retry", "cancel") or (a.cmd == "status" and not a.out_root):
        return _sched(a)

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
        meta = export.write(g, cfg, a.out_dir, sources={"catalog": os.path.basename(a.catalog)}, max_bytes=a.max_bytes,
                            cards_dir=a.cards)
        print(json.dumps(meta["counts"], ensure_ascii=False))
        return 0
    if a.cmd == "datacard":
        from . import datacard
        with open(a.inventory, encoding="utf-8") as f:
            doc = json.load(f)
        datacard.run(doc, a.root, a.out, cache=a.cache, workers=a.workers, timeout_s=a.timeout, limit=a.limit,
                     check_prefill=not a.no_check, log=print)
        return 0
    if a.cmd == "refresh":
        from . import refresh
        print(json.dumps(refresh.run(config.load(a.config), a.data, workers=a.workers), ensure_ascii=False))
        return 0
    if a.cmd == "deploy":
        return _deploy(a)
    if a.cmd == "serve":
        srv = serve.make_server(a.data, a.host, a.port, static_dir=a.static)
        print(f"serving {a.data}{' + ' + a.static if a.static else ''} on http://{a.host}:{srv.server_address[1]}/")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    if a.cmd == "status":
        sc = (config.load(a.config).get("scheduler") or {}) if a.config else {}
        _write_json(a.out, status.collect(a.out_root, tool_prefix=sc.get("unit_prefix") or "attpatt-flow-"))
        return 0
    if a.cmd == "projects":
        from . import projects
        if (a.migrate or a.register) and not a.config:
            print("--migrate / --register need --config (its project: {id, name})", file=sys.stderr)
            return 2
        if a.migrate:
            copied = projects.migrate_flat(a.data, config.load(a.config))
            print(json.dumps({"copied": copied}, ensure_ascii=False))
        if a.register:
            projects.register(a.data, config.load(a.config))
        print(json.dumps(projects.load(a.data), ensure_ascii=False, indent=1))
        return 0
    if a.cmd == "select":
        from . import selection
        if a.schema:
            print(json.dumps(selection.SCHEMA, ensure_ascii=False, indent=1))
            return 0
        if not (a.spec and a.data):
            print("select needs --spec and --data (or --schema)", file=sys.stderr)
            return 2
        with open(a.spec, encoding="utf-8") as f:
            spec = json.load(f)
        errs = selection.validate_spec(spec)
        if errs:
            print("; ".join(errs), file=sys.stderr)
            return 2
        print(json.dumps(selection.resolve(spec, a.data), ensure_ascii=False, indent=1))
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
        sync.run(config.load(path), a.data, status_only=a.status, skip_remote=a.skip_remote, cards=not a.no_cards,
                 deploy_data=a.deploy)
        return 0
    return 1


def _deploy(a) -> int:
    from . import deploy
    path = a.config or config.find()
    if not path:
        print("no config.local.yaml (deploy needs its deploy: section)", file=sys.stderr)
        return 2
    cfg = config.load(path)
    d = dict(cfg.get("deploy") or {})
    d.setdefault("url", f"http://{d.get('host')}:{d.get('port')}")
    d.setdefault("project", projects.project_of(cfg)["id"])
    try:
        if a.print:
            print(deploy.web_unit_command(d))
            for c in deploy.timer_commands(d):
                print(c)
            return 0
        remote = deploy.SshRemote(d["ssh"])
        if a.install_code:
            deploy.install_code(d, remote)
        if a.timers:
            for c in deploy.timer_commands(d):
                remote.run(c)
            print("timers started")
            return 0
        if not (a.artifact and a.sha and a.sha256):
            print("deploy needs --artifact, --sha and --sha256 (from the CI run)", file=sys.stderr)
            return 2
        r = deploy.deploy(a.artifact, a.sha, a.sha256, d, remote)
        print(json.dumps(r, ensure_ascii=False))
        return 0
    except deploy.DeployError as e:
        print(f"deploy: {e}", file=sys.stderr)
        return 1
