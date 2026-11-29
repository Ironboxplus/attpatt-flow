"""Experiment grouping: one card = one experiment across models x datasets x seeds (synthetic graphs only)."""
import json

from flowgraph import build, experiments, export, scan_local, scan_out, settings
from flowgraph import model as M

CFG = {
    "models": {"modela_1b": ["ma"], "modelb_2b": ["mb"], "mx3_1b": ["mx3"], "mx35_1b": ["mx35"]},
    "suites": {"dsa_train": {"dataset": "dsa", "split": "train"}, "dsa_test": {"dataset": "dsa", "split": "test"},
               "dsb_plabel": {"dataset": "dsb", "split": "train"}, "dsb_test": {"dataset": "dsb", "split": "test"}},
    "cells": {"models": ["modela_1b", "modelb_2b"], "datasets": ["dsa", "dsb"]},
}


F = settings.field
# a complete setting per kind (plan 7.4: the experiment key is the setting); tests about the path key ask for {}
DEFAULT_SETTING = {
    "answers": {"arms": F(["BaselineStrategy:EOS ×2"], "a.txt"), "decode": F("sample", "r.json"),
                "sampling": F("model", "r.json"), "max_new_tokens": F(32768, "r.json"),
                "template": F({"system_prompt": None}, "r.json")},
    "prefill": {"actions": F("own", "p.parquet"), "answer_tokens": F(128, "p.parquet"),
                "prompt_stats": F(True, "p.parquet")},
    "router": {"method": F("v4", "x"), "feature_set": F("dec", "x"), "learner": F("ridge", "x"), "rule": F("fin", "x")},
    "probe": {"name": F("prune", "x")},
}


def node(kind, path, model=None, dataset=None, split=None, seeds=None, status="ok", label=None, setting=None, **kw):
    part = M.partition(model, dataset, split, seeds)
    nid = M.plain_id(kind, "t", path)
    s = DEFAULT_SETTING.get(kind, {}) if setting is None else setting
    return M.Node(id=nid, kind=kind, label=label or path, partition=part, paths=[path] if path else [],
                  status=status, setting=dict(s), **kw)


def graph(*nodes, arrows=()):
    g = M.Graph()
    for n in nodes:
        g.add_node(n)
    for a in arrows:
        g.add_arrow(a)
    return g


def exp_of(res, n):
    return next(e for e in res["experiments"] if n.id in e["members"])


def test_same_pattern_other_model_dataset_seed_is_one_experiment():
    a = node("answers", "gc_20260101/modela_1b_p2s3/dsa_train/modela_1b", "modela_1b", "dsa", "train", [3])
    b = node("answers", "gc_20260101/modelb_2b_p2s4/dsb_plabel/modelb_2b", "modelb_2b", "dsb", "train", [4])
    c = node("answers", "gc_20260101/mb_p2s5/dsb_plabel/modelb_2b", "modelb_2b", "dsb", "train", [5])
    res = experiments.group(graph(a, b, c), CFG)
    ea = exp_of(res, a)
    assert ea is exp_of(res, b) is exp_of(res, c)
    assert ea["key"].startswith("sig:answers:")                 # plan 7.4: the key is the setting, not the path
    assert experiments.key_of(a, CFG) == "answers:gc_20260101/{M}_p2s{seed}/{D}/{M}"   # still the fallback key
    assert ea["id"].startswith("e_")


def test_other_run_root_same_setting_is_merged_unread_is_not():
    # plan 7.4 flipped the old path rule: the same setting in another run root is the same experiment
    a = node("answers", "gc_20260101/modela_1b_p2s3/dsa_train/modela_1b", "modela_1b", "dsa", "train", [3])
    b = node("answers", "gc_20260202/modela_1b_p2s3/dsa_train/modela_1b", "modela_1b", "dsa", "train", [3])
    res = experiments.group(graph(a, b), CFG)
    assert exp_of(res, a) is exp_of(res, b)
    assert len(exp_of(res, a)["member_marks"]) == 1            # same cell + seed: one copy counted
    # without a readable setting a node is not merged into the signed experiment of the same path pattern
    c = node("answers", "gc_20260101/modela_1b_p2s4/dsa_train/modela_1b", "modela_1b", "dsa", "train", [4], setting={})
    res = experiments.group(graph(a, c), CFG)
    assert exp_of(res, c)["id"] != exp_of(res, a)["id"]
    assert exp_of(res, c)["setting_complete"] is False


