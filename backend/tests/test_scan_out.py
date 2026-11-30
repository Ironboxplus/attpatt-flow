"""Inventory of an output tree: known layouts, unclassified with reasons, read-only, reproducible."""
import json

from flowgraph import scan_out


def _inv(out_tree, cfg, **kw):
    return scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=kw.pop("proc_cmdlines", []), **kw)


def _by_label(g, kind):
    return {n.label: n for n in g.nodes.values() if n.kind == kind}


def test_inventory_is_read_only_and_reproducible(out_tree, cfg, snapshot):
    before = snapshot(out_tree)
    a = _inv(out_tree, cfg).to_dict()
    b = _inv(out_tree, cfg).to_dict()
    after = snapshot(out_tree)
    assert before == after
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_answers_nodes_partition_and_status(out_tree, cfg):
    g = _inv(out_tree, cfg)
    ans = _by_label(g, "answers")
    n = ans["modela_1b_p2s3/dsa_train"]
    assert n.partition == {"model": "modela_1b", "dataset": "dsa", "split": "train", "seeds": [3], "range": "all"}
    assert n.status == "ok" and n.machine == "box-a"
    assert sorted(n.arms) == ["b0", "b1", "p2"]
    assert ans["modelb_2b_r7s2/dsb_plabel"].machine == "box-b"
    assert ans["modelb_2b_r7s2/dsb_plabel"].arms == ["b0", "b1", "r7"]
    assert ans["modelb_2b_old/dsb_plabel"].status == "legacy"
    assert ans["modela_1b_testb11/dsa_test"].partition["split"] == "test"
    partial = ans["modela_1b_testb12/dsa_test"]
    assert partial.status == "partial" and any("census" in i for i in partial.issues)


def test_running_detected_from_process_command_lines(out_tree, cfg):
    cmd = f"bash vec_screen.sh {out_tree}/gc_20260101/modela_1b_testb12 modela_1b"
    g = _inv(out_tree, cfg, proc_cmdlines=[cmd])
    assert _by_label(g, "answers")["modela_1b_testb12/dsa_test"].status == "running"


def test_seed_stacks_share_a_group(out_tree, cfg):
    ans = _by_label(_inv(out_tree, cfg), "answers")
    assert ans["modela_1b_p2s3/dsa_train"].group == ans["modela_1b_p2s4/dsa_train"].group
    assert ans["modela_1b_p2s3/dsa_train"].group != ans["modela_1b_testb11/dsa_test"].group


def test_generate_arrow_from_qset(out_tree, cfg):
    g = _inv(out_tree, cfg)
    n = _by_label(g, "answers")["modela_1b_p2s3/dsa_train"]
    gen = [a for a in g.arrows.values() if n.id in a.outputs]
    assert len(gen) == 1 and gen[0].type == "generate" and gen[0].edge_source == "structural"
    assert g.nodes[gen[0].inputs[0]].kind == "qset"
    assert gen[0].start == "2026-01-02T03:04:05Z" and gen[0].end == "2026-01-02T04:05:06Z"


def test_prefill_linked_to_its_run_and_failed_without_rows(out_tree, cfg):
    g = _inv(out_tree, cfg)
    pf = _by_label(g, "prefill")
    ok = pf["gc_20260101__modela_1b_p2s3__dsa_train"]
    assert ok.status == "ok"
    src = [a for a in g.arrows.values() if ok.id in a.outputs][0]
    assert src.type == "prefill"
    assert g.nodes[src.inputs[0]].label == "modela_1b_p2s3/dsa_train"
    bad = pf["gc_20260101__modela_1b_p2s4__dsa_train"]
    assert bad.status == "failed" and any("no rescore rows" in i for i in bad.issues)


def test_prompt_tail_nodes(out_tree, cfg):
    g = _inv(out_tree, cfg)
    pt = _by_label(g, "ptail")
    n = pt["ptail_20260102/ma_dsa"]
    assert n.partition["model"] == "modela_1b" and n.partition["dataset"] == "dsa"
    assert n.status == "ok"


