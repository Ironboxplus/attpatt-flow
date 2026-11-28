"""flowgraph sync (runs on the local machine): install this package on the remote machine, run the inventory of its
output tree there (CPU, nice 19, few threads), fetch the result, add the local checkout and the journals, write the
catalog and the snapshot for the web view (web/public/data, git-ignored).

  sync            full refresh
  sync --status   only the running units and card use (status.json), for a periodic refresh

Remote install: a tar of the package with carriage returns stripped goes to the upload directory, is unpacked next to
the live copy and swapped in with mv (a running scan keeps its open files).  Remote writes go only to remote.work and
remote.upload; the output tree is only read."""
from __future__ import annotations

import io
import json
import os
import shlex
import subprocess
import tarfile
import time

from . import build, catalog, export, scan_local

PKG = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(PKG))


def _ssh(host: str, cmd: str, timeout: int = 3600) -> str:
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", host, cmd], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"remote command failed ({r.returncode}): {r.stderr.strip()[-800:]}")
    return r.stdout


def _scp(src: str, dst: str, timeout: int = 1800) -> None:
    r = subprocess.run(["scp", "-q", "-o", "BatchMode=yes", src, dst], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"scp {src} -> {dst} failed: {r.stderr.strip()[-400:]}")


def package_tar(path: str) -> int:
    n = 0
    with tarfile.open(path, "w:gz") as tar:
        for dp, dn, fn in os.walk(PKG):
            dn[:] = sorted(d for d in dn if d != "__pycache__")
            for f in sorted(fn):
                if not f.endswith(".py"):
                    continue
                full = os.path.join(dp, f)
                data = open(full, "rb").read().replace(b"\r\n", b"\n").replace(b"\r", b"")
                info = tarfile.TarInfo("flowgraph/" + os.path.relpath(full, PKG).replace(os.sep, "/"))
                info.size = len(data)
                info.mtime = int(time.time())
                tar.addfile(info, io.BytesIO(data))
                n += 1
    return n


def remote_cfg(cfg: dict) -> dict:
    keep = ("models", "suites", "cells", "machines", "copied_from", "this_machine", "test_names", "display_names",
            "log_utc_offset_hours", "scheduler")
    return {k: cfg[k] for k in keep if k in cfg}


def _env(r: dict) -> str:
    t = str(int(r.get("threads", 4)))
    return " ".join([f"PYTHONPATH={shlex.quote(r['work'] + '/code')}", "PYTHONDONTWRITEBYTECODE=1",
                     f"ATTPATT_ROOT={shlex.quote(r['attpatt_root'])}", f"OMP_NUM_THREADS={t}",
                     f"OPENBLAS_NUM_THREADS={t}", f"MKL_NUM_THREADS={t}"])


def install(cfg: dict, log=print) -> None:
    r = cfg["remote"]
    host, work, up = r["ssh"], r["work"], r["upload"]
    local_tmp = os.path.join(REPO, ".flowgraph")
    os.makedirs(local_tmp, exist_ok=True)
    tar = os.path.join(local_tmp, "flowgraph_pkg.tgz")
    n = package_tar(tar)
    cj = os.path.join(local_tmp, "config.remote.json")
    with open(cj, "w", encoding="utf-8", newline="\n") as f:
        json.dump(remote_cfg(cfg), f, indent=1, ensure_ascii=False)
    _scp(tar, f"{host}:{up}/flowgraph_pkg.tgz")
    _scp(cj, f"{host}:{up}/flowgraph_config.json")
    q = shlex.quote
    cmd = (f"set -e; mkdir -p {q(work)}; rm -rf {q(work + '/code.new')}; mkdir -p {q(work + '/code.new')}; "
           f"tar -xzf {q(up + '/flowgraph_pkg.tgz')} -C {q(work + '/code.new')}; "
           f"cp {q(up + '/flowgraph_config.json')} {q(work + '/config.json.new')}; "
           f"mv -f {q(work + '/config.json.new')} {q(work + '/config.json')}; "
           f"rm -rf {q(work + '/code.old')}; if [ -d {q(work + '/code')} ]; then mv {q(work + '/code')} {q(work + '/code.old')}; fi; "
           f"mv {q(work + '/code.new')} {q(work + '/code')}; rm -f {q(up + '/flowgraph_pkg.tgz')} {q(up + '/flowgraph_config.json')}")
    _ssh(host, cmd)
    log(f"installed {n} files under remote work/code")


def remote_status(cfg: dict, data_dir: str, log=print) -> None:
    r = cfg["remote"]
    q = shlex.quote
    _ssh(r["ssh"], f"cd {q(r['work'])} && {_env(r)} nice -n 19 {q(r['python'])} -m flowgraph status "
                   f"--out-root {q(r['out_root'])} --out {q(r['work'] + '/status.json')}")
    _scp(f"{r['ssh']}:{r['work']}/status.json", os.path.join(data_dir, "status.json"))
    log("status.json refreshed")


def run(cfg: dict, data_dir: str | None = None, status_only: bool = False, skip_remote: bool = False, log=print) -> dict:
    data_dir = data_dir or os.path.join(REPO, "web", "public", "data")
    os.makedirs(data_dir, exist_ok=True)
    work = os.path.join(REPO, ".flowgraph")
    os.makedirs(work, exist_ok=True)
    r = cfg.get("remote") or {}
    if status_only:
        install(cfg, log)
        remote_status(cfg, data_dir, log)
        return {}
    inv_out = os.path.join(work, "inv_out.json")
    if not skip_remote:
        install(cfg, log)
        q = shlex.quote
        t0 = time.time()
        _ssh(r["ssh"], f"cd {q(r['work'])} && {_env(r)} nice -n 19 {q(r['python'])} -m flowgraph inventory "
                       f"--source out --root {q(r['out_root'])} --config {q(r['work'] + '/config.json')} "
                       f"--count-rows --out {q(r['work'] + '/inv_out.json')}", timeout=7200)
        log(f"remote inventory {time.time() - t0:.0f} s")
        _scp(f"{r['ssh']}:{r['work']}/inv_out.json", inv_out)
        remote_status(cfg, data_dir, log)
    loc = cfg.get("local") or {}
    root = loc.get("attpatt_root")
    t0 = time.time()
    inv_local = scan_local.inventory(root, cfg).to_dict() if root else {"nodes": [], "arrows": [], "events": []}
    log(f"local inventory {time.time() - t0:.0f} s, {len(inv_local['nodes'])} nodes")
    with open(inv_out, encoding="utf-8") as f:
        a = json.load(f)
    journals = [os.path.join(root, j) for j in loc.get("journals", [])] if root else []
    g, stats = build.build([a, inv_local], cfg, journals)
    catalog.save(os.path.join(work, "catalog.sqlite"), g, meta={"journal": stats["journal"]})
    meta = export.write(g, cfg, data_dir, sources={"remote_out": "remote output tree", "local": "local checkout",
                                                   "journals": [os.path.basename(j) for j in journals]})
    log(f"export: {json.dumps(meta['counts'], ensure_ascii=False)}")
    log(f"journal: {json.dumps(stats['journal'], ensure_ascii=False)[:600]}")
    if stats["problems"]:
        log(f"problems: {len(stats['problems'])} (first: {stats['problems'][0]})")
    return {"meta": meta, "stats": stats}


