"""Synthetic fixtures: an output tree in the layouts the scanners know, a local repository tree and a journal.

Every name here is made up (models modela_1b / modelb_2b, datasets dsa / dsb); no real data."""
import json
import os
import pathlib

import pytest

T0 = 1_780_000_000  # fixed epoch seconds for every file mtime, so inventories are reproducible


def _w(path: pathlib.Path, text: str = "", data: bytes | None = None, mtime: float | None = None) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if data is not None:
        path.write_bytes(data)
    else:
        path.write_text(text, encoding="utf-8", newline="\n")
    t = T0 if mtime is None else mtime
    os.utime(path, (t, t))
    return path


def _j(path: pathlib.Path, obj, mtime: float | None = None) -> pathlib.Path:
    return _w(path, json.dumps(obj, indent=1), mtime=mtime)


CFG = {
    "models": {"modela_1b": ["ma"], "modelb_2b": ["mb"]},
    "suites": {
        "dsa_train": {"dataset": "dsa", "split": "train"},
        "dsa_test": {"dataset": "dsa", "split": "test"},
        "dsb_plabel": {"dataset": "dsb", "split": "train"},
        "dsb_test": {"dataset": "dsb", "split": "test"},
    },
    "cells": {"models": ["modela_1b", "modelb_2b"], "datasets": ["dsa", "dsb"]},
    "machines": {"/venvs/box-a/": "box-a", "/elsewhere/venv/": "box-b"},
    "this_machine": "box-a",
    "test_names": ["dsa_test", "dsb_test"],
}


def run_dir(out: pathlib.Path, root: str, model: str, tag: str, suite: str, seed: int | None, arms: str,
            census: bool = True, venv: str = "/venvs/box-a/py", mtime: float = T0, pilot: bool = True,
            results: bool = True) -> pathlib.Path:
    suite_dir = out / root / f"{model}_{tag}" / suite
    model_dir = suite_dir / model
    _w(model_dir / "arms.txt", arms, mtime=mtime)
    _w(suite_dir / "dispatch_env.txt", f"# settings\nVENV={venv}\nSAMPLE=1\nSEED_RULE=request\n", mtime=mtime)
    if pilot:
        _w(suite_dir / "pilot.log",
           "[2026-01-02 03:04:05] queue start (first 0 per task) cards 2\n[2026-01-02 04:05:06] queue done\n",
           mtime=mtime)
    if seed is not None:
        shard = model_dir / "gen" / f"{model}__shard0of1__s{seed}"
        shard.mkdir(parents=True, exist_ok=True)
        if results:
            # the model's own generation config sits outside the output tree (as on the machine)
            mpath = out.parent / "models" / model
            if not (mpath / "generation_config.json").exists():
                _j(mpath / "generation_config.json", {"temperature": 0.7})
            _j(shard / "results" / "x" / "results_1.json",
               {"config_general": {"model_name": str(mpath),
                                   "model_config": {"generation_parameters": {"max_new_tokens": 32, "temperature": 0.7},
                                                    "seed": seed, "dtype": "float16", "system_prompt": None,
                                                    "override_chat_template": None, "add_special_tokens": True}}},
               mtime=mtime)
    if census:
        _w(model_dir / "census.parquet", data=b"PAR1fakePAR1", mtime=mtime + 10)
    return model_dir