def test_router_routing_read_chain(out_tree, cfg):
    g = _inv(out_tree, cfg)
    reads = _by_label(g, "read")
    r = reads["v4_modela_1b_dsa_test_test11"]
    assert r.metrics["router_value"] == 2.0
    assert r.metrics["router_minus_fixed"] == 1.0
    assert r.metrics["insert_share"] == 0.5
    assert r.partition["model"] == "modela_1b" and r.partition["split"] == "test" and r.partition["seeds"] == [11]
    into = [a for a in g.arrows.values() if r.id in a.outputs][0]
    assert into.type == "read"
    kinds = sorted(g.nodes[i].kind for i in into.inputs)
    assert "routing" in kinds
    routing = next(g.nodes[i] for i in into.inputs if g.nodes[i].kind == "routing")
    route_arrow = [a for a in g.arrows.values() if routing.id in a.outputs][0]
    assert route_arrow.type == "route"
    router = next(g.nodes[i] for i in route_arrow.inputs if g.nodes[i].kind == "router")
    train = [a for a in g.arrows.values() if router.id in a.outputs][0]
    assert train.type == "train_router"
    assert sorted(g.nodes[i].label for i in train.inputs) == [
        "gc_20260101__modela_1b_p2s3__dsa_train", "gc_20260101__modela_1b_p2s4__dsa_train"]
    # routed answers joined by the naming convention, marked as such
    conv = [a for a in g.arrows.values() if a.type == "read" and a.edge_source == "convention"]
    assert conv and any(g.nodes[i].label == "modela_1b_v4r11/dsa_test" for a in conv for i in a.inputs)


def test_routed_run_found_by_the_assign_file_its_log_records(out_tree, cfg):
    """plan 7.7: a routed run whose name does not follow the routing's name (method routers write <cell>.route.json and
    <cell>.assign.json); its routed.log records the assignment file it ran, which belongs to a routing node"""
    from conftest import _j, _w
    ins = out_tree / "ins_20260102"
    route = {"method": "InsMKL-v1 (w70)", "candidates": ["p2"], "tau": 0.1, "choices": {"q1": None},
             "train_npz": str(ins / "repr" / "ma_dsa.npz")}
    _j(ins / "ma_dsa.route.json", route)
    _j(ins / "ma_dsa.assign.json", {"q1": ["p2s0"]})
    _j(ins / "ma_dsa.read.json", {"router_value": 0.5, "fixed_value": 0.25, "missing_routed_answers": 0})
    rs = out_tree / "gc_20260101" / "modela_1b_insmkl1_r11" / "dsa_test"
    _w(rs / "arms.txt", "b0=x; p2s0=<eos>")
    _j(rs / "assign.json", {"q1": ["p2s0"]})
    _w(rs / "routed.log", f"[2026-01-02 03:04:05] routed test run: modela_1b dsa_test seed 11 gpu 5 arms {rs / 'arms.txt'} "
                          f"assign {ins / 'ma_dsa.assign.json'}\n[2026-01-02 03:14:05] routed test run exit 0\n")
    # a per-seed assignment file of the same routing (<cell>.assign_s12.json)
    _j(ins / "ma_dsa.assign_s12.json", {"q1": []})
    r12 = out_tree / "gc_20260101" / "modela_1b_insmkl2_r12" / "dsa_test"
    _w(r12 / "arms.txt", "b0=x; p2s0=<eos>")
    _j(r12 / "assign.json", {"q1": []})
    _w(r12 / "routed.log", f"routed test run: modela_1b dsa_test seed 12 assign {ins / 'ma_dsa.assign_s12.json'}\n")
    g = _inv(out_tree, cfg)
    run12 = _by_label(g, "answers")["modela_1b_insmkl2_r12/dsa_test"]
    made12 = [a for a in g.arrows.values() if run12.id in a.outputs][0]
    assert [g.nodes[i].kind for i in made12.inputs] == ["routing"]
    run = _by_label(g, "answers")["modela_1b_insmkl1_r11/dsa_test"]
    made = [a for a in g.arrows.values() if run.id in a.outputs][0]
    assert made.type == "generate_routed" and len(made.inputs) == 1
    routing = g.nodes[made.inputs[0]]
    assert routing.kind == "routing" and "ins_20260102/ma_dsa.route.json" in routing.paths
    assert not any("not found" in i for i in run.issues)
    read = _by_label(g, "read")["ma_dsa"]
    into = [a for a in g.arrows.values() if read.id in a.outputs][0]
    assert run.id in into.inputs and routing.id in into.inputs