def test_kind_is_part_of_the_key():
    a = node("answers", "gc/modela_1b_s3/dsa_train", "modela_1b", "dsa", "train", [3])
    b = node("prefill", "gc/modela_1b_s3/dsa_train", "modela_1b", "dsa", "train", [3])
    res = experiments.group(graph(a, b), CFG)
    assert exp_of(res, a)["id"] != exp_of(res, b)["id"]


def test_model_name_prefix_of_another_is_not_replaced():
    a = node("routing", "rt/mx35_dsa_testb11.route.json", "mx35_1b", "dsa", "test", [11])
    b = node("routing", "rt/mx3_dsa_testb11.route.json", "mx3_1b", "dsa", "test", [11])
    # a node of mx3 whose path names the other model: "mx3" must not match inside "mx35"
    c = node("routing", "rt/mx35_dsa_x.route.json", "mx3_1b", "dsa", "test", [11])
    assert experiments.key_of(a, CFG) == experiments.key_of(b, CFG) == "routing:rt/{M}_{D}_testb{seed}.route.json"
    assert experiments.key_of(c, CFG) == "routing:rt/mx35_{D}_x.route.json"


def test_seed_matches_whole_number_fragments_only():
    a = node("answers", "gc/modela_1b_s11/x_s1", "modela_1b", "dsa", "train", [1])
    assert experiments.key_of(a, CFG) == "answers:gc/{M}_s11/x_s{seed}"
    # the seed is the rightmost occurrence in a segment: p2s2 and p2s5 are the same recipe
    b = node("answers", "gc/modela_1b_p2s2/dsa_train", "modela_1b", "dsa", "train", [2])
    c = node("answers", "gc/modela_1b_p2s5/dsa_train", "modela_1b", "dsa", "train", [5])
    assert experiments.key_of(b, CFG) == experiments.key_of(c, CFG) == "answers:gc/{M}_p2s{seed}/{D}"
    # digits inside a longer number are never a seed
    d = node("answers", "gc_20261127/modela_1b_r12s0/dsa_train", "modela_1b", "dsa", "train", [2])
    assert experiments.key_of(d, CFG) == "answers:gc_20261127/{M}_r12s0/{D}"


def test_coverage_missing_partial_failed_running():
    ns = [
        node("answers", "gc/modela_1b_t{}/dsa_test".replace("{}", str(s)), "modela_1b", "dsa", "test", [s])
        for s in (11, 12)
    ] + [
        node("answers", "gc/modela_1b_t11/dsb_test", "modela_1b", "dsb", "test", [11], status="partial"),
        node("answers", "gc/modela_1b_t12/dsb_test", "modela_1b", "dsb", "test", [12], status="running"),
        node("answers", "gc/modelb_2b_t11/dsa_test", "modelb_2b", "dsa", "test", [11], status="failed",
             issues=["log says done but no rows"]),
        node("answers", "gc/mx3_1b_t11/dsa_test", "mx3_1b", "dsa", "test", [11]),
    ]
    res = experiments.group(graph(*ns), CFG)
    assert len(res["experiments"]) == 1
    e = res["experiments"][0]
    cov = e["coverage"]["cells"]
    assert cov["modela_1b|dsa"] == {"seeds_ok": 2, "seeds_partial": 0, "seeds_failed": 0, "seeds_running": 0,
                                    "seeds": [11, 12]}
    assert cov["modela_1b|dsb"]["seeds_partial"] == 1 and cov["modela_1b|dsb"]["seeds_running"] == 1
    assert cov["modelb_2b|dsa"]["seeds_failed"] == 1
    assert "modelb_2b|dsb" not in cov
    assert e["coverage"]["missing"] == ["modelb_2b|dsb"]
    assert [x["cell"] for x in e["coverage"]["extra"]] == ["mx3_1b|dsa"]
    assert e["status"] == "running"
    assert e["done"] == 3 and e["total"] == 6
    text = "\n".join(e["issues"])
    assert "未跑：modelb_2b × dsb" in text
    assert "失败：modelb_2b × dsa" in text
    assert "log says done but no rows" in text


