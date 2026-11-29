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
import shutil
import subprocess
import tarfile
import time

from . import build, catalog, export, projects, scan_local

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
            "log_utc_offset_hours", "scheduler", "remote", "deploy", "project")
    return {k: cfg[k] for k in keep if k in cfg}


def code_dir(r: dict) -> str:
    """where this package is installed on the remote machine (remote.code; default work/code)"""
    return r.get("code") or r["work"] + "/code"


def _env(r: dict) -> str:
    t = str(int(r.get("threads", 4)))
    return " ".join([f"PYTHONPATH={shlex.quote(code_dir(r))}", "PYTHONDONTWRITEBYTECODE=1",
                     f"ATTPATT_ROOT={shlex.quote(r['attpatt_root'])}", f"OMP_NUM_THREADS={t}",
                     f"OPENBLAS_NUM_THREADS={t}", f"MKL_NUM_THREADS={t}"])


def config_path(r: dict) -> str:
    """the config copy on the remote machine (remote.config_json; default work/config.json)"""
    return r.get("config_json") or r["work"] + "/config.json"


def install(cfg: dict, log=print) -> None:
    """this package into code_dir(remote) and the config into config_path(remote), each swapped in with mv"""
    r = cfg["remote"]
    host, work, up = r["ssh"], r["work"], r["upload"]
    code, conf = code_dir(r), config_path(r)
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
    cmd = (f"set -e; mkdir -p {q(work)}; rm -rf {q(code + '.new')}; mkdir -p {q(code + '.new')}; "
           f"tar -xzf {q(up + '/flowgraph_pkg.tgz')} -C {q(code + '.new')}; "
           f"cp {q(up + '/flowgraph_config.json')} {q(conf + '.new')}; mv -f {q(conf + '.new')} {q(conf)}; "
           f"rm -rf {q(code + '.old')}; if [ -d {q(code)} ]; then mv {q(code)} {q(code + '.old')}; fi; "
           f"mv {q(code + '.new')} {q(code)}; rm -f {q(up + '/flowgraph_pkg.tgz')} {q(up + '/flowgraph_config.json')}")
    _ssh(host, cmd)
    log(f"installed {n} files into the remote code directory")


def remote_status(cfg: dict, data_dir: str, log=print) -> None:
    r = cfg["remote"]
    q = shlex.quote
    _ssh(r["ssh"], f"cd {q(r['work'])} && {_env(r)} nice -n 19 {q(r['python'])} -m flowgraph status "
                   f"--out-root {q(r['out_root'])} --config {q(config_path(r))} --out {q(r['work'] + '/status.json')}")
    _scp(f"{r['ssh']}:{r['work']}/status.json", os.path.join(data_dir, "status.json"))
    log("status.json refreshed")


def remote_cards(cfg: dict, data_dir: str, log=print) -> None:
    """data cards of the remote inventory (cached on the remote side), fetched into data_dir/cards"""
    r = cfg["remote"]
    q = shlex.quote
    work = r["work"]
    t0 = time.time()
    out = _ssh(r["ssh"], f"cd {q(work)} && {_env(r)} nice -n 19 {q(r['python'])} -m flowgraph datacard "
                         f"--inventory {q(work + '/inv_out.json')} --root {q(r['out_root'])} --out {q(work + '/cards')} "
                         f"--cache {q(work + '/cards_cache.sqlite')} --workers {int(r.get('card_workers', 16))} && "
                         f"tar -czf {q(work + '/cards.tgz.new')} -C {q(work)} cards && "
                         f"mv -f {q(work + '/cards.tgz.new')} {q(work + '/cards.tgz')}", timeout=7200)
    log(f"remote cards {time.time() - t0:.0f} s: {out.strip()[-300:]}")
    local = os.path.join(REPO, ".flowgraph", "cards.tgz")
    _scp(f"{r['ssh']}:{work}/cards.tgz", local)
    tmp = os.path.join(data_dir, "cards.new")
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    os.makedirs(tmp)
    with tarfile.open(local, "r:gz") as t:
        for m in t.getmembers():
            if m.isfile() and m.name.startswith("cards/") and ".." not in m.name.split("/") and "/" not in m.name[6:]:
                with t.extractfile(m) as src, open(os.path.join(tmp, m.name[6:]), "wb") as dst:
                    dst.write(src.read())
    old = os.path.join(data_dir, "cards")
    if os.path.isdir(old):
        shutil.rmtree(old)
    os.replace(tmp, old)


