"""Synthetic snapshot for the web view's tests and CI screenshots (no real data).

Builds a made-up output tree (4 models x 3 datasets, training seeds, test seeds, prefill, routers, reads, a probe,
screens, failed / partial / unclassified items), a made-up local checkout and two made-up logs, then runs the real
pipeline (scan_out -> scan_local -> build -> export) and writes graph.json, meta.json and status.json.

usage: python scripts/make_fixture.py OUT_DIR"""
import json
import os
import random
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from flowgraph import build, export, scan_local, scan_out  # noqa: E402
from tests.conftest import T0, _j, _w, run_dir  # noqa: E402

import pathlib  # noqa: E402

DAY = 86400
MODELS = {"model_a": "ma", "model_b": "mb", "model_c": "mc", "model_d": "md"}
DATASETS = ["dsa", "dsb", "dsc"]
CFG = {
    "models": {m: [a] for m, a in MODELS.items()},
    "suites": {**{f"{d}_train": {"dataset": d, "split": "train"} for d in DATASETS},
               **{f"{d}_test": {"dataset": d, "split": "test"} for d in DATASETS}},
    "cells": {"models": list(MODELS), "datasets": DATASETS},
    "display_names": {"model_a": ["Model-A"], "model_b": ["Model-B"], "model_c": ["Model-C"], "model_d": ["Model-D"]},
    "machines": {"/venvs/box-a/": "box-a", "/venvs/box-b/": "box-b"},
    "this_machine": "box-a",
    "test_names": [f"{d}_test" for d in DATASETS],
}


def make(root: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path, list[pathlib.Path]]:
    rnd = random.Random(7)
    out = root / "out"
    gc, pf, rt = "runs_20260101", "prefill_20260101", "reads_20260101"
    journal = ["# log a", ""]
    for mi, (m, short) in enumerate(MODELS.items()):
        for di, d in enumerate(DATASETS):
            t = T0 + (mi * 3 + di) * DAY * 0.6
            train = []
            for k, (recipe, seeds) in enumerate((("p2", (2, 3, 4, 5)), ("r7", (2, 3, 4)))):
                for s in seeds:
                    tag = f"{recipe}s{s}"
                    venv = "/venvs/box-b/py" if (mi == 2 and recipe == "r7") else "/venvs/box-a/py"
                    run_dir(out, gc, m, tag, f"{d}_train", s, f"b0=x; b1=x; {recipe}=<tok>", venv=venv,
                            mtime=t + k * 3600 + s * 600)
                    tagdir = f"{gc}__{m}_{tag}__{d}_train"
                    _w(out / pf / tagdir / f"log_{m}_0.txt", "loading\ndone\n", mtime=t + DAY * 0.2 + s * 60)
                    if not (mi == 1 and di == 2 and s == 5):
                        _w(out / pf / tagdir / m / "rescore_0_0000.parquet", data=b"PAR1x", mtime=t + DAY * 0.2 + s * 60)
                    train.append(str(out / pf / tagdir))
            seeds = (11, 12, 13) if (mi + di) % 3 else (11, 12, 13, 14, 15, 16)
            for prefix, rule in (("v4", "se1"), ("v4w", "fin")) if di == 0 else (("v4", "fin"),):
                means = {"p2": round(rnd.uniform(-1, 2), 2), "r7": round(rnd.uniform(-1, 2), 2)}
                for s in seeds:
                    tt = t + DAY * (0.4 if prefix == "v4" else 0.55) + s * 300
                    run_dir(out, gc, m, f"testb{s}", f"{d}_test", s, "b0=x; b1=x", mtime=tt - 3600)
                    tagdir = f"{gc}__{m}_testb{s}__{d}_test"
                    _w(out / pf / tagdir / f"log_{m}_0.txt", "done\n", mtime=tt - 1800)
                    _w(out / pf / tagdir / m / "rescore_0_0000.parquet", data=b"PAR1x", mtime=tt - 1800)
                    route = {"candidates": ["p2", "r7"], "tau": 0.0, "fixed": "p2", "rule": rule,
                             "train_means": means,
                             "train_questions": 300, "train_seeds": 4, "feature_set": "dec", "learner": "ridge",
                             "choices": {f"q{i}": {"b0": rnd.choice(["p2", "r7", None]), "b1": None} for i in range(20)},
                             "train_dirs": train, "test_dir": str(out / pf / tagdir)}
                    stem = f"{prefix}_{m}_{d}_test_test"
                    _j(out / rt / f"{stem}b{s}.route.json", route, mtime=tt)
                    _j(out / rt / f"{stem}b{s}.route.assign.json", {"q1": ["p2s0"]}, mtime=tt)
                    rsuite = out / gc / f"{m}_{prefix}r{s}" / f"{d}_test"
                    _w(rsuite / "arms.txt", "b0=x; p2s0=<tok>", mtime=tt + 600)
                    _j(rsuite / "assign.json", {"q1": ["p2s0"], "q2": []}, mtime=tt + 600)
                    base = rnd.uniform(-2.5, 3.5) + (1.2 if prefix == "v4w" else 0)
                    rv = round(base + rnd.uniform(-1.5, 1.5), 2)
                    fv = round(base + rnd.uniform(-2, 1), 2)
                    view = {"router_value": rv, "base_acc": 60.0, "router_acc": 60.0 + rv, "fixed_value": fv,
                            "insert_share": round(rnd.uniform(0.2, 0.9), 2), "questions": 120}
                    _j(out / rt / f"{stem}{s}.read.json", {"b0": view, "b1": view, "missing_routed_answers": 0,
                                                         "router_value": rv, "fixed_value": fv}, mtime=tt + 1200)
            _j(out / gc / f"{short}_{d}_stage1_pick.json",
               {"questions": 150, "no_insertion_acc": 55.0, "pick": "p2",
                "arms": {"p2": [round(rnd.uniform(-2, 3), 2), -3.0, 4.0], "r7": [round(rnd.uniform(-2, 3), 2), -4.0, 3.0]}},
               mtime=t - DAY * 0.3)
            journal += [f"## 2026-{1 + (mi * 3 + di) // 28:02d}-{1 + (mi * 3 + di) % 28:02d} 10:00 UTC "
                        f"Model-{chr(65 + mi)} {d.upper()} router read", "",
                        f"- 登记规则（看结果前写）：router − fixed > 0 on seeds {seeds[0]}–{seeds[-1]}",
                        f"- 结果（{rt}/v4_{m}_{d}_test_test{{{','.join(str(s) for s in seeds)}}}.read.json）：synthetic",
                        f"- 判定：synthetic verdict for {m} {d}",
                        f"- training runs {m}_p2s2 and {m}_r7s3; prefill {pf}/{gc}__{m}_p2s2__{d}_train", ""]
    # a running test run (arms.txt, no census) and a stopped one
    run_dir(out, gc, "model_a", "testb17", "dsa_test", None, "b0=x; b1=x", census=False, mtime=T0 + DAY * 8)
    run_dir(out, gc, "model_b", "testb17", "dsb_test", None, "b0=x; b1=x", census=False, mtime=T0 + DAY * 8)
    # probe over the training prefill of every cell
    cells = {}
    for m, short in MODELS.items():
        for d in DATASETS:
            dirs = [str(out / pf / f"{gc}__{m}_p2s{s}__{d}_train") for s in (2, 3)]
            cells[f"{short}_{d}"] = {"seeds": 2, "questions": 300, "dirs": ",".join(dirs),
                                     "runs": {"w16": {"router_minus_fixed": round(rnd.uniform(-1, 1.5), 2)}}}
    _j(out / "probe_20260108" / "prune.json", {"rule": "fin", "cells": cells,
                                                "summary": {"w16": {"cells_positive": 8}}}, mtime=T0 + DAY * 7.5)
    _j(out / "status_table_20260105.json", {"summary": {"rows": 12}, "cells": {"ma_dsa": {"v": 1}}}, mtime=T0 + DAY * 4)
    _w(out / "bench_20260102" / "run.log", "throughput\n", mtime=T0 + DAY)
    _w(out / "weird_dir_20260103" / "blob.bin", data=b"\x00\x01", mtime=T0 + DAY * 2)
    _w(out / "archive_20260104.tar.gz", data=b"\x1f\x8b", mtime=T0 + DAY * 3)
    _w(out / "probe_pilot_20260106" / "x.npz", data=b"\x00", mtime=T0 + DAY * 5)

    repo = root / "repo"
    _j(repo / "tmp" / "irl" / "reads_20260109_0100.json", {
        "v4|mc|dsb_test|12": {"router_value": 0.75, "fixed_value": 0.25, "missing_routed_answers": 0,
                              "host": "box-c", "file": "v4x_model_c_dsb_test_test12.read.json"}}, mtime=T0 + DAY * 8.5)
    _j(repo / "reports" / "artifacts" / "exp_one_20260102" / "summary.json", {"summary": {"gain": 0.5}, "n": 3},
       mtime=T0 + DAY)
    _w(repo / "reports" / "overview_20260107.md", "# Overview\n", mtime=T0 + DAY * 6)
    logs = [_w(root / "logs" / "log_a.md", "\n".join(journal) + "\n"),
            _w(root / "logs" / "log_b.md", "# log b\n\n## 2026-01-04 09:30 UTC — bench note\n- bench_20260102 has only logs\n")]
    return out, repo, logs