def _routed_reads(specs):
    """router -> routing -> read chains (a read's setting includes its routing decision's)"""
    nodes, arrows = [], []
    for i, (m, d, s, metrics) in enumerate(specs):
        r = node("router", f"rt/{m}_{d}.router.json", m, d, "train")
        t = node("routing", f"rt/{m}_{d}_test{s}.route.json", m, d, "test", [s])
        rd = node("read", f"rt/v4_{m}_{d}_test_test{s}.read.json", m, d, "test", [s], metrics=metrics,
                  setting={"read_rule": settings.field("v4", "x (file name)")})
        nodes += [r, t, rd]
        arrows += [M.Arrow(id=M.arrow_id("route", [r.id], {"i": i}), type="route", inputs=[r.id], outputs=[t.id]),
                   M.Arrow(id=M.arrow_id("read", [t.id], {"i": i}), type="read", inputs=[t.id], outputs=[rd.id])]
    return nodes, arrows


def test_reads_summarised_per_cell_never_across():
    ns, arrows = _routed_reads(
        [("modela_1b", "dsa", s, {"router_value": v, "router_minus_fixed": v / 2, "fixed_value": 0.5,
                                  "insert_share": 0.5}) for s, v in ((11, 1.0), (12, 3.0))]
        + [("modela_1b", "dsb", 11, {"router_value": -4.0, "router_minus_fixed": -1.0})])
    res = experiments.group(graph(*ns, arrows=arrows), CFG)
    e = exp_of(res, ns[2])
    assert all(exp_of(res, n) is e for n in ns if n.kind == "read")
    assert set(e["metrics"]["cells"]) == {"modela_1b|dsa", "modela_1b|dsb"}
    assert e["metrics"]["cells"]["modela_1b|dsa"]["router_value"] == 2.0
    assert e["metrics"]["cells"]["modela_1b|dsa"]["seeds"] == [11, 12]
    assert e["metrics"]["cells"]["modela_1b|dsb"]["router_value"] == -4.0
    assert "router_value" not in e["metrics"]                  # no mean over cells


def test_edges_aggregated_with_labels():
    a1 = node("answers", "gc/modela_1b_s3/dsa_train", "modela_1b", "dsa", "train", [3])
    a2 = node("answers", "gc/modela_1b_s4/dsa_train", "modela_1b", "dsa", "train", [4])
    p1 = node("prefill", "pf/gc__modela_1b_s3__dsa_train", "modela_1b", "dsa", "train", [3])
    p2 = node("prefill", "pf/gc__modela_1b_s4__dsa_train", "modela_1b", "dsa", "train", [4])
    arrows = [M.Arrow(id=M.arrow_id("prefill", [a.id]), type="prefill", inputs=[a.id], outputs=[p.id])
              for a, p in ((a1, p1), (a2, p2))]
    arrows.append(M.Arrow(id="a_j", type="copy", inputs=[a1.id], outputs=[p1.id], edge_source="journal"))
    res = experiments.group(graph(a1, a2, p1, p2, arrows=arrows), CFG)
    assert len(res["edges"]) == 1
    e = res["edges"][0]
    assert e["source"] == exp_of(res, a1)["id"] and e["target"] == exp_of(res, p1)["id"]
    assert e["types"] == ["copy", "prefill"] and e["count"] == 3 and len(e["arrows"]) == 3
    assert e["label"] == "预填充 ×2 · 复制 ×1"
    assert e["edge_source"] == "journal"              # the weakest source of its arrows


def test_attachments_by_run_root_and_journal():
    note = {"source": "log_a.md:10", "time": None, "title": "t"}
    a = node("answers", "gc_20260101/modela_1b_s3/dsa_train", "modela_1b", "dsa", "train", [3], notes=[note])
    same_root = node("report", "gc_20260101/summary.json")
    by_journal = node("report", "other_root/x.json", notes=[dict(note)])
    unrelated = node("report", "elsewhere/y.json")
    n = node("note", "gc_20260101/chain.log")
    res = experiments.group(graph(a, same_root, by_journal, unrelated, n), CFG)
    assert len(res["experiments"]) == 1                # reports and notes are attachments, not experiments
    att = set(res["experiments"][0]["attachments"])
    assert att == {same_root.id, by_journal.id, n.id}