def test_router_trained_on_test_data_is_flagged(out_tree, cfg):
    g = _inv(out_tree, cfg)
    flagged = [n for n in g.nodes.values() if n.kind == "router" and any("test-side" in i for i in n.issues)]
    assert len(flagged) == 1


def test_read_without_route_is_kept_with_issue(out_tree, cfg):
    reads = _by_label(_inv(out_tree, cfg), "read")
    lone = reads["lone_mb_dsb_test11"]
    assert lone.partition["model"] == "modelb_2b" and lone.partition["dataset"] == "dsb"
    assert any("route" in i for i in lone.issues)


def test_probe_inputs_from_cells(out_tree, cfg):
    g = _inv(out_tree, cfg)
    pr = _by_label(g, "probe")["probe_20260103/prune.json"]
    into = [a for a in g.arrows.values() if pr.id in a.outputs][0]
    assert into.type == "probe"
    assert sorted(g.nodes[i].label for i in into.inputs) == [
        "gc_20260101__modela_1b_p2s3__dsa_train", "gc_20260101__modela_1b_p2s4__dsa_train"]
    assert "modela_1b|dsa" in pr.metrics.get("cells", {})


def test_screens_reports_notes_and_unclassified(out_tree, cfg):
    g = _inv(out_tree, cfg)
    screens = _by_label(g, "screen")
    assert "gc_20260101/ma_dsa_stage1_pick.json" in screens
    assert screens["gc_20260101/ma_dsa_stage1_pick.json"].partition["model"] == "modela_1b"
    assert "gc_20260101/ma_dsa_p2_holdout_read.json" in screens
    assert "status_table_20260101.json" in _by_label(g, "report")
    assert "bench_20260105" in _by_label(g, "note")
    unc = _by_label(g, "unclassified")
    assert set(unc) >= {"weird_dir", "archive.tar.gz"}
    assert all(n.issues for n in unc.values())
    assert any(".pt" in i or ".bin" in i for i in unc["weird_dir"].issues)


def test_old_shard_layout_becomes_one_answers_node(out_tree, cfg):
    ans = _by_label(_inv(out_tree, cfg), "answers")
    n = ans["oldarms_x/modela_1b__dsa__s0"]
    assert n.partition["model"] == "modela_1b" and n.partition["dataset"] == "dsa" and n.partition["seeds"] == [0]
    assert n.metrics["shards"] == 2 and n.status == "legacy"


def test_deep_result_json_folded_per_directory(out_tree, cfg):
    rep = _by_label(_inv(out_tree, cfg), "report")
    assert rep["rs_root/run1/reads"].metrics["files"] == 4
    assert "rs_root/top_summary.json" in rep
    assert not any(k.startswith("rs_root/run1/reads/") for k in rep)


def test_every_top_level_item_is_accounted_for(out_tree, cfg):
    g = _inv(out_tree, cfg)
    tops = {p.name for p in out_tree.iterdir()}
    covered = set()
    for n in g.nodes.values():
        for p in n.paths:
            covered.add(p.split("/")[0])
    assert tops <= covered


def test_events_cover_nodes_and_arrows(out_tree, cfg):
    g = _inv(out_tree, cfg)
    kinds = {e["kind"] for e in g.events}
    assert {"node", "arrow_start", "arrow_end", "read"} <= kinds
    assert g.events == sorted(g.events, key=lambda e: (e["time"], e["kind"], e["ref"]))