def upload_deploy_data(cfg: dict, data_dir: str, inv_local: dict, journals: list[str], log=print) -> None:
    """the local inputs (inventory of the local checkout, the journals) for the remote refresh, and the snapshot
    (graph.json, meta.json, status.json, cards/) into deploy.data, swapped in with mv"""
    r, d = cfg["remote"], cfg.get("deploy") or {}
    host, up, work, dst = r["ssh"], r["upload"], r["work"], d["data"]
    q = shlex.quote
    tmpdir = os.path.join(REPO, ".flowgraph")
    inputs = os.path.join(tmpdir, "local_inputs.tgz")
    with tarfile.open(inputs, "w:gz") as t:
        data = json.dumps(inv_local, ensure_ascii=False).encode()
        info = tarfile.TarInfo("local_inputs/inv_local.json")
        info.size, info.mtime = len(data), int(time.time())
        t.addfile(info, io.BytesIO(data))
        for j in journals:
            if os.path.isfile(j):
                t.add(j, arcname="local_inputs/journals/" + os.path.basename(j))
    pid = projects.project_of(cfg)["id"]
    snap = os.path.join(tmpdir, "snapshot.tgz")
    write_snapshot_tar(data_dir, pid, snap)
    _scp(inputs, f"{host}:{up}/local_inputs.tgz")
    _scp(snap, f"{host}:{up}/snapshot.tgz")
    pdst = f"{dst}/{pid}"
    # a flat deploy.data from before is first copied into deploy.data/<project>/ (flat files kept), then only this
    # project's directory is swapped and projects.json updated (other projects untouched)
    py = f"{_env(r)} {q(r['python'])} -m flowgraph projects --data {q(dst)} --config {q(config_path(r))}"
    _ssh(host, f"set -e; rm -rf {q(up + '/li')} {q(up + '/sn')}; mkdir -p {q(up + '/li')} {q(up + '/sn')} {q(dst)}; "
               f"tar -xzf {q(up + '/local_inputs.tgz')} -C {q(up + '/li')}; "
               f"tar -xzf {q(up + '/snapshot.tgz')} -C {q(up + '/sn')}; "
               f"rm -rf {q(work + '/local_inputs.old')}; "
               f"if [ -d {q(work + '/local_inputs')} ]; then mv {q(work + '/local_inputs')} {q(work + '/local_inputs.old')}; fi; "
               f"mv {q(up + '/li/local_inputs')} {q(work + '/local_inputs')}; "
               f"{py} --migrate > /dev/null; "
               f"rm -rf {q(pdst + '.old')}; if [ -d {q(pdst)} ]; then mv {q(pdst)} {q(pdst + '.old')}; fi; "
               f"mv {q(up + '/sn/data/' + pid)} {q(pdst)}; {py} --register > /dev/null; "
               f"rm -rf {q(up + '/li')} {q(up + '/sn')} {q(up + '/local_inputs.tgz')} {q(up + '/snapshot.tgz')}",
         timeout=1800)
    log(f"snapshot uploaded to deploy.data/{pid}, local inputs to remote.work/local_inputs")


def snapshot_members(data_dir: str, pid: str) -> list[str]:
    """archive names of one project's snapshot: data/<project>/graph.json, meta.json, status.json, cell_*.json, cards/"""
    out = []
    for name in sorted(os.listdir(data_dir)):
        p = os.path.join(data_dir, name)
        if name in projects.FILES or (name.startswith("cell_") and name.endswith(".json")):
            out.append(f"data/{pid}/{name}")
        elif name == "cards" and os.path.isdir(p):
            out.extend(f"data/{pid}/cards/{c}" for c in sorted(os.listdir(p)))
    return out


def write_snapshot_tar(data_dir: str, pid: str, path: str) -> None:
    with tarfile.open(path, "w:gz") as t:
        for name in snapshot_members(data_dir, pid):
            t.add(os.path.join(data_dir, *name.split("/")[2:]), arcname=name)


def run(cfg: dict, data_dir: str | None = None, status_only: bool = False, skip_remote: bool = False,
        cards: bool = True, deploy_data: bool = False, log=print) -> dict:
    # data_dir is the data root of every project; this config's project goes into data_dir/<project>/ (a flat
    # data_dir from before is first copied there, its files kept)
    data_root = data_dir or os.path.join(REPO, "web", "public", "data")
    os.makedirs(data_root, exist_ok=True)
    projects.migrate_flat(data_root, cfg)
    data_dir = projects.snapshot_dir(data_root, cfg)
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
                       f"--source out --root {q(r['out_root'])} --config {q(config_path(r))} "
                       f"--count-rows --out {q(r['work'] + '/inv_out.json')}", timeout=7200)
        log(f"remote inventory {time.time() - t0:.0f} s")
        _scp(f"{r['ssh']}:{r['work']}/inv_out.json", inv_out)
        remote_status(cfg, data_dir, log)
        if cards:
            remote_cards(cfg, data_dir, log)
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
                                                   "journals": [os.path.basename(j) for j in journals]},
                        cards_dir=os.path.join(data_dir, "cards"))
    projects.register(data_root, cfg)
    log(f"export:{json.dumps(meta['counts'], ensure_ascii=False)}; experiments {meta.get('experiments')}, "
        f"experiment cards {meta.get('experiment_cards')}")
    log(f"journal: {json.dumps(stats['journal'], ensure_ascii=False)[:600]}")
    if stats["problems"]:
        log(f"problems: {len(stats['problems'])} (first: {stats['problems'][0]})")
    if deploy_data:
        upload_deploy_data(cfg, data_dir, inv_local, journals, log)
    return {"meta": meta, "stats": stats}