@pytest.fixture()
def out_tree(tmp_path: pathlib.Path):
    out = tmp_path / "out"
    gc = "gc_20260101"
    # training answers, two seeds of one recipe, and a second recipe
    run_dir(out, gc, "modela_1b", "p2s3", "dsa_train", 3, "b0=x; b1=x; p2=<eos>")
    run_dir(out, gc, "modela_1b", "p2s4", "dsa_train", 4, "b0=x; b1=x; p2=<eos>", mtime=T0 + 100)
    run_dir(out, gc, "modelb_2b", "r7s2", "dsb_plabel", 2, "b0=x; b1=x; r7s0=<pad>", venv="/elsewhere/venv/py")
    # a legacy run: no results json
    run_dir(out, gc, "modelb_2b", "old", "dsb_plabel", 0, "b0=x; b1=x", results=False)
    # test side: complete and in progress (arms.txt, no census)
    run_dir(out, gc, "modela_1b", "testb11", "dsa_test", 11, "b0=x; b1=x", mtime=T0 + 200)
    run_dir(out, gc, "modela_1b", "testb12", "dsa_test", None, "b0=x; b1=x", census=False, mtime=T0 + 300)
    # routed answers for seed 11
    rsuite = out / gc / "modela_1b_v4r11" / "dsa_test"
    _w(rsuite / "arms.txt", "b0=x; p2s0=<eos>")
    _j(rsuite / "assign.json", {"q1": ["p2s0"], "q2": []})
    _w(rsuite / "routed.log", "done\n")
    # level-0 / level-1 histories next to the runs
    _j(out / gc / "ma_dsa_stage1_pick.json", {"questions": 150, "no_insertion_acc": 50.0,
                                              "arms": {"p2": [1.0, -2.0, 3.0]}, "pick": "p2"})
    _j(out / gc / "ma_dsa_p2_holdout_read.json", {"holdout_questions": 20, "arms": {"p2": {"minus_no_insertion_pp": 0.5}}})
    _w(out / gc / "chain_card2.log", "start\n")

    # prefill: one done, one "done" without rows (failed), one test side
    pf = out / "pf_20260101"
    tag = f"{gc}__modela_1b_p2s3__dsa_train"
    _w(pf / tag / "log_modela_1b_0.txt", "loading\ndone\n")
    _w(pf / tag / "modela_1b" / "rescore_0_0000.parquet", data=b"PAR1x")
    tag4 = f"{gc}__modela_1b_p2s4__dsa_train"
    _w(pf / tag4 / "log_modela_1b_0.txt", "loading\ndone\n")
    tagt = f"{gc}__modela_1b_testb11__dsa_test"
    _w(pf / tagt / "log_modela_1b_0.txt", "done\n")
    _w(pf / tagt / "modela_1b" / "rescore_0_0000.parquet", data=b"PAR1x")
    _w(pf / "chain_card2.log", "x\n")

    # prompt-tail features: cell-named directories, not run directories
    pt = out / "ptail_20260102"
    _w(pt / "ma_dsa" / "log_modela_1b_0.txt", "done\n")
    _w(pt / "ma_dsa" / "modela_1b" / "rescore_0_0000.parquet", data=b"PAR1x")
    _w(pt / "jobs.log", "[2026-01-02 06:23:27] start modela_1b shard 0/1 card 2\n")

    # router / routing / read
    rt = out / "rt_20260101"
    route = {"candidates": ["p2"], "tau": 0.0, "fixed": "p2", "train_means": {"p2": 1.5}, "train_questions": 30,
             "train_seeds": 2, "feature_set": "dec", "learner": "ridge", "rule": "fin",
             "choices": {"q1": {"b0": "p2", "b1": None}},
             "train_dirs": [str(out / "pf_20260101" / tag), str(out / "pf_20260101" / tag4)],
             "test_dir": str(out / "pf_20260101" / tagt)}
    _j(rt / "v4_modela_1b_dsa_test_testb11.route.json", route, mtime=T0 + 400)
    _j(rt / "v4_modela_1b_dsa_test_testb11.route.assign.json", {"q1": ["p2s0"]}, mtime=T0 + 400)
    read = {"b0": {"router_value": 1.0, "base_acc": 50.0, "router_acc": 51.0, "fixed_value": 0.5, "insert_share": 0.4,
                   "questions": 20},
            "b1": {"router_value": 3.0, "base_acc": 49.0, "router_acc": 52.0, "fixed_value": 1.5, "insert_share": 0.6,
                   "questions": 20},
            "missing_routed_answers": 0, "router_value": 2.0, "fixed_value": 1.0}
    _j(rt / "v4_modela_1b_dsa_test_test11.read.json", read, mtime=T0 + 500)
    # a router whose training directories include a test-side prefill: selection on test data
    bad = dict(route, train_dirs=[str(out / "pf_20260101" / tagt)])
    _j(rt / "bad_modela_1b_dsa_test_testb11.route.json", bad, mtime=T0 + 450)
    # a read without its route file
    _j(rt / "lone_mb_dsb_test11.read.json", dict(read, router_value=-1.0), mtime=T0 + 600)

    # probe: per-cell input directories (comma-separated) and a decision
    _j(out / "probe_20260103" / "prune.json",
       {"rule": "fin", "cells": {"ma_dsa": {"seeds": 2, "questions": 30,
                                            "dirs": f"{out / 'pf_20260101' / tag},{out / 'pf_20260101' / tag4}",
                                            "runs": {"w16": {"router_minus_fixed": 0.7}}}},
        "summary": {"w16": {"cells_positive": 1}}}, mtime=T0 + 700)
    _w(out / "probe_20260103" / "prune.log", "ok\n")
    # report-like JSON at top level
    _j(out / "status_table_20260101.json", {"summary": {"a": 1}, "cells": {"ma_dsa": {"v": 1}}})
    # old layout: LightEval shard directories directly under an experiment directory
    for k in (0, 1):
        _w(out / "oldarms_x" / f"modela_1b__dsa__shard{k}of2__s0" / "details" / "a" / "b" / "c" / "d" / "details_x.parquet",
           data=b"PAR1")
    _w(out / "oldarms_x" / "chain.log", "x\n")
    # many result JSON files deep in one directory: one report node for the directory
    for i in range(4):
        _j(out / "rs_root" / "run1" / "reads" / f"r{i}.json", {"summary": {"i": i}})
    _j(out / "rs_root" / "top_summary.json", {"summary": {"all": 1}})
    # logs only
    _w(out / "bench_20260105" / "run.log", "throughput\n")
    _w(out / "bench_20260105" / "run2.log", "throughput\n")
    # nothing recognisable
    _w(out / "weird_dir" / "blob.bin", data=b"\x00\x01")
    _w(out / "weird_dir" / "sub" / "w.pt", data=b"\x00")
    _w(out / "archive.tar.gz", data=b"\x1f\x8b")
    return out


