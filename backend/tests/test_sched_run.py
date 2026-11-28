"""Scheduler, real path: submit (catalog-backed, never twice), run (card selection, waits_for, executor, validation of
the outputs, failures / blocked dependents, no automatic retry, IDLE line), status / retry / cancel, restart recovery.

The GPU executor is a real fake (tests/fake_prefill.py, a real process writing a real rescore set); the process backend
is real (local: setsid + pid + rc; systemd: a real `sudo systemd-run`, only on the experiment machine with
FLOWGRAPH_SYSTEMD=1).  Synthetic names only."""
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="process backend is POSIX (runs in CI and on the experiment machine)")

from test_sched_plan import GC, NEW, PR, REQ, _new_base, _other_rows_11, _req, world  # noqa: E402,F401
from conftest import _w  # noqa: E402
from flowgraph.sched import hosts, runner, settings, store  # noqa: E402

FAKE = str(pathlib.Path(__file__).with_name("fake_prefill.py"))
REQ3 = REQ.replace("seeds: [11, 12, 13, 14, 15, 16]", "seeds: [11, 12, 13]")
NOW = 1_800_000_000.0


def _setup(world, mode="ok", sleep=0.0):
    _new_base(world)
    _other_rows_11(world)
    s = world["cfg"]["scheduler"]
    s.update(work_dir=str(world["tmp"] / "work"), backend="local", unit_prefix="attpatt-flowtest-",
             claim_grace_s=180, idle_alarm_s=600,
             executors={"prefill": {"argv": [sys.executable, FAKE, "{run_dir}", "{out_dir}", "{model}", mode, str(sleep)],
                                    "env": {"FAKE_CARD": "{card}"}, "cwd": "{attpatt_root}"}})
    return _req(world["tmp"], REQ3)


def _submit(world, path, now=NOW):
    return runner.submit(path, world["cfg"], str(world["out"]), world["host"], now=now,
                         req_now="2026-01-02 00:00")


def _once(world, allow_gpu=True, now=NOW):
    return runner.run_once(world["cfg"], str(world["out"]), world["host"], allow_gpu=allow_gpu, now=now)


def _store(world):
    return store.Store(os.path.join(world["cfg"]["scheduler"]["work_dir"], "sched.sqlite"))


def _by_seed(world):
    return {a["seed"]: a for a in _store(world).arrows()}


def _wait_ended(world, arrow_id, timeout=60):
    be = runner.backend_of(world["cfg"])
    unit = _store(world).arrow(arrow_id)["unit"]
    t = time.time()
    while be.is_active(unit):
        assert time.time() - t < timeout, "fake executor did not end"
        time.sleep(0.1)


# ---------------------------------------------------------------------------------------------------- submit
def test_submit_records_the_planned_arrows_once(world):
    path = _setup(world)
    r = _submit(world, path)
    assert sorted(a["seed"] for a in _store(world).arrows()) == [11, 12]
    assert r["new"] == 2 and r["existing"] == 0
    r2 = _submit(world, path)
    assert r2["new"] == 0 and r2["existing"] == 2
    assert len(_store(world).arrows()) == 2
    a = _by_seed(world)[11]
    assert a["state"] == "planned" and a["output"] == f"{NEW}/{GC}__modela_1b_testb11__dsa_test"
    assert _store(world).request(r["request"])["sha256"]


def test_submit_refuses_a_request_with_problems_or_generate_arrows(world):
    _setup(world)
    bad = _req(world["tmp"], REQ3.replace("## 样本\n", "## other\n"))
    with pytest.raises(runner.Refused, match="样本"):
        _submit(world, bad)
    gen = _req(world["tmp"], REQ)                          # seeds 14, 15 need new generations
    with pytest.raises(runner.Refused, match="generate"):
        _submit(world, gen)
    assert not os.path.exists(os.path.join(world["cfg"]["scheduler"]["work_dir"], "sched.sqlite")) \
        or _store(world).arrows() == []


