"""Scheduler helpers against the AttPatt checkout (skipped without ATTPATT_ROOT) and the live host view (skipped
unless FLOWGRAPH_LIVE=1 with FLOWGRAPH_LOCKS_DIR and FLOWGRAPH_POOL set; read-only: systemctl list / show, /proc,
nvidia-smi query, flock probe)."""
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
