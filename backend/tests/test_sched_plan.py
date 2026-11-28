"""Scheduler, first step: request check, host view (cards, hand chains), plan + dry-run of kind `generate`.

Synthetic names only (modela_1b, dsa_test, box-a).  The host view is built from given unit / process / nvidia-smi
lines (the I/O boundary); planner, settings card and report are the code under test, not stubbed."""
import json
import os
import pathlib
import sys

import pytest

from conftest import T0, _j, _w, run_dir
from flowgraph import scan_out
from flowgraph.sched import hosts, planner, report, request, settings

pytest.importorskip("pyarrow")
from test_prefill_check import ANS, OTHER, details, rescore, row  # noqa: E402

GC = "gcheck"            # generation root (stands for the project's greedy-check root)
PR = "prefix_root"       # prefill root

REQ = """---
kind: generate
models: [modela_1b]
suites: [dsa_test]
seeds: [11, 12, 13, 14, 15, 16]
arms_file: tmp/irl/arms_b0b1.txt
tag: "testb{seed}"
questions: all
prefill: true
engines: [box-a]
---
写入时间：2026-01-01 00:00 UTC

## 主判定
no judgment: data generation only

## 样本
modela_1b x dsa_test x seeds 11-16, arms b0 b1

## 预计
six answer sets and their prefills
"""


def _repo(root: pathlib.Path) -> pathlib.Path:
    """an AttPatt-like checkout: model table, dispatch file, arms file, launchers"""
    irl = root / "tmp" / "irl"
    _w(irl / "model_table.sh", "\n".join([
        "#!/bin/bash",
        "# scoring: lighteval tasks, extractive match",
        "MAXLEN=40960; MAXNEW=32768; TP=1; UTIL=0.92",
        "case $m in",
        "  # generation_config.json: T 0.7",
        "  modela_1b) MPATH=/models/modela",
        "             SAMPLING=(--temperature 0.7 --top-p 0.8) ;;",
        "  modelb_2b) MPATH=/models/modelb",
        "             SAMPLING=(--temperature 1.0)",
        "             MAXLEN=16384; MAXNEW=15872",
        "             export ATTPATT_ENABLE_THINKING=true ATTPATT_THINK_END='</think>' ;;",
        "esac",
    ]) + "\n")
    _w(irl / "dispatch.txt", "# engine and request seeds\nVENV=/venvs/box-a/py\nSAMPLE=1\nSEED_RULE=request\n")
    _w(irl / "arms_b0b1.txt", "b0=BaselineStrategy:EOS;b1=BaselineStrategy:EOS\n")
    _w(irl / "greedy_run.sh", "#!/bin/bash\nset -eu\nif [ \"${MODE:-greedy}\" = sample ]; then\n  DEC=sample\nfi\n")
    _w(irl / "prefill_chain.sh", "#!/bin/bash\n# prefix rescore chain\n")
    return root


def _cfg(cfg, repo: pathlib.Path) -> dict:
    cfg["this_machine"] = "box-a"
    cfg["scheduler"] = {
        "machine": "box-a", "pool": [2, 4, 5, 6], "max_cards": 4, "forbidden_cards": [0, 1, 3, 7], "free_mib": 500,
        "generate_root": GC, "prefill_root": PR, "dispatch_env": "tmp/irl/dispatch.txt",
        "model_table": "tmp/irl/model_table.sh", "generate_launcher": "tmp/irl/greedy_run.sh",
        "prefill_launcher": "tmp/irl/prefill_chain.sh", "attpatt_root": str(repo),
        "protected_units": ["attpatt-testb-card5x"], "protected_prefixes": ["attpatt-sample-", "attpatt-testb-"],
        "chain_scripts": ["gen_chain.sh", "prefill_chain.sh"], "card_first_scripts": ["one_card.sh"],
        "generate_chain_script": "gen_chain.sh", "prefill_chain_script": "prefill_chain.sh",
    }
    return cfg


def _prefill(out: pathlib.Path, run_rel: str, model: str, rows: int | None, done: bool = True, files: bool = True,
             base: str = PR):
    d = out / base / run_rel.replace("/", "__")
    tail = (f"[1/1] 100 tok/s; {rows} rows written\n" if rows is not None else "") + ("done\n" if done else "")
    import time as _t
    stamp = _t.strftime("%m-%d %H:%M:%S", _t.gmtime(T0 + 480))       # engine log line 120 s before the last write
    _w(d / f"log_{model}_0.txt", f"INFO {stamp} [core.py:1] engine start, cache /venvs/box-a/cache\n" + tail,
       mtime=T0 + 600)
    if files:
        _w(d / model / "rescore_0_0000.parquet", data=b"PAR1fakePAR1", mtime=T0 + 600)
    return d