# ---------------------------------------------------------------------------------------------------- dispatch
def test_ready_prefill_goes_to_a_free_card_with_record_first(world):
    _submit(world, _setup(world, sleep=0.5))
    r = _once(world)
    a = _by_seed(world)
    assert [d["seed"] for d in r["dispatched"]] == [11]
    assert a[11]["state"] in ("submitted", "running") and a[11]["card"] == 2 and a[11]["attempts"] == 1
    assert a[11]["unit"] == "attpatt-flowtest-" + a[11]["id"][2:14]
    p = json.loads((pathlib.Path(a[11]["dir"]) / "params.json").read_text(encoding="utf-8"))
    assert p["env"]["FAKE_CARD"] == "2"
    assert p["argv"][3].endswith(f"{NEW}/{GC}__modela_1b_testb11__dsa_test")
    assert "$" not in json.dumps(p)
    assert a[12]["state"] == "planned" and "attpatt-sample-modela_1b-dsa_test-testb12" in r["waiting"][a[12]["id"]]
    assert _store(world).claims(NOW)[2] == a[11]["id"]


def test_max_dispatch_limits_one_round(world):
    """the GPU smoke: one arrow on one card even when more are ready and more cards are free"""
    _submit(world, _setup(world, sleep=0.5))
    world["host"].units[1]["active"] = "inactive"
    _w(world["out"] / GC / "modela_1b_testb12" / "dsa_test" / "modela_1b" / "census.parquet", data=b"PAR1fakePAR1")
    r = runner.run_once(world["cfg"], str(world["out"]), world["host"], allow_gpu=True, now=NOW, max_dispatch=1)
    assert len(r["dispatched"]) == 1 and any("max-dispatch" in x for x in r["not_dispatched"])
    _wait_ended(world, r["dispatched"][0]["id"])


def test_allow_gpu_0_dispatches_nothing(world):
    _submit(world, _setup(world))
    r = _once(world, allow_gpu=False)
    assert r["dispatched"] == [] and _by_seed(world)[11]["state"] == "planned"


def test_finished_prefill_is_done_only_when_its_rows_match(world):
    _submit(world, _setup(world, mode="ok"))
    _once(world)
    aid = _by_seed(world)[11]["id"]
    _wait_ended(world, aid)
    r = _once(world, now=NOW + 30)
    a = _store(world).arrow(aid)
    assert a["state"] == "done", a
    assert a["check"]["verdict"] == "match" and a["check"]["rows"] == 4
    assert [f["id"] for f in r["finished"]] == [aid]
    assert 2 not in _store(world).claims(NOW + 30)
    assert (world["out"] / NEW / f"{GC}__modela_1b_testb11__dsa_test" / "modela_1b").is_dir()
    assert (world["out"] / PR / f"{GC}__modela_1b_testb11__dsa_test").is_dir()            # old dir untouched


@pytest.mark.parametrize("mode, why", [("wrong", "rows from other answers"), ("norows", "no rescore rows"),
                                       ("fail", "rc 3")])
def test_failures_are_recorded_and_never_retried_automatically(world, mode, why):
    _submit(world, _setup(world, mode=mode))
    _once(world)
    aid = _by_seed(world)[11]["id"]
    _wait_ended(world, aid)
    _once(world, now=NOW + 30)
    a = _store(world).arrow(aid)
    assert a["state"] == "failed" and why in a["reason"], a
    r = _once(world, now=NOW + 400)
    assert r["dispatched"] == [] and _store(world).arrow(aid)["attempts"] == 1
    if mode == "fail":
        assert "fake engine failed" in a["log_tail"]
    runner.retry(world["cfg"], aid, reason="fixed the fake")
    a = _store(world).arrow(aid)
    assert a["state"] == "planned" and a["attempts"] == 1 and "fixed the fake" in a["retry_reasons"][0]


def test_dependents_of_a_failed_arrow_are_blocked(world):
    _submit(world, _setup(world, mode="fail"))
    st = _store(world)
    a11 = _by_seed(world)[11]
    st.add_arrows(a11["request"], [dict(a11, id="a_dependent00000", seed=99, after=[a11["id"]], output="x/y")], NOW)
    _once(world)
    _wait_ended(world, a11["id"])
    _once(world, now=NOW + 30)
    d = _store(world).arrow("a_dependent00000")
    assert d["state"] == "blocked" and a11["id"] in d["reason"]
    runner.retry(world["cfg"], a11["id"], reason="again")
    assert _store(world).arrow("a_dependent00000")["state"] == "planned"