def main() -> None:
    dest = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        out, repo, logs = make(pathlib.Path(tmp))
        a = scan_out.inventory(str(out), CFG, adapter=None, proc_cmdlines=[f"bash run.sh {out}/runs_20260101/model_a_testb17 model_a"])
        b = scan_local.inventory(str(repo), CFG)
        g, stats = build.build([a.to_dict(), b.to_dict()], CFG, [str(p) for p in logs])
        # paths are written relative to the tree; the temporary root must not leak into the fixture
        meta = export.write(g, CFG, dest, sources={"fixture": "backend/scripts/make_fixture.py"})
    for name in ("graph.json", "meta.json"):
        p = os.path.join(dest, name)
        text = open(p, encoding="utf-8").read().replace(tmp.replace("\\", "/"), "<fixture>").replace(tmp, "<fixture>")
        if name == "meta.json":
            m = json.loads(text)
            m["generated"] = "2026-01-10T00:00:00Z"
            text = json.dumps(m, ensure_ascii=False, indent=1, sort_keys=True)
        open(p, "w", encoding="utf-8", newline="\n").write(text)
    status = {"time": "2026-01-10T00:00:00Z",
              "running": [{"unit": "attpatt-sample-model_a-dsa_test-testb17", "card": 2,
                           "paths": ["runs_20260101/model_a_testb17"], "command": "bash run.sh <out>/runs_20260101/model_a_testb17"}],
              "cards": [{"card": c, "mem_used_mib": 20000 if c == 2 else 300, "mem_total_mib": 32768,
                         "util": 97 if c == 2 else 0} for c in (2, 4, 5, 6)]}
    with open(os.path.join(dest, "status.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(status, f, indent=1)
    print(json.dumps({"counts": meta["counts"], "journal": stats["journal"]["match_rate"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