@pytest.fixture()
def world(tmp_path, cfg):
    out = tmp_path / "out"
    repo = _repo(tmp_path / "attpatt")
    arms = "b0=BaselineStrategy:EOS;b1=BaselineStrategy:EOS"
    # 11: answers (LightEval details) + prefill whose rows were computed from these answers
    m11 = run_dir(out, GC, "modela_1b", "testb11", "dsa_test", 11, arms, mtime=T0 + 100)
    details(m11, ANS, shard="modela_1b__shard0of1__s11")
    d11 = _prefill(out, f"{GC}/modela_1b_testb11/dsa_test", "modela_1b", rows=4)     # scored in a single run: 4 rows written
    rescore(d11, [row(d, arm, t) for (d, arm), t in ANS.items()], sub="modela_1b")
    # 12: generation running (a launcher process names the run directory), no prefill
    run_dir(out, GC, "modela_1b", "testb12", "dsa_test", None, arms, census=False, mtime=T0 + 200)
    # 13, 14: nothing on disk; 13 is queued in a hand chain (generation and prefill)
    # 15: nothing on disk except a prefill output made from answers that are not on this machine
    _prefill(out, f"{GC}/modela_1b_testb15/dsa_test", "modela_1b", rows=None)
    # 16: answers from another engine at the planned path
    run_dir(out, GC, "modela_1b", "testb16", "dsa_test", 16, arms, venv="/elsewhere/venv/py", mtime=T0 + 300)
    c = _cfg(cfg, repo)
    op = out.as_posix()
    chain = (f"/usr/bin/bash -c ( bash tools/gen_chain.sh - 5 modela_1b:dsa_test:tmp/irl/arms_b0b1.txt:testb13:13; "
             f"bash tools/prefill_chain.sh - 5 {op}/{PR} modela_1b=/models/modela@40960 "
             f"{op}/{GC}/modela_1b_testb13/dsa_test )")
    running12 = f"bash tmp/irl/vec_screen.sh {op}/{GC}/modela_1b_testb12 modela_1b"
    host = hosts.HostView(
        units=[{"unit": "attpatt-testb-card5x", "active": "active", "cmd": chain},
               {"unit": "attpatt-sample-modela_1b-dsa_test-testb12", "active": "active", "cmd": running12},
               {"unit": "attpatt-other-thing", "active": "failed", "cmd": "bash x.sh"}],
        procs=[chain, running12],
        gpu_mem={0: 30000.0, 1: 100.0, 2: 200.0, 4: 21000.0, 5: 300.0, 6: 150.0},
        locked=set(), claims=set(), box_cap=4, box_held=1)
    return {"out": out, "repo": repo, "cfg": c, "host": host, "procs": [chain, running12], "tmp": tmp_path}


def _req(tmp_path, text=REQ) -> str:
    p = tmp_path / "req.md"
    p.write_text(text, encoding="utf-8", newline="\n")
    return str(p)


def _plan(world, text=REQ):
    req = request.load(_req(world["tmp"], text), world["cfg"], now="2026-01-02 00:00")
    g = scan_out.inventory(str(world["out"]), world["cfg"], adapter=None, proc_cmdlines=world["procs"],
                           check_prefill=planner.prefill_rels(req, world["cfg"]))
    return planner.plan_generate(req, g, world["host"], world["cfg"], str(world["out"]))


# ---------------------------------------------------------------------------------------------------- request
def test_request_ok_and_expands(world):
    req = request.load(_req(world["tmp"]), world["cfg"], now="2026-01-02 00:00")
    assert req.kind == "generate" and req.problems == []
    assert req.spec["seeds"] == [11, 12, 13, 14, 15, 16]
    assert len(req.sha256) == 64


@pytest.mark.parametrize("edit, msg", [
    (lambda t: t.replace("写入时间：2026-01-01 00:00 UTC\n", ""), "写入时间"),
    (lambda t: t.replace("## 样本\n", "## other\n"), "样本"),
    (lambda t: t.replace("2026-01-01 00:00", "2026-03-01 00:00"), "later"),
    (lambda t: t.replace("kind: generate", "kind: nonsense"), "kind"),
    (lambda t: t.replace("arms_b0b1.txt", "arms_missing.txt"), "arms_file"),
    (lambda t: t.replace("suites: [dsa_test]", "suites: [nosuch_test]"), "suite"),
    (lambda t: t.replace("models: [modela_1b]", "models: [nosuch]"), "model"),
    (lambda t: t.replace("engines: [box-a]", "engines: [box-a, box-b]"), "engine"),
    (lambda t: t.replace("questions: all", "questions: 50"), "questions"),
])
def test_request_problems(world, edit, msg):
    req = request.load(_req(world["tmp"], edit(REQ)), world["cfg"], now="2026-01-02 00:00")
    assert any(msg in p for p in req.problems), req.problems


