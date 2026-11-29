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

from flowgraph import build, export, projects, scan_local, scan_out  # noqa: E402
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
    "project": {"id": "demo", "name": "Demo project"},
}


# arm strategies as the strategy library writes them (made-up recipe choice)
BASE_ARMS = "b0=BaselineStrategy:EOS; b1=BaselineStrategy:EOS"
RECIPES = {"p2": "PrefixStrategy_num_tokens10:EOS", "r7": "recipe:pad_every4"}


def _results(shard: pathlib.Path, mpath: pathlib.Path, seed: int, mtime: float) -> None:
    """a LightEval results json in a routed run's shard directory (sampling = the model's generation config)"""
    _j(shard / "results" / "x" / "results_1.json",
       {"config_general": {"model_name": str(mpath),
                           "model_config": {"generation_parameters": {"max_new_tokens": 32, "temperature": 0.7},
                                            "seed": seed, "system_prompt": None, "override_chat_template": None,
                                            "add_special_tokens": True}}}, mtime=mtime)


def _rescore(p: pathlib.Path, arms: list[str], mtime: float) -> None:
    """a small real rescore parquet: each answer under its own strategy (action = arm), first 128 answer tokens"""
    import pyarrow as pa  # type: ignore
    import pyarrow.parquet as pq  # type: ignore
    rnd = random.Random(str(p.parent.parent.name))
    n = 30
    arm = [arms[i % len(arms)] for i in range(n)]
    t = pa.table({"key": [f"k{i}" for i in range(n)], "arm": arm, "action": arm,
                  "n_out": [min(rnd.randint(16, 400), 128) for _ in range(n)],   # truncated at 128 answer tokens
                  "lp": [[round(-rnd.random(), 3) for _ in range(8)] for _ in range(n)],
                  "rank": [[rnd.randint(1, 3) for _ in range(8)] for _ in range(n)]})
    p.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(t, str(p))
    os.utime(p, (mtime, mtime))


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
                    run_dir(out, gc, m, tag, f"{d}_train", s, f"{BASE_ARMS}; {recipe}={RECIPES[recipe]}", venv=venv,
                            mtime=t + k * 3600 + s * 600)
                    tagdir = f"{gc}__{m}_{tag}__{d}_train"
                    _w(out / pf / tagdir / f"log_{m}_0.txt", "loading\ndone\n", mtime=t + DAY * 0.2 + s * 60)
                    if not (mi == 1 and di == 2 and s == 5):
                        _rescore(out / pf / tagdir / m / "rescore_0_0000.parquet", ["b0", "b1", recipe],
                                 t + DAY * 0.2 + s * 60)
                    train.append(str(out / pf / tagdir))
            seeds = (11, 12, 13) if (mi + di) % 3 else (11, 12, 13, 14, 15, 16)
            for prefix, rule in (("v4", "se1"), ("v4w", "fin")) if di == 0 else (("v4", "fin"),):
                means = {"p2": round(rnd.uniform(-1, 2), 2), "r7": round(rnd.uniform(-1, 2), 2)}
                for s in seeds:
                    tt = t + DAY * (0.4 if prefix == "v4" else 0.55) + s * 300
                    run_dir(out, gc, m, f"testb{s}", f"{d}_test", s, BASE_ARMS, mtime=tt - 3600)
                    tagdir = f"{gc}__{m}_testb{s}__{d}_test"
                    _w(out / pf / tagdir / f"log_{m}_0.txt", "done\n", mtime=tt - 1800)
                    _rescore(out / pf / tagdir / m / "rescore_0_0000.parquet", ["b0", "b1"], tt - 1800)
                    route = {"candidates": ["p2", "r7"], "tau": 0.0, "fixed": "p2", "rule": rule,
                             "train_means": means,
                             "train_questions": 300, "train_seeds": 4, "feature_set": "dec", "learner": "ridge",
                             "choices": {f"q{i}": {"b0": rnd.choice(["p2", "r7", None]), "b1": None} for i in range(20)},
                             "train_dirs": train, "test_dir": str(out / pf / tagdir)}
                    stem = f"{prefix}_{m}_{d}_test_test"
                    _j(out / rt / f"{stem}b{s}.route.json", route, mtime=tt)
                    _j(out / rt / f"{stem}b{s}.route.assign.json", {"q1": ["p2s0"]}, mtime=tt)
                    rsuite = out / gc / f"{m}_{prefix}r{s}" / f"{d}_test"
                    _w(rsuite / "arms.txt", f"b0=BaselineStrategy:EOS; p2s0={RECIPES['p2']}", mtime=tt + 600)
                    _results(rsuite / f"{m}__{d}_test__shard0of1__s{s}", out.parent / "models" / m, s, tt + 600)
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
    run_dir(out, gc, "model_a", "testb17", "dsa_test", None, BASE_ARMS, census=False, mtime=T0 + DAY * 8)
    run_dir(out, gc, "model_b", "testb17", "dsb_test", None, BASE_ARMS, census=False, mtime=T0 + DAY * 8)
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


