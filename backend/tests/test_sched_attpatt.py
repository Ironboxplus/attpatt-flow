"""Scheduler helpers against the AttPatt checkout (skipped without ATTPATT_ROOT) and the live host view (skipped
unless FLOWGRAPH_LIVE=1 with FLOWGRAPH_LOCKS_DIR and FLOWGRAPH_POOL set; read-only: systemctl list / show, /proc,
nvidia-smi query, flock probe)."""
import glob
import os
import sys

import pytest

ROOT = os.environ.get("ATTPATT_ROOT")
need_root = pytest.mark.skipif(not ROOT or not os.path.isfile(os.path.join(ROOT or "", "expc", "machines.py")),
                               reason="needs ATTPATT_ROOT (the AttPatt checkout)")


@need_root
def test_chain_cards_same_as_expc():
    sys.path.insert(0, ROOT)
    from expc import machines  # type: ignore
    from flowgraph.sched import hosts
    ch, cf = machines.CHAIN_SCRIPTS, machines.CARD_FIRST
    lines = [f"bash tmp/irl/{ch[0]} - 4 m:s:tmp/irl/a.txt:testb13:13",
             f"/usr/bin/bash -c ( bash tmp/irl/{ch[-1]} - 6 /o/p m=/x@40960 /o/r/s ) >> /o/log 2>&1",
             f"bash tmp/irl/{cf[0]} 2 m s",
             f"bash tmp/irl/{ch[0]} unit-x 2,5 a:b:c:d:1",
             "python other.py 3"]
    for line in lines:
        assert hosts.chain_cards(line, tuple(ch), tuple(cf)) == machines.chain_cards(line), line
    assert hosts.scripts({"scheduler": {"attpatt_root": ROOT}}) == (tuple(ch), tuple(cf))


@need_root
def test_env_sha_same_as_expc(tmp_path):
    sys.path.insert(0, ROOT)
    from expc import combos  # type: ignore
    from flowgraph.sched import settings
    q = tmp_path / "d.txt"
    q.write_text("# c\nB=2\nA=1\n", encoding="utf-8")
    assert settings.env_sha(str(q)) == combos.env_sha(str(q))
    irl = os.path.join(ROOT, "tmp", "irl")
    for f in sorted(os.listdir(irl)):
        if f.startswith("dispatch_env") and f.endswith(".txt"):
            p = os.path.join(irl, f)
            assert settings.env_sha(p) == combos.env_sha(p), f


def _collect_vs_ours(answers_dir):
    sys.path.insert(0, ROOT)
    from tmp.irl import answer_rescore  # type: ignore
    from flowgraph import prefill_check
    shards = sorted(glob.glob(os.path.join(str(answers_dir), "gen", "*")))
    theirs = {}
    for x in answer_rescore.collect(shards)[0]:
        theirs.setdefault((x["key"], x["arm"]), []).append(x["out"])
    ours, _ = prefill_check.run_answers(str(answers_dir))
    return theirs, ours


@need_root
def test_answer_keys_same_as_the_rescore_collect(tmp_path):
    """the validator's (key, arm) -> answer tokens equals the rescore's own collect() (the rows it keys)"""
    pytest.importorskip("pandas")
    from test_prefill_check import ANS, details
    a = tmp_path / "m"
    details(a, ANS)
    theirs, ours = _collect_vs_ours(a)
    assert ours == theirs and len(ours) == 4


@pytest.mark.skipif(not os.environ.get("FLOWGRAPH_LIVE_ANSWERS") or not ROOT,
                    reason="needs FLOWGRAPH_LIVE_ANSWERS (a real answers directory) and ATTPATT_ROOT")
def test_answer_keys_same_as_the_rescore_collect_on_a_real_run():
    theirs, ours = _collect_vs_ours(os.environ["FLOWGRAPH_LIVE_ANSWERS"])
    assert ours == theirs and len(ours) > 0


@need_root
def test_model_spec_same_as_expc_model_table():
    """the prefill executor's name=path@maxlen equals expc.machines.model_table for every model of the table"""
    sys.path.insert(0, ROOT)
    from expc import machines  # type: ignore
    from flowgraph.sched import settings
    cfg = {"scheduler": {"attpatt_root": ROOT, "model_table": "tmp/irl/v100_screen_arms.sh"}}
    table = machines.model_table(os.path.join(ROOT, "tmp", "irl", "v100_screen_arms.sh"))
    for m, v in table.items():
        assert settings.model_spec(m, cfg)[0] == f"{m}={v['path']}@{v['max_model_len']}", m
    assert {"qwen3_4b", "gemma4_e4b", "qwen25_7b", "qwen35_4b"} <= set(table)


@need_root
def test_gate_same_as_fallback():
    from flowgraph.sched import request
    texts = ["写入时间：2026-01-01 00:00 UTC\n## 主判定\nx\n## 样本\ny\n## 预计\nz\n",
             "## 主判定\nx\n## 样本\n\n## 预计\nz\n"]
    for t in texts:
        assert len(request.gate_problems(t, ROOT)) == len(request.gate_problems(t, None))


@pytest.mark.skipif(os.environ.get("FLOWGRAPH_LIVE") != "1" or sys.platform == "win32",
                    reason="live host view only on the experiment machine (FLOWGRAPH_LIVE=1)")
def test_live_host_view_reads_only():
    from flowgraph.sched import hosts
    pool = [int(c) for c in os.environ["FLOWGRAPH_POOL"].split(",")]
    cfg = {"scheduler": {"pool": pool, "locks_dir": os.environ["FLOWGRAPH_LOCKS_DIR"], "free_mib": 500,
                         "attpatt_root": ROOT}}
    h = hosts.HostView.collect(cfg)
    assert h.errors == []
    assert set(h.gpu_mem) >= set(pool)
    assert [c["card"] for c in hosts.card_status(h, cfg)] == pool