# ---------------------------------------------------------------------------------------------------- cards
def test_own_claim_keeps_a_card_for_the_grace_time_and_the_flow_cap_holds(world):
    _submit(world, _setup(world, sleep=30))
    st = _store(world)
    st.claim(2, "a_someoneelse0000", NOW - 100)               # own claim 100 s old: card 2 still taken
    _once(world)
    assert _by_seed(world)[11]["card"] == 6
    cards = {c["card"]: c for c in runner.cards(world["cfg"], world["host"], st, NOW)}
    assert not cards[2]["free"] and any("claim" in x for x in cards[2]["reasons"])
    assert not cards[6]["free"]                                 # the running arrow's own card
    later = {c["card"]: c for c in runner.cards(world["cfg"], world["host"], st, NOW + 200)}
    assert later[2]["free"]
    world["cfg"]["scheduler"]["max_cards"] = 1                  # one flow arrow on a card already: no second one
    world["host"].units[1]["active"] = "inactive"               # seed 12's generation ended and its census is there
    _w(world["out"] / GC / "modela_1b_testb12" / "dsa_test" / "modela_1b" / "census.parquet", data=b"PAR1fakePAR1")
    r = _once(world, now=NOW + 200)
    assert r["dispatched"] == [] and "flow cap" in " ".join(r["not_dispatched"])
    runner.backend_of(world["cfg"]).stop(_store(world).arrow(_by_seed(world)[11]["id"])["unit"])


def test_busy_cards_by_memory_lock_protected_chain_and_box_cap(world):
    _setup(world)
    h = world["host"]
    h.locked = {6}
    st_cards = {c["card"]: c for c in runner.cards(world["cfg"], h, None, NOW)}
    assert st_cards[2]["free"]
    assert not st_cards[4]["free"]                              # memory
    assert not st_cards[5]["free"]                              # named by the protected hand chain
    assert not st_cards[6]["free"]                              # lock held
    h.box_held = 4
    assert not any(c["free"] for c in runner.cards(world["cfg"], h, None, NOW))


def test_waits_for_units_and_unfinished_answers(world):
    _submit(world, _setup(world, sleep=0))
    a12 = _by_seed(world)[12]
    r = _once(world)
    assert "attpatt-sample-modela_1b-dsa_test-testb12" in r["waiting"][a12["id"]]
    world["host"].units[1]["active"] = "inactive"               # the generation unit ended, but no census yet
    r = _once(world, now=NOW + 10)
    assert "no census" in r["waiting"][a12["id"]]
    m12 = world["out"] / GC / "modela_1b_testb12" / "dsa_test" / "modela_1b"
    _w(m12 / "census.parquet", data=b"PAR1fakePAR1")
    r = _once(world, now=NOW + 20)
    assert a12["id"] in [d["id"] for d in r["dispatched"]]


def _chain_gen12(world, card: int):
    """seed 12's answers queued in a generation chain on `card` (the sample unit not started yet)"""
    world["host"].units[1]["active"] = "inactive"
    world["procs"].remove(world["host"].procs[1])
    world["host"].procs = list(world["procs"])
    chain = (f"/usr/bin/bash -c bash tools/gen_chain.sh - {card} modela_1b:dsa_test:tmp/irl/arms_b0b1.txt:testb12:12 "
             "modela_1b:dsa_test:tmp/irl/arms_b0b1.txt:testb14:14")
    world["host"].units.append({"unit": "attpatt-testb-gen2x", "active": "active", "cmd": chain, "since": NOW - 3600})
    world["procs"].append(chain)
    world["host"].procs.append(chain)