def test_scheduler_config_is_checked(world):
    c = world["cfg"]
    assert request.config_problems(c) == []
    bad = json.loads(json.dumps(c))
    bad["scheduler"]["pool"] = [2, 3]
    assert any("forbidden" in p for p in request.config_problems(bad))
    bad = json.loads(json.dumps(c))
    bad["scheduler"]["max_cards"] = 5
    assert any("max_cards" in p for p in request.config_problems(bad))
    bad = json.loads(json.dumps(c))
    bad["scheduler"]["machine"] = "box-b"
    assert any("machine" in p for p in request.config_problems(bad))


# ---------------------------------------------------------------------------------------------------- host view
def test_cards_busy_reasons(world):
    cards = hosts.card_status(world["host"], world["cfg"])
    by = {c["card"]: c for c in cards}
    assert sorted(by) == [2, 4, 5, 6]                    # pool only, never 0 / 1 / 3 / 7
    assert by[2]["free"] and by[6]["free"]
    assert not by[4]["free"] and any("memory" in r for r in by[4]["reasons"])
    assert not by[5]["free"] and any("attpatt-testb-card5x" in r for r in by[5]["reasons"])


def test_cards_cap_and_locks(world):
    h = world["host"]
    h.locked = {6}
    h.box_held = 4
    by = {c["card"]: c for c in hosts.card_status(h, world["cfg"])}
    assert not by[6]["free"] and any("lock" in r for r in by[6]["reasons"])
    assert not by[2]["free"] and any("cap" in r for r in by[2]["reasons"])


def test_card_holding_scripts_come_from_the_config(world, monkeypatch):
    monkeypatch.delenv("ATTPATT_ROOT", raising=False)
    assert hosts.scripts(world["cfg"]) == (("gen_chain.sh", "prefill_chain.sh"), ("one_card.sh",))
    assert hosts.scripts({"scheduler": {}}) == ((), ())        # no config and no project: nothing holds a card
    ch, cf = hosts.scripts(world["cfg"])
    assert hosts.chain_cards("bash tools/gen_chain.sh unit-x 2,5 a:b:c:d:1", ch, cf) == {2, 5}
    assert hosts.chain_cards("bash tools/one_card.sh 6 m s", ch, cf) == {6}
    assert hosts.chain_cards("bash tools/other.sh - 4 x", ch, cf) == set()


def test_hand_chain_queue_parsed(world):
    q = hosts.hand_queue(world["host"], str(world["out"]), world["cfg"])
    gen = {(j["model"], j["suite"], j["tag"]): j for j in q["generate"]}
    assert gen[("modela_1b", "dsa_test", "testb13")]["unit"] == "attpatt-testb-card5x"
    assert gen[("modela_1b", "dsa_test", "testb13")]["card"] == 5
    assert gen[("modela_1b", "dsa_test", "testb13")]["seed"] == 13
    pf = {j["run"]: j for j in q["prefill"]}
    assert pf[f"{GC}/modela_1b_testb13/dsa_test"]["unit"] == "attpatt-testb-card5x"


def test_protected_units_listed(world):
    prot = hosts.protected(world["host"], world["cfg"])
    assert "attpatt-testb-card5x" in prot
    assert "attpatt-sample-modela_1b-dsa_test-testb12" in prot
    assert "attpatt-other-thing" not in prot            # not active


# ---------------------------------------------------------------------------------------------------- plan
def _items(p):
    return {(i["model"], i["suite"], i["seed"]): i for i in p["items"]}


