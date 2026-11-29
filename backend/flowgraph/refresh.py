"""flowgraph refresh (runs on the remote machine; the refresh timer starts it): inventory of the output tree + the
local machine's last uploaded inputs (its inventory and the journals, from `sync --deploy`) -> build -> data cards
(cached) -> export -> experiment cards -> status, all into one data directory that the web unit serves.

Reads the output tree only; writes the data directory, remote.work/cards_cache.sqlite and remote.work/refresh.log.
Every file is replaced atomically (temporary name + rename), so the web view never reads a half-written file."""
from __future__ import annotations

import datetime
import glob
import json
import os
import time

from . import attpatt, build, datacard, export, projects, scan_out, status


def local_inputs(work: str) -> tuple[dict | None, list[str]]:
    d = os.path.join(work, "local_inputs")
    inv = None
    p = os.path.join(d, "inv_local.json")
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            inv = json.load(f)
    return inv, sorted(glob.glob(os.path.join(d, "journals", "*.md")))


def run(cfg: dict, data_root: str, workers: int = 16, log=print) -> dict:
    """data_root is the data directory of every project; this config's project is written into data_root/<project>/
    and registered in data_root/projects.json (a flat data_root from before is first copied there, files kept)"""
    r = cfg.get("remote") or {}
    out_root, work = r["out_root"], r["work"]
    t0 = time.time()
    os.makedirs(data_root, exist_ok=True)
    projects.migrate_flat(data_root, cfg)
    data_dir = projects.snapshot_dir(data_root, cfg)
    os.makedirs(data_dir, exist_ok=True)
    ad = attpatt.load(os.environ.get("ATTPATT_ROOT") or r.get("attpatt_root"), cfg.get("test_names"))
    g_out = scan_out.inventory(out_root, cfg, adapter=ad, count_rows=True)
    t_inv = time.time() - t0
    inv_local, journals = local_inputs(work)
    invs = [g_out.to_dict()] + ([inv_local] if inv_local else [])
    g, stats = build.build(invs, cfg, journals)
    t1 = time.time()
    cards_dir = os.path.join(data_dir, "cards")
    cres = datacard.run(g.to_dict(), out_root, cards_dir, cache=os.path.join(work, "cards_cache.sqlite"),
                        workers=workers)
    t_cards = time.time() - t1
    meta = export.write(g, cfg, data_dir, sources={"remote_out": "remote output tree",
                                                   "local": "last uploaded local inventory" if inv_local else None,
                                                   "journals": [os.path.basename(j) for j in journals]},
                        cards_dir=cards_dir)
    st = status.collect(out_root, tool_prefix=(cfg.get("scheduler") or {}).get("unit_prefix") or "attpatt-flow-")
    with open(os.path.join(data_dir, "status.json.tmp"), "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(os.path.join(data_dir, "status.json.tmp"), os.path.join(data_dir, "status.json"))
    res = {"time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "nodes": meta["counts"]["nodes"], "experiments": meta.get("experiments"), "cards": cres["cards"],
           "cards_computed": cres["computed"], "card_timeouts": cres["timeouts"],
           "experiment_cards": meta.get("experiment_cards"), "inventory_s": round(t_inv, 1),
           "cards_s": round(t_cards, 1), "total_s": round(time.time() - t0, 1), "problems": len(stats["problems"]),
           "project": projects.project_of(cfg)["id"]}
    projects.register(data_root, cfg)
    with open(os.path.join(work, "refresh.log"), "a", encoding="utf-8") as f:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
    log(json.dumps(res, ensure_ascii=False))
    return res
