"""Local repository: foreign reads (numbers only), artifact and report nodes, bulk directories folded."""
from flowgraph import scan_local


def test_foreign_reads_latest_snapshot_wins(local_repo, cfg):
    g = scan_local.inventory(str(local_repo), cfg)
    reads = [n for n in g.nodes.values() if n.kind == "read"]
    by_file = {n.label: n for n in reads}
    mb = by_file["v4_modelb_2b_dsb_test_test12"]
    assert mb.status == "foreign" and mb.machine == "box-c"
    assert mb.metrics["router_value"] == -0.75
    assert mb.partition["model"] == "modelb_2b" and mb.partition["dataset"] == "dsb" and mb.partition["seeds"] == [12]
    assert any("reads_20260101_0200.json" in p for p in mb.paths)


def test_reads_from_this_machine_are_kept_for_dedup(local_repo, cfg):
    g = scan_local.inventory(str(local_repo), cfg)
    ma = [n for n in g.nodes.values() if n.label == "v4_modela_1b_dsa_test_test11"][0]
    assert ma.machine == "box-a"


def test_artifacts_reports_and_tmp(local_repo, cfg):
    g = scan_local.inventory(str(local_repo), cfg)
    labels = {n.label: n for n in g.nodes.values()}
    art = labels["reports/artifacts/exp_one_20260101"]
    assert art.kind == "report" and art.status == "foreign"
    assert art.metrics.get("n") == 3
    assert labels["reports/result_overview_20260101.md"].kind == "report"
    assert "tmp/probe_a/res.json" in labels
    assert "tmp/probe_a/cfg.json" not in labels           # no result keys
    bulk = labels["tmp/bulk"]
    assert bulk.metrics["files"] == 60


def test_local_inventory_is_reproducible(local_repo, cfg, snapshot):
    before = snapshot(local_repo)
    a = scan_local.inventory(str(local_repo), cfg).to_dict()
    b = scan_local.inventory(str(local_repo), cfg).to_dict()
    assert a == b
    assert snapshot(local_repo) == before