@pytest.fixture()
def cfg():
    return json.loads(json.dumps(CFG))


@pytest.fixture()
def local_repo(tmp_path: pathlib.Path):
    repo = tmp_path / "repo"
    _j(repo / "tmp" / "irl" / "reads_20260101_0100.json", {
        "frozen|ma|dsa_test|11": {"router_value": 2.0, "fixed_value": 1.0, "missing_routed_answers": 0, "host": "box-a",
                                   "file": "v4_modela_1b_dsa_test_test11.read.json"},
        "v4|mb|dsb_test|12": {"router_value": -0.5, "fixed_value": 0.25, "missing_routed_answers": 0, "host": "box-c",
                               "file": "v4_modelb_2b_dsb_test_test12.read.json"}})
    _j(repo / "tmp" / "irl" / "reads_20260101_0200.json", {
        "v4|mb|dsb_test|12": {"router_value": -0.75, "fixed_value": 0.25, "missing_routed_answers": 0, "host": "box-c",
                               "file": "v4_modelb_2b_dsb_test_test12.read.json"}})
    _j(repo / "reports" / "artifacts" / "exp_one_20260101" / "summary.json", {"summary": {"gain": 0.5}, "n": 3})
    _w(repo / "reports" / "artifacts" / "exp_one_20260101" / "notes.txt", "x")
    _w(repo / "reports" / "artifacts" / "loose.log", "x")
    _w(repo / "reports" / "result_overview_20260101.md", "# Overview\n\n| cell | value |\n|---|---|\n| ma dsa | 1.0 |\n")
    _j(repo / "tmp" / "probe_a" / "res.json", {"cells": {"ma_dsa": {"x": 1}}})
    _j(repo / "tmp" / "probe_a" / "cfg.json", {"lr": 0.1})
    for i in range(60):
        _j(repo / "tmp" / "bulk" / f"f{i:03d}.json", {"summary": {"i": i}})
    return repo


JOURNAL = """# journal

## 2026-01-01 10:00 UTC first runs
- started gc_20260101/modela_1b_p2s3 and modela_1b_p2s4 on card 2; unit attpatt-sample-modela_1b-dsa_train-p2s3
- prefill pf_20260101/gc_20260101__modela_1b_p2s3__dsa_train done

## 2026-01-02 08:00 UTC router read
- 登记规则（看结果前写）：router − fixed > 0 → signal
- 结果（rt_20260101/v4_modela_1b_dsa_test_test1{1,2}.read.json）：路由 +2.0
- 判定：有信号
- also tmp/irl/reads_20260101_0200.json

## 2026-01-03 probe
- probe_20260103/prune.json written; nothing else matches xyz_unknown_dir
"""

ANALYSIS = """# analysis

## 2026-01-04 09:30 UTC — note on bench
- bench_20260105 has only logs
"""


@pytest.fixture()
def journals(tmp_path: pathlib.Path):
    a = _w(tmp_path / "j" / "log_a.md", JOURNAL)
    b = _w(tmp_path / "j" / "log_b.md", ANALYSIS)
    return [a, b]


def listing(root: pathlib.Path):
    out = []
    for dp, dn, fn in os.walk(root):
        for n in sorted(dn + fn):
            p = pathlib.Path(dp) / n
            st = p.lstat()
            out.append((str(p.relative_to(root)), st.st_size if p.is_file() else 0, st.st_mtime_ns))
    return sorted(out)


@pytest.fixture()
def snapshot():
    return listing