def test_title_and_what_are_generated():
    ns = [node("answers", f"gc/modela_1b_testb{s}/dsa_test/modela_1b", "modela_1b", "dsa", "test", [s],
               arms=["b0", "b1"]) for s in (11, 12, 13)]
    arrows = [M.Arrow(id=M.arrow_id("generate", [], {"i": i}), type="generate", outputs=[n.id], script="launcher run")
              for i, n in enumerate(ns)]
    res = experiments.group(graph(*ns, arrows=arrows), CFG)
    e = res["experiments"][0]
    assert e["title"] == "测试集回答 · 不插入 ×2 · 采样（模型推荐） · 32768"      # from the setting (plan 7.4)
    assert e["what"].startswith("生成回答 · 启动器运行：")
    assert "1 个模型 × 1 个数据集" in e["what"] and "运行根 gc" in e["what"]


def test_qset_and_pathless_nodes():
    q1 = M.Node(id=M.qset_id(M.partition("modela_1b", "dsa", "train")), kind="qset", label="q1",
                partition=M.partition("modela_1b", "dsa", "train"))
    q2 = M.Node(id=M.qset_id(M.partition("modelb_2b", "dsb", "train")), kind="qset", label="q2",
                partition=M.partition("modelb_2b", "dsb", "train"))
    lone = node("probe", "", label="loose probe", setting={})
    res = experiments.group(graph(q1, q2, lone), CFG)
    assert exp_of(res, q1) is exp_of(res, q2)
    assert any("没有路径" in x for x in exp_of(res, lone)["issues"])


def test_real_pipeline_groups_and_exports(out_tree, local_repo, cfg, journals, tmp_path):
    a = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    b = scan_local.inventory(str(local_repo), cfg)
    g, _ = build.build([a.to_dict(), b.to_dict()], cfg, [str(p) for p in journals])
    export.write(g, cfg, str(tmp_path / "d"))
    d = json.loads((tmp_path / "d" / "graph.json").read_text(encoding="utf-8"))
    assert export.validate(d) == []
    members = [m for e in d["experiments"] for m in e["members"]]
    assert len(members) == len(set(members))                  # every node in at most one experiment
    kinds = {n["id"]: n["kind"] for n in d["nodes"]}
    assert {i for i, k in kinds.items() if k not in ("report", "note")} == set(members)
    by_label = {n["label"]: n["id"] for n in d["nodes"]}
    e3 = next(e for e in d["experiments"] if by_label["modela_1b_p2s3/dsa_train"] in e["members"])
    assert by_label["modela_1b_p2s4/dsa_train"] in e3["members"]
    ids = {e["id"] for e in d["experiments"]}
    assert d["experiment_edges"] and all(x["source"] in ids and x["target"] in ids for x in d["experiment_edges"])


# ---- review 2026-11-30: scripts per experiment, Chinese labels, unique titles


def _gen(nodes, scripts):
    return [M.Arrow(id=M.arrow_id("generate", [], {"i": i}), type="generate", outputs=[n.id], script=s)
            for i, (n, s) in enumerate(zip(nodes, scripts))]


def test_what_patterns_each_members_script_before_counting():
    ns = [node("answers", f"gc/{m}_testb{s}/{d}_test/{m}", m, d, "test", [s])
          for m, d, s in (("modela_1b", "dsa", 11), ("modelb_2b", "dsb", 12), ("modela_1b", "dsb", 13))]
    scripts = [f"launcher run (unit attpatt-sample-{n.partition['model']}-{n.partition['dataset']}_test-testb{s})"
               for n, s in zip(ns, (11, 12, 13))]
    e = experiments.group(graph(*ns, arrows=_gen(ns, scripts)), CFG)["experiments"][0]
    assert e["scripts"] == [{"text": "启动器运行（unit attpatt-sample-{M}-{D}-testb{seed}）", "count": 3}]
    assert e["what"].startswith("生成回答 · 启动器运行（unit attpatt-sample-{M}-{D}-testb{seed}）：")
    assert "modela_1b" not in e["what"] and "testb11" not in e["what"]