def test_plan_states_per_seed(world):
    p = _plan(world)
    it = _items(p)
    assert len(it) == 6
    a = lambda k: it[("modela_1b", "dsa_test", k)]           # noqa: E731
    assert a(11)["answers"]["state"] == "done" and a(11)["prefill"]["state"] == "done"
    assert a(12)["answers"]["state"] == "running" and a(12)["prefill"]["state"] == "plan"
    assert a(13)["answers"]["state"] == "queued" and a(13)["answers"]["unit"] == "attpatt-testb-card5x"
    assert a(13)["prefill"]["state"] == "queued"
    assert a(14)["answers"]["state"] == "plan" and a(14)["prefill"]["state"] == "plan"
    assert a(15)["answers"]["state"] == "plan"
    assert a(15)["prefill"]["state"] == "conflict" and "not on this machine" in a(15)["prefill"]["reason"]
    assert a(16)["answers"]["state"] == "foreign" and "engine" in a(16)["answers"]["reason"]
    assert a(16)["prefill"]["state"] == "blocked"


def test_plan_arrows_and_dependencies(world):
    p = _plan(world)
    arrows = {a["id"]: a for a in p["arrows"]}
    gens = [a for a in p["arrows"] if a["type"] == "generate"]
    pres = [a for a in p["arrows"] if a["type"] == "prefill"]
    assert sorted(a["seed"] for a in gens) == [14, 15]
    assert sorted(a["seed"] for a in pres) == [12, 14]
    for a in p["arrows"]:
        assert a["gpu"] == 1 and a["questions"] == "all"
    pf14 = next(a for a in pres if a["seed"] == 14)
    g14 = next(a for a in gens if a["seed"] == 14)
    assert pf14["after"] == [g14["id"]]
    pf12 = next(a for a in pres if a["seed"] == 12)
    assert pf12["after"] == [] and "attpatt-sample-modela_1b-dsa_test-testb12" in pf12["waits_for"]
    assert g14["output"] == f"{GC}/modela_1b_testb14/dsa_test/modela_1b"
    assert g14["arms"] == {"b0": "BaselineStrategy:EOS", "b1": "BaselineStrategy:EOS"}
    assert g14["unit"] == "attpatt-sample-modela_1b-dsa_test-testb14"
    assert pf14["output"] == f"{PR}/{GC}__modela_1b_testb14__dsa_test"
    assert len(arrows) == len(p["arrows"])


def test_planned_id_matches_the_adopted_fingerprint(world):
    """the arrow a planned generate would have equals the inventory's arrow for the same finished run"""
    g = scan_out.inventory(str(world["out"]), world["cfg"], adapter=None, proc_cmdlines=world["procs"])
    req = request.load(_req(world["tmp"]), world["cfg"], now="2026-01-02 00:00")
    p = planner.plan_generate(req, g, world["host"], world["cfg"], str(world["out"]))
    ref = p["settings_key"]["modela_1b"]["key"]
    aid = planner.generate_arrow_id(g, "modela_1b", "dsa_test", 11, req, ref, world["cfg"])
    adopted = [a for a in g.arrows.values() if a.type == "generate"
               and any("modela_1b_testb11/dsa_test" in p for n in a.outputs for p in g.nodes[n].paths)]
    assert adopted and adopted[0].id == aid


def test_dry_run_writes_nothing(world, snapshot):
    path = _req(world["tmp"])                        # the request file is the test's input, written first
    before = snapshot(world["tmp"])
    req = request.load(path, world["cfg"], now="2026-01-02 00:00")
    g = scan_out.inventory(str(world["out"]), world["cfg"], adapter=None, proc_cmdlines=world["procs"])
    p = planner.plan_generate(req, g, world["host"], world["cfg"], str(world["out"]))
    text = report.dry_run_text(p)
    after = snapshot(world["tmp"])
    assert before == after
    assert "generate" in text and "prefill" in text


def test_settings_card_has_sources(world):
    card = settings.card("modela_1b", "dsa_test", world["cfg"])
    keys = {i["item"] for i in card}
    assert {"max_new_tokens", "sampling", "thinking", "decode", "scoring", "split", "dispatch", "request_seed"} <= keys
    by = {i["item"]: i for i in card}
    assert by["max_new_tokens"]["value"] == "32768" and by["max_new_tokens"]["source"].endswith("model_table.sh:3")
    assert "--temperature 0.7" in by["sampling"]["value"] and by["sampling"]["source"].endswith(":7")
    assert by["thinking"]["value"].startswith("off")
    assert by["split"]["value"] == "test"
    tb = {i["item"]: i for i in settings.card("modelb_2b", "dsa_test", world["cfg"])}
    assert tb["max_new_tokens"]["value"] == "15872" and tb["max_new_tokens"]["source"].endswith(":10")
    assert tb["thinking"]["value"].startswith("on")