def test_ready_per_answer_and_never_on_a_card_a_chain_is_about_to_reuse(world):
    """the arrow is ready once its own answer is finished (its sample unit ended, census written), not when the whole
    generation chain ends; but in the ~10 s between two samples of the chain its card shows no memory and no lock,
    and the chain still names it: the scheduler must not take it"""
    path = _setup(world, sleep=0.5)
    _chain_gen12(world, card=2)
    _submit(world, path)
    a12 = _by_seed(world)[12]
    assert "attpatt-testb-gen2x" in a12["waits_for"]
    m12 = world["out"] / GC / "modela_1b_testb12" / "dsa_test" / "modela_1b"
    _w(m12 / "census.parquet", data=b"PAR1fakePAR1")           # sample 12 done; the chain goes on to 14 on card 2
    world["host"].gpu_mem[2] = 0.0
    world["host"].gpu_mem[6] = 20000.0                         # the only other pool card is busy
    world["host"].locked = set()
    r = _once(world)
    assert a12["id"] not in r["waiting"], r["waiting"].get(a12["id"])          # ready: no wait for the whole chain
    assert all(d["card"] != 2 for d in r["dispatched"])
    cards = {c["card"]: c for c in r["cards"]}
    assert not cards[2]["free"] and any("attpatt-testb-gen2x" in x for x in cards[2]["reasons"])
    assert any("no free pool card" in x for x in r["not_dispatched"])
    world["host"].gpu_mem[6] = 100.0                           # card 6 frees up: the arrows go there, not to 2
    r = _once(world, now=NOW + 5)
    assert r["dispatched"] and all(d["card"] == 6 for d in r["dispatched"])
    _wait_ended(world, r["dispatched"][0]["id"])


def test_idle_line_after_ten_minutes_with_nothing_ready(world, ):
    _setup(world)
    log = pathlib.Path(world["cfg"]["scheduler"]["work_dir"]) / "logs" / "sched.log"
    _once(world, now=NOW)
    assert "IDLE" not in (log.read_text(encoding="utf-8") if log.exists() else "")
    _once(world, now=NOW + 601)
    text = log.read_text(encoding="utf-8")
    assert "IDLE card 2" in text and "IDLE card 6" in text and "nothing ready" in text
    n = text.count("IDLE card 2")
    _once(world, now=NOW + 700)                                 # at most one line per card per 10 minutes
    assert log.read_text(encoding="utf-8").count("IDLE card 2") == n


def test_output_made_outside_the_scheduler_is_waited_for_then_adopted(world):
    """a hand chain writes a planned arrow's output (the coordinator started it by hand): never a target; while the
    chain is active the arrow waits, afterwards it is adopted as done when its rows match"""
    _submit(world, _setup(world))
    a11 = _by_seed(world)[11]
    op = world["out"].as_posix()
    world["host"].units.append({"unit": "attpatt-testb-pf4x", "active": "active", "since": NOW - 50,
                                "cmd": f"bash tools/prefill_chain.sh - 4 {op}/{NEW} modela_1b=/models/modela@40960 "
                                       f"{op}/{GC}/modela_1b_testb11/dsa_test"})
    out = world["out"] / a11["output"]
    r = _once(world)                                            # queued in the chain, not written yet
    assert r["dispatched"] == [] and "attpatt-testb-pf4x" in r["waiting"][a11["id"]]
    from test_prefill_check import ANS, rescore, row
    rescore(out, [row(d, arm, t) for (d, arm), t in list(ANS.items())[:2]], sub="modela_1b")     # half-written
    r = _once(world, now=NOW + 10)
    assert r["dispatched"] == [] and "being written" in r["waiting"][a11["id"]]
    subprocess.run([sys.executable, FAKE, str(world["out"] / GC / "modela_1b_testb11" / "dsa_test"), str(out),
                    "modela_1b", "ok"], check=True, capture_output=True)
    _once(world, now=NOW + 30)                                  # finished and matching: adopted, chain still active
    b = _store(world).arrow(a11["id"])
    assert b["state"] == "done" and "adopted" in b["reason"] and b["attempts"] == 0
    assert b["check"]["verdict"] == "match"


def test_output_made_outside_with_other_rows_is_never_written(world):
    _submit(world, _setup(world))
    a11 = _by_seed(world)[11]
    out = world["out"] / a11["output"]
    subprocess.run([sys.executable, FAKE, str(world["out"] / GC / "modela_1b_testb11" / "dsa_test"), str(out),
                    "modela_1b", "wrong"], check=True, capture_output=True)
    r = _once(world)
    assert r["dispatched"] == [] and "move it aside" in r["waiting"][a11["id"]]
    assert _store(world).arrow(a11["id"])["state"] == "planned"


# ---------------------------------------------------------------------------------------------------- restart
def test_a_record_without_a_unit_after_a_crash_is_failed_not_resubmitted(world):
    _submit(world, _setup(world))
    st = _store(world)
    a = _by_seed(world)[11]
    st.mark_submitted(a["id"], 2, "attpatt-flowtest-" + a["id"][2:14], NOW)   # record written, then the crash
    r = _once(world, now=NOW + 30)
    b = _store(world).arrow(a["id"])
    assert b["state"] == "failed" and "never started" in b["reason"]
    assert r["dispatched"] == [] and b["attempts"] == 1