def test_what_says_how_many_scripts_when_they_differ():
    ns = [node("probe", f"pr/{m}_s1/x.json", m, "dsa", "train", [1]) for m in ("modela_1b", "modelb_2b")]
    e = experiments.group(graph(*ns, arrows=_gen(ns, ["probe (alpha)", "probe (beta)"])), CFG)["experiments"][0]
    assert "2 种脚本" in e["what"]
    assert sorted(x["text"] for x in e["scripts"]) == ["探针（alpha）", "探针（beta）"]


def test_script_labels_are_chinese_and_build_keeps_the_raw_text():
    from flowgraph import labels
    cases = {
        "launcher run (unit u-1)": "启动器运行（unit u-1）",
        "prefix rescore (answer prefill)": "前缀重打分（回答预填充）",
        "prompt features (prefill of the prompt)": "prompt 特征（prompt 预填充）",
        "prefix router (fit on training prefill)": "前缀 router（在训练集预填充上拟合）",
        "prefix router (route test questions)": "前缀 router（给测试题分配插法）",
        "prefix router read": "前缀 router 读数",
        "routed test run": "按路由的测试运行",
        "LightEval run (old layout)": "LightEval 运行（旧目录布局）",
        "probe (feature_prune)": "探针（feature_prune）",
    }
    for raw, zh in cases.items():
        assert labels.script_label(raw) == zh
        assert labels.script_label(zh) == zh                       # idempotent
    assert labels.script_label("something new") == "something new"
    inv = {"nodes": [], "arrows": [{"id": "a_1", "type": "generate", "outputs": [],
                                    "script": "LightEval run (old layout)"}], "events": []}
    g, _ = build.build([inv], CFG, [])
    a = g.arrows["a_1"]
    assert a.script == "LightEval 运行（旧目录布局）" and a.script_raw == "LightEval run (old layout)"


def _titles(res):
    return [(e["stage"], e["title"]) for e in res["experiments"]]


def test_titles_are_unique_within_a_stage():
    paths = [
        "arc_trial/modela_1b__dsa_test__shard0of1__s0",
        "arms_pilot/modela_1b__dsa_test__shard0of1__s0",
        "card1_queue2/records_resume/modela_1b__dsa_test__shard0of8__s0",
        "rs_20261121/dry_modela_1b/dsa_test/modela_1b",
        "rs_20261121/modela_1b_dry/dsa_test/modela_1b",
    ]
    # nodes whose setting was not read keep path-based titles (plus 设置未读到); those must be unique too
    ns = [node("answers", p, "modela_1b", "dsa", "test", [0], setting={}) for p in paths]
    ns += [node("ptail", f"dg_20261120/{b}/answer_change_dsa_train_20261119", None, "dsa", "train", setting={})
           for b in ("boundary", "boundary_dry", "boundary_dry2")]
    res = experiments.group(graph(*ns), CFG)
    t = _titles(res)
    assert len(t) == len(set(t)), t
    # a tag that is only the seed falls back to the run root
    assert "arc_trial" in exp_of(res, ns[0])["title"] and "s*" not in exp_of(res, ns[0])["title"]
    # same tag in one run root: the first differing path part is added
    assert "boundary_dry2" in exp_of(res, ns[-1])["title"]


def test_real_snapshot_titles_unique(tmp_path):
    """FLOWGRAPH_REAL_DOC=<graph.json> FLOWGRAPH_REAL_CONFIG=<config yaml / json>: regroup a real snapshot"""
    import os
    import pytest
    doc, cfgp = os.environ.get("FLOWGRAPH_REAL_DOC"), os.environ.get("FLOWGRAPH_REAL_CONFIG")
    if not (doc and cfgp):
        pytest.skip("needs FLOWGRAPH_REAL_DOC and FLOWGRAPH_REAL_CONFIG (a real snapshot)")
    from flowgraph import config
    d = json.loads(open(doc, encoding="utf-8").read())
    g = M.Graph.from_dict({"nodes": d["nodes"], "arrows": d["arrows"], "events": []})
    res = experiments.group(g, config.load(cfgp))
    import collections
    dup = {k: v for k, v in collections.Counter(_titles(res)).items() if v > 1}
    assert dup == {}