def make_big(dest: str, pipelines: int = 32, seed: int = 11, explore: int = 220,
             project: tuple[str, str] = ("big", "Large synthetic project")) -> dict:
    """a large synthetic graph for the performance test (>= 2600 nodes, >= 400 experiments), built in memory:
    pipelines of answers -> prefill -> router -> routing -> read over random cells and seeds, plus standalone
    answer runs, probes and reports.  Written as one project (dest/projects.json + dest/<project>/).  Not committed
    (written by CI before the performance test); a small one is the second project of the smoke fixture."""
    from flowgraph import model as M
    rnd = random.Random(seed)
    g = M.Graph()
    models, cells_ = list(MODELS), [(m, d) for m in MODELS for d in DATASETS]
    t0 = T0

    def iso(t):
        return scan_out.iso(t)

    def add(kind, path, m, d, split, seeds, t, status="ok", **kw):
        n = M.Node(id=M.plain_id(kind, "big", path), kind=kind, label=path.rsplit("/", 1)[-1] if kind != "answers" else path,
                   partition=M.partition(m, d, split, seeds), paths=[path], created=iso(t), updated=iso(t + 600),
                   status=status, machine="box-a", **kw)
        return g.add_node(n)

    def arrow(atype, ins, outs, script):
        g.add_arrow(M.Arrow(id=M.arrow_id(atype, [i.id for i in ins], {"o": [o.id for o in outs]}), type=atype,
                            inputs=[i.id for i in ins], outputs=[o.id for o in outs], script=script))

    for p in range(pipelines):
        t = t0 + p * DAY * 0.3
        cs = rnd.sample(cells_, rnd.choice([1, 2, 3, 6, 12]))
        seeds = list(range(2, 2 + rnd.choice([1, 2, 3])))
        tseeds = list(range(11, 11 + rnd.choice([2, 3, 6])))
        root = f"runs_{p:03d}"
        answers, prefills = {}, {}
        for m, d in cs:
            for s in seeds:
                st = rnd.choice(["ok"] * 12 + ["partial", "failed", "running"])
                a = add("answers", f"{root}/{m}_r{p}s{s}/{d}_train/{m}", m, d, "train", [s], t + s * 900, st,
                        arms=["b0", "b1", f"r{p}"], metrics={"max_new_tokens": 32768})
                answers[(m, d, s)] = a
                f = add("prefill", f"pf_{root}/{root}__{m}_r{p}s{s}__{d}_train", m, d, "train", [s], t + DAY * 0.05 + s * 60)
                arrow("prefill", [a], [f], "prefix rescore")
                prefills[(m, d, s)] = f
        for m, d in cs:
            r = add("router", f"rt_{root}/v{p}_{m}_{d}.router.json", m, d, "train", [], t + DAY * 0.1)
            arrow("train_router", [prefills[(m, d, s)] for s in seeds], [r], "router fit")
            for s in tseeds:
                ta = add("answers", f"{root}/{m}_testb{s}/{d}_test/{m}", m, d, "test", [s], t + DAY * 0.08 + s * 60,
                         arms=["b0", "b1"])
                tp = add("prefill", f"pf_{root}/{root}__{m}_testb{s}__{d}_test", m, d, "test", [s], t + DAY * 0.09 + s * 60)
                arrow("prefill", [ta], [tp], "prefix rescore")
                rt = add("routing", f"rt_{root}/v{p}_{m}_{d}_testb{s}.route.json", m, d, "test", [s], t + DAY * 0.12 + s * 60)
                arrow("route", [r, tp], [rt], "route")
                v = round(rnd.uniform(-3, 4), 2)
                rd = add("read", f"rt_{root}/v{p}_{m}_{d}_test{s}.read.json", m, d, "test", [s], t + DAY * 0.14 + s * 60,
                         metrics={"router_value": v, "router_minus_fixed": round(v - rnd.uniform(-1, 2), 2),
                                  "fixed_value": round(rnd.uniform(-2, 3), 2), "insert_share": round(rnd.random(), 2)})
                arrow("read", [rt, ta], [rd], "read")
        for k in range(rnd.choice([1, 2, 4])):
            g.add_node(M.Node(id=M.plain_id("report", "big", f"{root}/report_{k}.json"), kind="report",
                              label=f"report_{k}.json", paths=[f"{root}/report_{k}.json"], created=iso(t), updated=iso(t)))
    for q in range(explore):                            # standalone exploratory answer runs (one or two cells)
        t = t0 + q * DAY * 0.12
        for m, d in rnd.sample(cells_, rnd.choice([1, 1, 2])):
            for s in range(rnd.choice([1, 2, 3])):
                add("answers", f"explore_{q:03d}/{m}_x{q}s{s}/{d}_train/{m}", m, d, "train", [s], t + s * 300,
                    arms=["b0", f"x{q}"])
    for k in range(20):
        add("probe", f"probe_{k:02d}/summary.json", None, None, "train", [], t0 + k * DAY)
    for k in range(10):
        n = M.Node(id=M.plain_id("unclassified", "big", f"weird_{k}"), kind="unclassified", label=f"weird_{k}",
                   paths=[f"weird_{k}"], issues=["nothing recognisable"])
        g.add_node(n)
    cfg = dict(CFG, project={"id": project[0], "name": project[1]})
    pdir = projects.snapshot_dir(dest, cfg)
    meta = export.write(g, cfg, pdir, sources={"fixture": "make_fixture.py --big"})
    meta["generated"] = "2026-01-10T00:00:00Z"                 # reproducible (the committed fixture's second project)
    with open(os.path.join(pdir, "meta.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(meta, ensure_ascii=False, indent=1, sort_keys=True))
    with open(os.path.join(pdir, "status.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"time": "2026-01-10T00:00:00Z", "running": [], "services": [], "cards": []}, f)
    projects.register(dest, cfg)
    return meta


def write_cards(out: pathlib.Path, g, dest: str, tmp: str) -> dict:
    """data cards of the fixture tree (its fake parquet files replaced by small real ones first)"""
    from flowgraph import datacard
    import pyarrow as pa  # type: ignore
    import pyarrow.parquet as pq  # type: ignore
    rnd = random.Random(5)
    for p in sorted(out.rglob("census.parquet")):
        rows = [{"key": f"k{q}", "qid": f"q{q}", "dataset": "fixture", "split": "x", "seed": 0, "arm": arm,
                 "score": float(rnd.random() < 0.55), "n_out": rnd.randint(40, 900), "n_in": rnd.randint(20, 200)}
                for q in range(40) for arm in ("b0", "b1")]
        st = os.stat(p)
        pq.write_table(pa.Table.from_pylist(rows), str(p))
        os.utime(p, (st.st_mtime, st.st_mtime))
    for p in []:                                       # rescore parquets are written real by make()
        n = 30
        t = pa.table({"key": [f"k{i}" for i in range(n)], "arm": ["b0" if i % 2 else "b1" for i in range(n)],
                      "n_out": [rnd.randint(16, 128) for _ in range(n)],
                      "lp": [[round(-rnd.random(), 3) for _ in range(8)] for _ in range(n)],
                      "rank": [[rnd.randint(1, 3) for _ in range(8)] for _ in range(n)]})
        st = os.stat(p)
        pq.write_table(t, str(p))
        os.utime(p, (st.st_mtime, st.st_mtime))
    cards = os.path.join(dest, "cards")
    if os.path.isdir(cards):
        for f in os.listdir(cards):
            os.remove(os.path.join(cards, f))
    res = datacard.run(g.to_dict(), str(out), cards, workers=1, check_prefill=False)
    for f in os.listdir(cards):
        p = os.path.join(cards, f)
        text = scrub(open(p, encoding="utf-8").read(), tmp)
        if f == "index.json":
            m = json.loads(text)
            m["generated"] = "2026-01-10T00:00:00Z"
            m["counts"]["seconds"] = 0
            text = json.dumps(m, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        open(p, "w", encoding="utf-8", newline="\n").write(text)
    return res


def scrub(text: str, tmp: str) -> str:
    """the temporary root out of a written JSON file: as written, with forward slashes, and JSON-escaped (a
    Windows path inside a JSON string has doubled backslashes)"""
    for form in (json.dumps(tmp)[1:-1], json.dumps(tmp.replace("\\", "/"))[1:-1], tmp, tmp.replace("\\", "/")):
        text = text.replace(form, "<fixture>")
    return text


def main() -> None:
    if sys.argv[1] == "--big":
        dest = os.path.abspath(sys.argv[2])
        os.makedirs(dest, exist_ok=True)
        meta = make_big(dest)
        print(json.dumps({"counts": meta["counts"], "experiments": meta["experiments"]}, ensure_ascii=False))
        return
    root = os.path.abspath(sys.argv[1])
    for old in ("graph.json", "meta.json", "status.json", "projects.json"):   # an older flat layout
        if os.path.isfile(os.path.join(root, old)):
            os.remove(os.path.join(root, old))
    dest = projects.snapshot_dir(root, CFG)
    os.makedirs(dest, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        out, repo, logs = make(pathlib.Path(tmp))
        a = scan_out.inventory(str(out), CFG, adapter=None, proc_cmdlines=[f"bash run.sh {out}/runs_20260101/model_a_testb17 model_a"])
        b = scan_local.inventory(str(repo), CFG)
        g, stats = build.build([a.to_dict(), b.to_dict()], CFG, [str(p) for p in logs])
        # paths are written relative to the tree; the temporary root must not leak into the fixture
        cres = write_cards(out, g, dest, tmp)
        meta = export.write(g, CFG, dest, sources={"fixture": "backend/scripts/make_fixture.py"},
                            cards_dir=os.path.join(dest, "cards"))
        print(json.dumps({"cards": cres}, ensure_ascii=False))
    for name in ("graph.json", "meta.json"):
        p = os.path.join(dest, name)
        text = scrub(open(p, encoding="utf-8").read(), tmp)
        if name == "meta.json":
            m = json.loads(text)
            m["generated"] = "2026-01-10T00:00:00Z"
            text = json.dumps(m, ensure_ascii=False, indent=1, sort_keys=True)
        open(p, "w", encoding="utf-8", newline="\n").write(text)
    status = {"time": "2026-01-10T00:00:00Z",
              "running": [{"unit": "attpatt-sample-model_a-dsa_test-testb17", "card": 2,
                           "paths": ["runs_20260101/model_a_testb17"], "command": "bash run.sh <out>/runs_20260101/model_a_testb17"}],
              "services": [{"unit": "attpatt-flow-web.service", "type": "service"},
                           {"unit": "attpatt-flow-refresh.timer", "type": "timer"}],
              "cards": [{"card": c, "mem_used_mib": 20000 if c == 2 else 300, "mem_total_mib": 32768,
                         "util": 97 if c == 2 else 0} for c in (2, 4, 5, 6)]}
    with open(os.path.join(dest, "status.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(status, f, indent=1)
    projects.register(root, CFG)
    # a second, small project: the project switch and "one graph = one project" (plan 7.2)
    meta_b = make_big(root, pipelines=2, explore=3, project=("demo_b", "Demo project B"))
    print(json.dumps({"counts": meta["counts"], "journal": stats["journal"]["match_rate"],
                      "second_project": meta_b["counts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