def test_scheduler_killed_mid_run_does_not_submit_twice(world):
    path = _setup(world, sleep=3)
    _submit(world, path)
    cfgp = world["tmp"] / "cfg.json"
    cfgp.write_text(json.dumps(world["cfg"]), encoding="utf-8")
    h = world["host"]
    hostp = world["tmp"] / "host.json"
    hostp.write_text(json.dumps({"units": h.units, "procs": h.procs, "gpu_mem": {str(k): v for k, v in h.gpu_mem.items()},
                                 "locked": [], "claims": [], "box_cap": 4, "box_held": 1}), encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(pathlib.Path(__file__).resolve().parents[1]))
    p = subprocess.Popen([sys.executable, "-m", "flowgraph", "run", "--config", str(cfgp), "--root", str(world["out"]),
                          "--host-json", str(hostp), "--allow-gpu", "1", "--interval", "0.2"], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t = time.time()
    units = pathlib.Path(world["cfg"]["scheduler"]["work_dir"]) / "units"
    while _by_seed(world)[11]["state"] == "planned" or not any(units.glob("*.pid")):   # record written, unit started
        assert time.time() - t < 30
        time.sleep(0.1)
    p.kill()                                                    # (a kill between the two: see the test above)
    p.wait()
    a = _by_seed(world)[11]
    assert a["state"] in ("submitted", "running") and a["attempts"] == 1
    _once(world, now=NOW + 1)                                   # restart while the unit still runs
    assert _store(world).arrow(a["id"])["attempts"] == 1
    _wait_ended(world, a["id"])
    _once(world, now=NOW + 60)
    b = _store(world).arrow(a["id"])
    assert b["state"] == "done" and b["attempts"] == 1


# ---------------------------------------------------------------------------------------------------- status / cancel
def test_status_and_cancel(world):
    r = _submit(world, _setup(world, sleep=30))
    _once(world)
    s = runner.status(world["cfg"], world["host"], NOW)
    assert s["arrows"]["planned"] == 1 and s["arrows"]["submitted"] + s["arrows"]["running"] == 1
    runner.cancel(world["cfg"], r["request"], stop=False)
    a = _by_seed(world)
    assert a[12]["state"] == "cancelled"
    assert runner.backend_of(world["cfg"]).is_active(a[11]["unit"])       # not stopped without --stop
    runner.cancel(world["cfg"], r["request"], stop=True)
    _wait_ended(world, a[11]["id"])


def test_loop_logs_a_failed_round_and_stops_after_five_in_a_row(world, monkeypatch):
    _setup(world)
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("host read broke")
    monkeypatch.setattr(runner, "run_once", boom)
    rc = runner.run(world["cfg"], str(world["out"]), lambda: world["host"], allow_gpu=True, interval=0)
    assert rc == 1 and len(calls) == 5
    log = (pathlib.Path(world["cfg"]["scheduler"]["work_dir"]) / "logs" / "sched.log").read_text(encoding="utf-8")
    assert log.count("ERROR round") == 5 and "host read broke" in log and "stopping after 5" in log
    assert "last ERROR" in runner.brief(world["cfg"])


def test_status_brief_one_line_summary(world):
    """for a watcher with one ssh call: counts per state, running arrows with cards, the last IDLE line, failures"""
    _submit(world, _setup(world, mode="fail", sleep=1))
    _once(world)
    a11 = _by_seed(world)[11]
    b = runner.brief(world["cfg"])
    assert "planned 1" in b and ("running 1" in b or "submitted 1" in b)
    assert f"{a11['id']} card 2" in b and "last IDLE: none" in b and "failed: none" in b
    _wait_ended(world, a11["id"])
    _once(world, now=NOW + 30)
    world["host"].units[1]["active"] = "inactive"
    _once(world, now=NOW + 700)                                 # card 6 idle (12 waits for its census) ...
    _once(world, now=NOW + 1400)                                # ... for more than 10 minutes
    b = runner.brief(world["cfg"])
    assert "failed 1" in b and f"{a11['id']}: rc 3" in b and "running: none" in b
    assert "last IDLE: [" in b and "IDLE card" in b
    assert b.count("\n") <= 1


# ---------------------------------------------------------------------------------------------------- executor, systemd
def test_executor_runs_the_params_and_writes_rc_and_log(tmp_path):
    from flowgraph.sched import executor
    d = tmp_path / "arrow"
    d.mkdir()
    (d / "params.json").write_text(json.dumps({"argv": [sys.executable, "-c", "import os,sys; print(os.getcwd()); "
                                                        "print(os.environ['X']); sys.exit(4)"],
                                               "env": {"X": "hello"}, "cwd": str(tmp_path)}), encoding="utf-8")
    rc = executor.main([str(d)])
    assert rc == 4 and (d / "rc").read_text().strip() == "4"
    log = (d / "run.log").read_text(encoding="utf-8")
    assert "hello" in log and str(tmp_path) in log


def test_systemd_command_line_has_no_dollar_and_the_required_flags():
    be = runner.SystemdBackend({"scheduler": {"run_as": "runner1", "python": "/venv/bin/python", "code_dir": "/code"}})
    argv = be.argv("attpatt-flow-abc", "/work/arrows/a_abc")
    assert argv[:2] == ["sudo", "systemd-run"]
    assert "--uid=runner1" in argv and "--gid=runner1" in argv and "--collect" in argv and "--unit=attpatt-flow-abc" in argv
    assert argv[-4:] == ["/venv/bin/python", "-m", "flowgraph.sched.executor", "/work/arrows/a_abc"]
    assert not any("$" in x for x in argv)
    with pytest.raises(ValueError):
        be.argv("attpatt-flow-x", "/work/$HOME")


def test_model_spec_from_the_model_table(world):
    spec, src = settings.model_spec("modela_1b", world["cfg"])
    assert spec == "modela_1b=/models/modela@40960" and src == "tmp/irl/model_table.sh:6,3"
    spec_b, src_b = settings.model_spec("modelb_2b", world["cfg"])
    assert spec_b == "modelb_2b=/models/modelb@16384" and src_b == "tmp/irl/model_table.sh:8,10"


def test_default_prefill_executor_is_the_manual_chain_command(world):
    _setup(world)
    world["cfg"]["scheduler"].pop("executors")
    p = runner.prefill_params(world["cfg"], str(world["out"]), {"input": f"{GC}/modela_1b_testb11/dsa_test",
                                                               "output": f"{NEW}/{GC}__modela_1b_testb11__dsa_test",
                                                               "model": "modela_1b"}, card=4)
    assert p["argv"] == ["bash", "tmp/irl/v100_answer_rescore.sh", "4",
                         str(world["out"] / NEW / f"{GC}__modela_1b_testb11__dsa_test"), "0/1", "--actions", "own",
                         "--max-answer-tokens", "128", "--prompt-stats", "--", "modela_1b=/models/modela@40960"]
    assert p["env"] == {"RESCORE_ROOT": str(world["out"] / GC / "modela_1b_testb11" / "dsa_test"),
                        "JOBLOG": str(world["out"] / NEW / "jobs.log")}
    assert p["cwd"] == world["cfg"]["scheduler"]["attpatt_root"]


@pytest.mark.skipif(os.environ.get("FLOWGRAPH_SYSTEMD") != "1" or not os.environ.get("FLOWGRAPH_RUN_AS"), reason="real sudo systemd-run only on the machine")
def test_real_systemd_cpu_arrow(world):
    _submit(world, _setup(world, sleep=1))
    s = world["cfg"]["scheduler"]
    s.update(backend="systemd", python=sys.executable, code_dir=str(pathlib.Path(__file__).resolve().parents[1]),
             run_as=os.environ["FLOWGRAPH_RUN_AS"])
    _once(world)
    a = _by_seed(world)[11]
    assert a["unit"].startswith("attpatt-flowtest-")
    _wait_ended(world, a["id"], timeout=120)
    _once(world, now=NOW + 60)
    b = _store(world).arrow(a["id"])
    assert b["state"] == "done", b
    r = subprocess.run(["systemctl", "show", "-p", "LoadState", "--value", a["unit"] + ".service"],
                       capture_output=True, text=True)
    assert r.stdout.strip() in ("not-found", "")                       # --collect: nothing left behind