def test_report_lists_every_item_and_card(world):
    p = _plan(world)
    text = report.dry_run_text(p)
    for k in (11, 12, 13, 14, 15, 16):
        assert f"testb{k}" in text
    assert "attpatt-testb-card5x" in text
    assert "model_table.sh:3" in text
    js = json.loads(report.dry_run_json(p))
    assert js["summary"]["generate"] == 2 and js["summary"]["prefill"] == 2
    assert js["summary"]["conflicts"] == 1                     # the orphan prefill of 15 (16 is foreign, not a conflict)


# ---------------------------------------------------------------------------------------------------- command line
def test_cli_plan_dry_run_prints_and_writes_nothing(world, snapshot, capsys):
    from flowgraph import cli
    path = _req(world["tmp"])
    cfgp = world["tmp"] / "cfg.json"
    cfgp.write_text(json.dumps(world["cfg"]), encoding="utf-8")
    host = world["tmp"] / "host.json"
    h = world["host"]
    host.write_text(json.dumps({"units": h.units, "procs": h.procs, "gpu_mem": {str(k): v for k, v in h.gpu_mem.items()},
                                "locked": [], "claims": [], "box_cap": 4, "box_held": 1}), encoding="utf-8")
    before = snapshot(world["tmp"])
    rc = cli.main(["plan", path, "--dry-run", "--config", str(cfgp), "--root", str(world["out"]),
                   "--host-json", str(host), "--now", "2026-01-02 00:00"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "ARROWS TO CREATE" in out and "testb14" in out
    assert snapshot(world["tmp"]) == before


def test_cli_plan_without_dry_run_is_refused(world, capsys):
    from flowgraph import cli
    path = _req(world["tmp"])
    cfgp = world["tmp"] / "cfg.json"
    cfgp.write_text(json.dumps(world["cfg"]), encoding="utf-8")
    rc = cli.main(["plan", path, "--config", str(cfgp), "--root", str(world["out"])])
    assert rc == 2
    assert "dry-run" in capsys.readouterr().err


def test_resumed_prefill_counts_rows_from_parquet_and_is_not_an_estimate(world):
    """a resumed prefill logs '0 rows written' although every row is there: the rows come from the parquet parts
    (done when they match), and its wall time (engine start only) is no estimate"""
    _prefill(world["out"], f"{GC}/modela_1b_testb11/dsa_test", "modela_1b", rows=0, files=False)
    p = _plan(world)
    it = _items(p)[("modela_1b", "dsa_test", 11)]
    assert it["prefill"]["state"] == "done" and it["prefill"]["rows"] == 4
    pf = next(a for a in p["arrows"] if a["type"] == "prefill" and a["seed"] == 14)
    assert pf["estimate"]["seconds"] is None


def test_prefill_estimate_uses_measured_prefill_of_same_model_and_suite(world):
    p = _plan(world)
    pf = next(a for a in p["arrows"] if a["type"] == "prefill" and a["seed"] == 14)
    assert pf["estimate"]["source"] != "no measurement"
    assert pf["estimate"]["seconds"] == 120


def test_estimate_prefers_runs_with_the_same_arms(world):
    run_dir(world["out"], GC, "modela_1b", "wide9", "dsa_test", 9, "b0=x;b1=x;p2=y;p3=z", mtime=T0 + 900)
    p = _plan(world)
    g14 = next(a for a in p["arrows"] if a["type"] == "generate" and a["seed"] == 14)
    assert "modela_1b_testb11" in g14["estimate"]["source"]


def test_settings_key_reported_for_the_request_runs(world):
    p = _plan(world)
    k = p["settings_key"]["modela_1b"]
    assert k["request_runs"] and sum(k["request_runs"].values()) == 1      # testb11 (testb16 is another engine)


def test_conflict_names_the_engine_found_in_a_prefill_log(world):
    d = world["out"] / PR / f"{GC}__modela_1b_testb15__dsa_test"
    log = d / "log_modela_1b_0.txt"
    log.write_text("INFO load from /elsewhere/venv/cache\n" + log.read_text(encoding="utf-8"), encoding="utf-8")
    p = _plan(world)
    it = _items(p)[("modela_1b", "dsa_test", 15)]
    assert "box-b" in it["prefill"]["reason"]


def test_hand_chain_prefill_into_an_existing_output_is_a_conflict(world):
    # the prefill rescore resumes from parquet parts already in its output directory (keyed by question, arm and
    # action, not by the answer text), so a hand chain that will prefill new answers into a directory made from other
    # answers keeps the old rows: reported as a conflict naming the unit, not as plain queued
    op = world["out"].as_posix()
    chain15 = (f"/usr/bin/bash -c ( bash tools/gen_chain.sh - 6 modela_1b:dsa_test:tmp/irl/arms_b0b1.txt:testb15:15; "
               f"bash tools/prefill_chain.sh - 6 {op}/{PR} modela_1b=/models/modela@40960 "
               f"{op}/{GC}/modela_1b_testb15/dsa_test )")
    world["host"].units.append({"unit": "attpatt-testb-card6x", "active": "active", "cmd": chain15})
    world["procs"].append(chain15)
    p = _plan(world)
    it = _items(p)[("modela_1b", "dsa_test", 15)]
    assert it["answers"]["state"] == "queued"
    assert it["prefill"]["state"] == "conflict"
    assert "attpatt-testb-card6x" in it["prefill"]["reason"] and "resume" in it["prefill"]["reason"]
    assert it["prefill"]["unit"] == "attpatt-testb-card6x"
    assert p["summary"]["conflicts"] >= 1


def test_hand_chain_prefill_into_an_output_without_rows_stays_queued(world):
    # an earlier attempt that wrote no parquet part leaves nothing to resume from: the chain starts fresh
    op = world["out"].as_posix()
    d = world["out"] / PR / f"{GC}__modela_1b_testb15__dsa_test"
    for f in (d / "modela_1b").iterdir():
        f.unlink()
    chain15 = (f"/usr/bin/bash -c ( bash tools/gen_chain.sh - 6 modela_1b:dsa_test:tmp/irl/arms_b0b1.txt:testb15:15; "
               f"bash tools/prefill_chain.sh - 6 {op}/{PR} modela_1b=/models/modela@40960 "
               f"{op}/{GC}/modela_1b_testb15/dsa_test )")
    world["host"].units.append({"unit": "attpatt-testb-card6x", "active": "active", "cmd": chain15})
    world["procs"].append(chain15)
    it = _items(_plan(world))[("modela_1b", "dsa_test", 15)]
    assert it["prefill"]["state"] == "queued" and it["prefill"]["unit"] == "attpatt-testb-card6x"
    assert "no rows" in it["prefill"]["note"]


# ---------------------------------------------------------------------------------------------------- rows vs answers
NEW = "prefix_new"       # the new prefill base (the old one, PR, is only adopted from, never written)


def _other_rows_11(world):
    d = world["out"] / PR / f"{GC}__modela_1b_testb11__dsa_test"
    rescore(d, [row(x, arm, t) for (x, arm), t in OTHER.items()], sub="modela_1b")
    return d


def _new_base(world):
    world["cfg"]["scheduler"]["prefill_root"] = NEW
    world["cfg"]["scheduler"]["prefill_roots_adopt"] = [PR]


def test_inventory_check_marks_rows_from_other_answers_failed(world):
    _other_rows_11(world)
    g = scan_out.inventory(str(world["out"]), world["cfg"], adapter=None, proc_cmdlines=world["procs"],
                           check_prefill=True)
    n = next(n for n in g.nodes.values() if n.kind == "prefill" and "testb11" in n.label)
    assert n.status == "failed"
    assert any("rows from other answers" in i for i in n.issues)
    assert n.metrics["prefill_check"]["verdict"] == "mismatch" and n.metrics["prefill_check"]["mismatched"] == 2
    # without the check the node keeps its file-based status
    g0 = scan_out.inventory(str(world["out"]), world["cfg"], adapter=None, proc_cmdlines=world["procs"])
    assert next(n for n in g0.nodes.values() if n.kind == "prefill" and "testb11" in n.label).status == "ok"


def test_prefill_done_only_when_its_rows_match_the_answers(world):
    it = _items(_plan(world))[("modela_1b", "dsa_test", 11)]
    assert it["prefill"]["state"] == "done" and it["prefill"]["check"]["verdict"] == "match"
    assert it["prefill"]["rows"] == 4 and it["prefill"]["answers"] == 4
    _other_rows_11(world)
    it = _items(_plan(world))[("modela_1b", "dsa_test", 11)]
    assert it["prefill"]["state"] != "done"


def test_non_matching_prefill_is_planned_into_the_new_base(world, snapshot):
    _new_base(world)
    _other_rows_11(world)
    before = snapshot(world["out"])
    p = _plan(world)
    it = _items(p)
    assert it[("modela_1b", "dsa_test", 11)]["prefill"]["state"] == "plan"
    assert "rows from other answers" in it[("modela_1b", "dsa_test", 11)]["prefill"]["old"][0]["reason"]
    pres = {a["seed"]: a for a in p["arrows"] if a["type"] == "prefill"}
    assert pres[11]["output"] == f"{NEW}/{GC}__modela_1b_testb11__dsa_test"
    assert all(a["output"].startswith(NEW + "/") for a in pres.values())
    # the orphan prefill of 15 (answers not here) is never written: its new prefill goes to the new base after the
    # planned generation
    assert it[("modela_1b", "dsa_test", 15)]["prefill"]["state"] == "plan"
    assert pres[15]["after"] and pres[15]["output"].startswith(NEW + "/")
    assert snapshot(world["out"]) == before


def test_matching_old_prefill_is_adopted_and_the_new_base_is_preferred(world):
    _new_base(world)
    it = _items(_plan(world))[("modela_1b", "dsa_test", 11)]
    assert it["prefill"]["state"] == "done" and it["prefill"]["path"].startswith(PR + "/")
    # a matching prefill in the new base wins over the old one
    _other_rows_11(world)
    new_dir = _prefill(world["out"], f"{GC}/modela_1b_testb11/dsa_test", "modela_1b", rows=None, base=NEW)
    rescore(new_dir, [row(d, arm, t) for (d, arm), t in ANS.items()], sub="modela_1b")
    p = _plan(world)
    it = _items(p)[("modela_1b", "dsa_test", 11)]
    assert it["prefill"]["state"] == "done" and it["prefill"]["path"].startswith(NEW + "/")
    g = scan_out.inventory(str(world["out"]), world["cfg"], adapter=None, proc_cmdlines=world["procs"])
    ids = [n.id for n in g.nodes.values() if n.kind == "prefill" and "testb11" in n.label]
    assert len(ids) == 2 and len(set(ids)) == 2                  # same run, two bases: two nodes


def test_answers_from_another_engine_are_kept_as_foreign_and_not_reused(world):
    p = _plan(world)
    it = _items(p)[("modela_1b", "dsa_test", 16)]
    assert it["answers"]["state"] == "foreign" and "box-b" in it["answers"]["reason"]
    assert it["prefill"]["state"] == "blocked" and "foreign" in it["prefill"]["reason"]
    assert not [a for a in p["arrows"] if a["seed"] == 16]
    assert p["summary"]["states"]["answers"].get("foreign") == 1


def test_prefill_check_command_lists_every_directory(world, capsys, snapshot):
    from flowgraph import cli
    _new_base(world)
    _other_rows_11(world)
    path = _req(world["tmp"])
    cfgp = world["tmp"] / "cfg.json"
    cfgp.write_text(json.dumps(world["cfg"]), encoding="utf-8")
    js = world["tmp"] / "check.json"
    before = snapshot(world["out"])
    rc = cli.main(["prefill-check", path, "--config", str(cfgp), "--root", str(world["out"]), "--json", str(js),
                   "--now", "2026-01-02 00:00"])
    out = capsys.readouterr().out
    assert rc == 0 and snapshot(world["out"]) == before
    rows = json.loads(js.read_text(encoding="utf-8"))["dirs"]
    by = {(r["seed"], r["base"]): r for r in rows}
    assert by[(11, PR)]["verdict"] == "mismatch" and by[(11, PR)]["mismatched"] == 2
    assert by[(15, PR)]["verdict"] == "no_answers"
    assert (12, PR) not in by                                    # no directory: not listed as checked
    assert "mismatch" in out and "no_answers" in out


def _census(model_dir: pathlib.Path, n_in: int, n_out: int, n: int = 4):
    import pyarrow as pa
    import pyarrow.parquet as pq
    pq.write_table(pa.table({"key": [f"k{i}" for i in range(n)], "arm": ["b0", "b1"] * (n // 2),
                             "n_in": [n_in] * n, "n_out": [n_out] * n}), str(model_dir / "census.parquet"))


def test_prefill_estimate_from_the_measured_speed_of_the_same_model_on_another_suite(world):
    """no single-pass prefill of this model and suite on this engine: tokens to score (census n_in + answer tokens up
    to the cut) / the measured speed of the model's latest single-pass prefill on another suite, plus that run's
    start-up time"""
    out = world["out"]
    log11 = out / PR / f"{GC}__modela_1b_testb11__dsa_test" / "log_modela_1b_0.txt"
    log11.write_text("INFO load from /elsewhere/venv/cache\n" + log11.read_text(encoding="utf-8"), encoding="utf-8")
    _census(out / GC / "modela_1b_testb11" / "dsa_test" / "modela_1b", n_in=20, n_out=50)
    m9 = run_dir(out, GC, "modela_1b", "testb9", "dsb_test", 9, "b0=x;b1=x", mtime=T0 + 50)
    details(m9, ANS, shard="modela_1b__shard0of1__s9")
    _census(m9, n_in=10, n_out=300)
    d9 = _prefill(out, f"{GC}/modela_1b_testb9/dsb_test", "modela_1b", rows=None)
    stamp = __import__("time").strftime("%m-%d %H:%M:%S", __import__("time").gmtime(T0 + 480))
    _w(d9 / "log_modela_1b_0.txt", f"INFO {stamp} [core.py:1] engine start, cache /venvs/box-a/cache\n"
                                     "[4/4] 100 tok/s; 4 rows written\ndone\n",
       mtime=T0 + 600)
    rescore(d9, [row(x, arm, t) for (x, arm), t in ANS.items()], sub="modela_1b")
    world["cfg"]["scheduler"]["prefix_tokens"] = 128
    p = _plan(world)
    pf = next(a for a in p["arrows"] if a["type"] == "prefill" and a["seed"] == 14)
    # source: 4 x (10 + 128) = 552 tokens at 100 tok/s = 5.52 s of 120 s wall -> 114.48 s start-up;
    # target (census of seed 11, same model and suite): 4 x (20 + 50) = 280 tokens -> 2.8 s + 114.48 s
    assert pf["estimate"]["seconds"] == 117, pf["estimate"]
    assert "tok/s" in pf["estimate"]["source"] and "modela_1b_testb9" in pf["estimate"]["source"]


def test_prefill_estimate_needs_a_log_that_names_this_engine(world):
    """a prefill log without any known venv / cache prefix may come from another machine with the same layout"""
    d = world["out"] / PR / f"{GC}__modela_1b_testb11__dsa_test"
    log = d / "log_modela_1b_0.txt"
    log.write_text(log.read_text(encoding="utf-8").replace("/venvs/box-a/", "/somewhere/"), encoding="utf-8")
    p = _plan(world)
    pf = next(a for a in p["arrows"] if a["type"] == "prefill" and a["seed"] == 14)
    assert pf["estimate"]["seconds"] is None


def test_prefill_estimate_skips_other_engines_and_resumed_runs(world):
    d = world["out"] / PR / f"{GC}__modela_1b_testb11__dsa_test"
    log = d / "log_modela_1b_0.txt"
    log.write_text("INFO load from /elsewhere/venv/cache\n" + log.read_text(encoding="utf-8"), encoding="utf-8")
    p = _plan(world)
    pf = next(a for a in p["arrows"] if a["type"] == "prefill" and a["seed"] == 14)
    assert pf["estimate"]["seconds"] is None                     # the only measured prefill was made on box-b


def _chain_into_new_base(world, since: float):
    """a hand chain that prefills seed 11 into the output base (as a manual chain started with the new base)"""
    op = world["out"].as_posix()
    cmd = (f"/usr/bin/bash -c ( bash tools/prefill_chain.sh - 4 {op}/{NEW} modela_1b=/models/modela@40960 "
           f"{op}/{GC}/modela_1b_testb11/dsa_test )")
    world["host"].units.append({"unit": "attpatt-testb-pf4x", "active": "active", "cmd": cmd, "since": since})
    return world["out"] / NEW / f"{GC}__modela_1b_testb11__dsa_test"


def test_half_written_output_of_a_hand_chain_is_running_not_a_conflict(world):
    """a directory the chain created after it started is its work in progress; one that was there before it started
    holds rows the chain would resume from (conflict)"""
    _new_base(world)
    _other_rows_11(world)
    d = _chain_into_new_base(world, since=T0 + 1000)
    _w(d / "log_modela_1b_0.txt", "INFO engine start\n[2/4] 100 tok/s, writer queue 0\n", mtime=T0 + 1100)
    rescore(d, [row(x, arm, t) for (x, arm), t in list(ANS.items())[:2]], sub="modela_1b")
    os.utime(d / "modela_1b" / "rescore_0_0000.parquet", (T0 + 1100, T0 + 1100))
    it = _items(_plan(world))[("modela_1b", "dsa_test", 11)]
    assert it["prefill"]["state"] == "running" and it["prefill"]["unit"] == "attpatt-testb-pf4x", it["prefill"]
    world["host"].units[-1]["since"] = T0 + 5000                  # the same rows, but older than the chain
    it = _items(_plan(world))[("modela_1b", "dsa_test", 11)]
    assert it["prefill"]["state"] == "conflict"
