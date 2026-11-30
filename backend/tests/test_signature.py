"""Experiment = one experiment setting (plan 7.4): the key is the setting read from the node's own files, never the
directory, model, dataset, seed or machine.  Nodes whose setting could not be read are not merged."""
import json
import re

from flowgraph import experiments, settings
from flowgraph import model as M

CFG = {"models": {"modela_1b": ["ma"], "modelb_2b": ["mb"]},
       "suites": {"dsa_test": {"dataset": "dsa", "split": "test"}, "dsb_test": {"dataset": "dsb", "split": "test"},
                  "dsa_train": {"dataset": "dsa", "split": "train"}},
       "cells": {"models": ["modela_1b", "modelb_2b"], "datasets": ["dsa", "dsb"]}}

F = settings.field
NO_INSERT = ["BaselineStrategy:EOS ×2"]


def ans_setting(arms=NO_INSERT, decode="sample", sampling="model", mnt=32768):
    tpl = {"system_prompt": None, "chat_template": "model", "add_special_tokens": True}
    return {"arms": F(arms, "x/arms.txt" if arms else None), "decode": F(decode, "r.json"),
            "sampling": F(sampling, "r.json"), "max_new_tokens": F(mnt, "r.json"), "template": F(tpl, "r.json")}


def ans(path, model, dataset, seed, setting, status="ok", split="test", updated="2026-01-02T00:00:00Z"):
    return M.Node(id=M.plain_id("answers", "t", path), kind="answers", label=path,
                  partition=M.partition(model, dataset, split, [seed]), paths=[path], status=status,
                  setting=setting, updated=updated)


def graph(*nodes, arrows=()):
    g = M.Graph()
    for n in nodes:
        g.add_node(n)
    for a in arrows:
        g.add_arrow(a)
    return g


def exp_of(res, n):
    return next(e for e in res["experiments"] if n.id in e["members"])


def test_same_setting_in_two_directories_is_one_experiment():
    a = ans("gc_20261127/modela_1b_testb11/dsa_test/modela_1b", "modela_1b", "dsa", 11, ans_setting())
    b = ans("other_root/x/modelb_2b_testb12/dsb_test/modelb_2b", "modelb_2b", "dsb", 12, ans_setting())
    res = experiments.group(graph(a, b), CFG)
    e = exp_of(res, a)
    assert e is exp_of(res, b) and len(res["experiments"]) == 1
    assert e["title"] == "测试集回答 · 不插入 ×2 · 采样（模型推荐） · 32768"
    rows = {r["field"]: r for r in e["setting"]}
    assert rows["arms"]["value"] == NO_INSERT and rows["arms"]["from"] == "x/arms.txt"
    assert e["setting_complete"] is True


def test_same_path_pattern_other_arm_strategies_are_two_experiments():
    a = ans("gc/modela_1b_s1/dsa_test/modela_1b", "modela_1b", "dsa", 1, ans_setting())
    b = ans("gc/modelb_2b_s1/dsa_test/modelb_2b", "modelb_2b", "dsa", 1,
            ans_setting(arms=["BaselineStrategy:EOS ×1", "recipe:pad_every4 ×1"]))
    res = experiments.group(graph(a, b), CFG)
    assert exp_of(res, a)["id"] != exp_of(res, b)["id"]


def test_model_recommended_sampling_numbers_do_not_split(tmp_path):
    # two models with their own recommended values: both read as "model"
    for name, gen in (("ma", {"temperature": 1.0, "top_k": 64, "top_p": 0.95}),
                      ("mb", {"temperature": 0.7, "top_k": 20, "top_p": 0.8})):
        mdir = tmp_path / "models" / name
        mdir.mkdir(parents=True)
        (mdir / "generation_config.json").write_text(json.dumps(gen), encoding="utf-8")
        run = tmp_path / "out" / name / "gen" / f"{name}__dsa_test__shard0of1__s1" / "results" / "m"
        run.mkdir(parents=True)
        gp = dict(gen, max_new_tokens=32768, seed=None, min_p=None)
        (run / "results_1.json").write_text(json.dumps({"config_general": {
            "model_name": str(mdir), "model_config": {"generation_parameters": gp, "system_prompt": None,
                                                      "override_chat_template": None, "add_special_tokens": True}}}),
            encoding="utf-8")
    fa = settings.answers_fields(str(tmp_path / "out" / "ma"), str(tmp_path / "out"), {"b0": "BaselineStrategy:EOS"}, "ma/arms.txt")
    fb = settings.answers_fields(str(tmp_path / "out" / "mb"), str(tmp_path / "out"), {"b0": "BaselineStrategy:EOS"}, "mb/arms.txt")
    assert fa["sampling"]["value"] == fb["sampling"]["value"] == "model"
    assert fa["decode"]["value"] == "sample" and fa["max_new_tokens"]["value"] == 32768
    assert "results_1.json" in fa["decode"]["from"]
    a = ans("p/ma", "modela_1b", "dsa", 1, fa)
    b = ans("q/mb", "modelb_2b", "dsa", 1, fb)
    assert sorted(exp_of(experiments.group(graph(a, b), CFG), a)["members"]) == sorted([a.id, b.id])


def test_explicit_sampling_is_part_of_the_setting():
    a = ans("p/a", "modela_1b", "dsa", 1, ans_setting(sampling={"explicit": {"temperature": 0.6}}))
    b = ans("p/b", "modelb_2b", "dsa", 1, ans_setting())
    res = experiments.group(graph(a, b), CFG)
    assert exp_of(res, a)["id"] != exp_of(res, b)["id"]


def test_unread_setting_is_not_merged_and_says_what_is_missing():
    # plan 7.4: an unread node is never merged into a signed experiment; plan 7.6: the unread nodes of one step are
    # one variant "设置未读到", whatever their paths
    a = ans("gc/modela_1b_s1/dsa_test/modela_1b", "modela_1b", "dsa", 1, ans_setting(arms=None))
    b = ans("gc/modelb_2b_s1/dsa_test/modelb_2b", "modelb_2b", "dsa", 1, ans_setting(arms=None))
    c = ans("gc/modela_1b_s2/dsa_test/modela_1b", "modela_1b", "dsa", 2, ans_setting())
    d = ans("gc_other/modela_1b_s1/dsa_test/modela_1b", "modela_1b", "dsa", 1, ans_setting(arms=None))
    res = experiments.group(graph(a, b, c, d), CFG)
    ea, eb = exp_of(res, a), exp_of(res, b)
    assert ea is eb is exp_of(res, d)
    assert ea["id"] != exp_of(res, c)["id"]
    assert not ea["member_marks"]                                # mixed settings: no repeats marked
    assert not ea["key"].startswith("sig:")
    assert ea["setting_complete"] is False
    assert any(x.startswith("设置未读到") and "arms" in x for x in ea["issues"])
    assert "设置未读到" in ea["title"]


def test_same_cell_and_seed_twice_counts_once_and_marks_the_extra():
    s = ans_setting()
    keep = ans("box/modela_1b_testb11/dsa_test/modela_1b", "modela_1b", "dsa", 11, s, updated="2026-01-03T00:00:00Z")
    copy = ans("copied/modela_1b_testb11/dsa_test/modela_1b", "modela_1b", "dsa", 11, s, updated="2026-01-01T00:00:00Z")
    bad = ans("old/modela_1b_testb11/dsa_test/modela_1b", "modela_1b", "dsa", 11, s, status="failed")
    other = ans("box/modela_1b_testb12/dsa_test/modela_1b", "modela_1b", "dsa", 12, s)
    e = exp_of(experiments.group(graph(keep, copy, bad, other), CFG), keep)
    assert len(e["members"]) == 4
    row = e["coverage"]["cells"]["modela_1b|dsa"]
    assert row["seeds"] == [11, 12] and row["seeds_ok"] == 2 and row["seeds_failed"] == 0
    assert e["done"] == 2 and e["total"] == 2
    marks = e["member_marks"]
    assert keep.id not in marks and other.id not in marks
    assert marks[copy.id].startswith("重复") and marks[bad.id].startswith("已被替代")
    assert any("重复" in x for x in e["issues"])


def test_prefill_signature_carries_its_input_experiment():
    a1 = ans("r1/modela_1b_testb11/dsa_test/modela_1b", "modela_1b", "dsa", 11, ans_setting())
    a2 = ans("r2/modelb_2b_testb11/dsb_test/modelb_2b", "modelb_2b", "dsb", 11, ans_setting())
    a3 = ans("r3/modela_1b_p2/dsa_test/modela_1b", "modela_1b", "dsa", 11,
             ans_setting(arms=["BaselineStrategy:EOS ×1", "recipe:pad_every4 ×1"]))
    pset = {"actions": F("own", "p/rescore.parquet"), "answer_tokens": F(128, "p/rescore.parquet"),
            "prompt_stats": F(True, "p/rescore.parquet")}
    ps = []
    arrows = []
    for i, a in enumerate((a1, a2, a3)):
        p = M.Node(id=M.plain_id("prefill", "t", f"pf{i}"), kind="prefill", label=f"pf{i}",
                   partition=a.partition, paths=[f"base_{i}/x{i}"], setting=pset)
        ps.append(p)
        arrows.append(M.Arrow(id=M.arrow_id("prefill", [a.id]), type="prefill", inputs=[a.id], outputs=[p.id]))
    res = experiments.group(graph(a1, a2, a3, *ps, arrows=arrows), CFG)
    assert exp_of(res, ps[0]) is exp_of(res, ps[1])                 # two prefill bases, one setting
    assert exp_of(res, ps[0])["id"] != exp_of(res, ps[2])["id"]     # other input experiment
    t = exp_of(res, ps[0])["title"]
    assert t.startswith("预填充 · 前 128 个回答 token") and "输入：测试集回答 · 不插入 ×2" in t


def test_router_routing_read_signatures():
    def rs(fs="dec"):
        return {"method": F("v4m", "a.route.json (file name)"), "feature_set": F(fs, "a.route.json"),
                "learner": F("ridge", "a.route.json"), "rule": F("se1", "a.route.json")}
    nodes, arrows = [], []
    for i, (m, d, fs) in enumerate((("modela_1b", "dsa", "dec"), ("modelb_2b", "dsb", "dec"), ("modela_1b", "dsb", "all"))):
        r = M.Node(id=M.plain_id("router", "t", str(i)), kind="router", label=f"r{i}",
                   partition=M.partition(m, d, "train"), paths=[f"rt/{i}.route.json"], setting=rs(fs))
        t = M.Node(id=M.plain_id("routing", "t", str(i)), kind="routing", label=f"t{i}",
                   partition=M.partition(m, d, "test", [11]), paths=[f"rt/{i}.route.json"], setting=rs(fs))
        rd = M.Node(id=M.plain_id("read", "t", str(i)), kind="read", label=f"d{i}",
                    partition=M.partition(m, d, "test", [11]), paths=[f"rt/{i}.read.json"],
                    setting={"read_rule": F("v4", "x (file name)")})
        nodes += [r, t, rd]
        arrows += [M.Arrow(id=M.arrow_id("route", [r.id], {"i": i}), type="route", inputs=[r.id], outputs=[t.id]),
                   M.Arrow(id=M.arrow_id("read", [t.id], {"i": i}), type="read", inputs=[t.id], outputs=[rd.id])]
    res = experiments.group(graph(*nodes, arrows=arrows), CFG)
    for kind in ("router", "routing", "read"):
        ks = [n for n in nodes if n.kind == kind]
        assert exp_of(res, ks[0]) is exp_of(res, ks[1])
        assert exp_of(res, ks[0])["id"] != exp_of(res, ks[2])["id"]
    assert exp_of(res, nodes[0])["title"] == "router · v4m · dec / ridge / se1"
    assert exp_of(res, nodes[2])["title"] == "读数（v4） · 路由 v4m · dec / ridge / se1 · 测试集"


def test_titles_unique_when_signatures_differ_only_in_a_field_left_out_of_the_title():
    a = ans("p/a", "modela_1b", "dsa", 1, ans_setting())
    tpl2 = ans_setting()
    tpl2["template"] = F({"system_prompt": "be brief", "chat_template": "model", "add_special_tokens": True}, "r.json")
    b = ans("p/b", "modela_1b", "dsa", 1, tpl2)
    res = experiments.group(graph(a, b), CFG)
    ta, tb = exp_of(res, a)["title"], exp_of(res, b)["title"]
    assert ta != tb and "模板" in tb + ta


# ---- real-data gaps (real snapshot 2026-11-30): model table, run-directory results, default variants


def test_sampling_from_the_launcher_model_table_when_the_model_has_no_generation_config(tmp_path):
    mdir = tmp_path / "models" / "mc"
    mdir.mkdir(parents=True)                                   # no generation_config.json
    launcher = tmp_path / "launch.sh"
    launcher.write_text("case $M in\n  mc) MPATH=" + str(mdir).replace("\\", "/") + "\n"
                        "     SAMPLING=(--temperature 1.0 --top-p 0.95 --top-k 20 --min-p 0 --presence-penalty 1.5)\n"
                        "     ;;\nesac\n", encoding="utf-8")
    table = settings.launcher_sampling(str(launcher), "launch.sh")
    assert table[str(mdir).replace("\\", "/")]["src"] == "launch.sh:3 (model table)"
    run = tmp_path / "out" / "r" / "gen" / "mc__dsa_test__shard0of1__s1" / "results" / "m"
    run.mkdir(parents=True)
    gp = {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "presence_penalty": 1.5,
          "max_new_tokens": 32768}
    (run / "results_1.json").write_text(json.dumps({"config_general": {
        "model_name": str(mdir).replace("\\", "/"), "model_config": {"generation_parameters": gp}}}), encoding="utf-8")
    f = settings.answers_fields(str(tmp_path / "out" / "r"), str(tmp_path / "out"), {}, None, table)
    assert f["sampling"]["value"] == "model" and "launch.sh:3" in f["sampling"]["from"]
    gp["top_k"] = 40
    (run / "results_1.json").write_text(json.dumps({"config_general": {
        "model_name": str(mdir).replace("\\", "/"), "model_config": {"generation_parameters": gp}}}), encoding="utf-8")
    f = settings.answers_fields(str(tmp_path / "out" / "r"), str(tmp_path / "out"), {}, None, table)
    assert f["sampling"]["value"]["explicit"]["top_k"] == 40


def test_max_new_tokens_of_the_model_table_reads_as_the_models_maximum(tmp_path):
    # the launcher's length rule: one default, a lower cap for a model whose context is shorter
    ma, mb = (tmp_path / "models" / "ma", tmp_path / "models" / "mb")
    lines = ["MAXLEN=40960; MAXNEW=32768; TP=1",
             "case $M in",
             "  ma) MPATH=" + ma.as_posix(),
             "      SAMPLING=(--temperature 0.7) ;;",
             "  mb) MPATH=" + mb.as_posix(),
             "      SAMPLING=(--temperature 0.7)",
             "      MAXLEN=32768; MAXNEW=32256 ;;",
             "esac"]
    launcher = tmp_path / "launch.sh"
    launcher.write_text(chr(10).join(lines) + chr(10), encoding="utf-8")
    table = settings.launcher_sampling(str(launcher), "launch.sh")
    assert table[ma.as_posix()]["max_new"] == 32768 and table[ma.as_posix()]["max_src"] == "launch.sh:1 (model table)"
    assert table[mb.as_posix()]["max_new"] == 32256 and table[mb.as_posix()]["max_src"] == "launch.sh:7 (model table)"
    vals = []
    for m, mnt in ((ma, 32768), (mb, 32256), (mb, 16000)):
        run = tmp_path / "out" / f"r{mnt}{m.name}" / "gen" / "x__dsa_test__shard0of1__s1" / "results" / "m"
        _results(run, m, {"temperature": 0.7, "max_new_tokens": mnt})
        vals.append(settings.answers_fields(str(run.parents[3]), str(tmp_path / "out"), {}, None, table)
                    ["max_new_tokens"])
    assert vals[0]["value"] == vals[1]["value"] == "model" and "launch.sh:7" in vals[1]["from"]
    assert vals[2]["value"] == 16000
    t = experiments.group(graph(ans("p/a", "modela_1b", "dsa", 1, ans_setting(mnt="model"))), CFG)["experiments"][0]
    assert t["title"] == "测试集回答 · 不插入 ×2 · 采样（模型推荐） · 长度上限（按模型）"


def test_table_under_a_run_directory_reads_the_run_results(tmp_path):
    run = tmp_path / "out" / "cell" / "gen" / "m__dsa_test__shard0of1__s1" / "results" / "m"
    run.mkdir(parents=True)
    (run / "results_1.json").write_text(json.dumps({"config_general": {"model_config": {
        "generation_parameters": {"temperature": 0, "max_new_tokens": 100}}}}), encoding="utf-8")
    (tmp_path / "out" / "cell" / "table").mkdir()
    f = settings.answers_fields(str(tmp_path / "out" / "cell" / "table"), str(tmp_path / "out"), {}, None)
    assert f["decode"]["value"] is None
    f = settings.answers_fields(str(tmp_path / "out" / "cell" / "table"), str(tmp_path / "out"), {}, None,
                                also=(str(tmp_path / "out" / "cell"),))
    assert f["decode"]["value"] == "greedy" and f["max_new_tokens"]["value"] == 100


def test_default_variant_and_rule_less_router_files():
    r = settings.route_fields({"feature_set": "dec", "learner": "ridge", "tau": 0.0}, "", "rt/a.route.json")
    assert r["method"]["value"] == "default" and "no variant prefix" in r["method"]["from"]
    assert r["rule"]["value"] == "none" and "no rule field" in r["rule"]["from"]
    r = settings.route_fields({"feature_set": "dec", "learner": "ridge", "rule": None}, "v4m", "rt/b.route.json")
    assert r["method"]["value"] == "v4m" and r["rule"]["value"] is None          # a rule field that is empty: not read
    assert settings.read_fields({"method": "MethodX-v1 (x)"}, "", "a.read.json")["read_rule"]["value"] == "MethodX-v1 (x)"
    assert settings.read_fields({}, "v4", "a.read.json")["read_rule"]["value"] == "v4"
    assert settings.read_fields({}, "", "a.read.json")["read_rule"]["value"] == "default"


def _results(run, model_dir, gp):
    run.mkdir(parents=True, exist_ok=True)
    (run / "results_1.json").write_text(json.dumps({"config_general": {
        "model_name": str(model_dir).replace(chr(92), "/"), "model_config": {"generation_parameters": gp}}}),
        encoding="utf-8")


def test_a_key_the_generation_config_leaves_out_counts_as_its_neutral_value(tmp_path):
    mdir = tmp_path / "models" / "m"
    mdir.mkdir(parents=True)
    (mdir / "generation_config.json").write_text(json.dumps({"temperature": 0.7, "top_k": 20, "top_p": 0.8}),
                                                 encoding="utf-8")
    run = tmp_path / "out" / "r" / "gen" / "m__dsa_test__shard0of1__s1" / "results" / "x"
    _results(run, mdir, {"temperature": 0.7, "top_k": 20, "top_p": 0.8, "min_p": 0.0, "max_new_tokens": 9})
    f = settings.answers_fields(str(tmp_path / "out" / "r"), str(tmp_path / "out"), {}, None)
    assert f["sampling"]["value"] == "model"
    _results(run, mdir, {"temperature": 0.7, "top_k": 20, "top_p": 0.8, "min_p": 0.05, "max_new_tokens": 9})
    f = settings.answers_fields(str(tmp_path / "out" / "r"), str(tmp_path / "out"), {}, None)
    assert f["sampling"]["value"] == {"explicit": {"temperature": 0.7, "top_k": 20, "top_p": 0.8, "min_p": 0.05}}


def test_arm_strategies_are_named_by_class_in_titles():
    s = ans_setting(arms=["BaselineStrategy:EOS ×2", "PrefixStrategy_num_tokens10:EOS ×1",
                          "SuffixStrategy_num_tokens10:EOS ×1"])
    e = experiments.group(graph(ans("p/a", "modela_1b", "dsa", 1, s)), CFG)["experiments"][0]
    assert "不插入 ×2 + Prefix_num_tokens10 + Suffix_num_tokens10" in e["title"]
    s = ans_setting(arms=["BaselineStrategy:EOS ×1", "recipe:pad_every4 ×1", "PrefixStrategy_num_tokens10:PAD ×1"])
    e = experiments.group(graph(ans("p/a", "modela_1b", "dsa", 1, s)), CFG)["experiments"][0]
    assert "不插入 ×1 + pad_every4 + Prefix_num_tokens10:PAD" in e["title"]


def test_no_hash_in_titles_when_signed_experiments_collide():
    # same title, settings differ only in the input experiment (whose titles differ only past the prefill title)
    a1 = ans("r1/modela_1b_s1/dsa_train/modela_1b", "modela_1b", "dsa", 1, ans_setting(), split="train")
    a2 = ans("r2/modela_1b_s1/dsa_train/modela_1b", "modela_1b", "dsa", 1, ans_setting(mnt=4096), split="train")
    pset = {"actions": F("own", "p.parquet"), "answer_tokens": F(128, "p.parquet"), "prompt_stats": F(True, "p.parquet")}
    ps, arrows = [], []
    for i, a in enumerate((a1, a2)):
        p = M.Node(id=M.plain_id("prefill", "t", f"pf{i}"), kind="prefill", label=f"pf{i}", partition=a.partition,
                   paths=[f"pre_{i}/x"], setting=pset)
        ps.append(p)
        arrows.append(M.Arrow(id=M.arrow_id("prefill", [a.id]), type="prefill", inputs=[a.id], outputs=[p.id]))
    res = experiments.group(graph(a1, a2, *ps, arrows=arrows), CFG)
    t0, t1 = exp_of(res, ps[0])["title"], exp_of(res, ps[1])["title"]
    assert t0 != t1
    assert "32768" in t0 and "4096" in t1                         # the input's differing part, not its hash
    for e in res["experiments"]:
        assert not re.search(r"[0-9a-f]{16}", e["title"]), e["title"]
    # two signed experiments whose settings differ in no field shown: the member path tag, never the key hash
    b1 = ans("gcx/modela_1b_holdA/dsa_train/modela_1b", "modela_1b", "dsa", 1, ans_setting(), split="train")
    b2 = ans("gcx/modela_1b_holdB/dsa_train/modela_1b", "modela_1b", "dsa", 1,
             dict(ans_setting(), extra=F("x", "e.json")), split="train")
    res = experiments.group(graph(b1, b2), CFG)
    titles = sorted(e["title"] for e in res["experiments"])
    assert len(set(titles)) == 2 and not any("sig:" in t or "answers:" in t for t in titles), titles


def test_kinds_without_a_setting_are_not_flagged_unread():
    u = M.Node(id=M.plain_id("unclassified", "t", "weird"), kind="unclassified", label="weird", paths=["weird"])
    e = experiments.group(graph(u), CFG)["experiments"][0]
    assert "设置未读到" not in e["title"] and not any("设置未读到" in x for x in e["issues"])
    assert e["setting_complete"] is None


def test_arm_sets_of_the_same_size_are_told_apart_by_the_strategies_that_differ():
    common = ["BaselineStrategy:EOS ×2"] + [f"recipe:mix{i} ×1" for i in range(6)]
    a = ans("p/a", "modela_1b", "dsa", 1, ans_setting(arms=common + ["recipe:only_a ×1"]))
    b = ans("p/b", "modela_1b", "dsa", 1, ans_setting(arms=common + ["recipe:only_b ×1"]))
    c = ans("p/c", "modela_1b", "dsa", 1, ans_setting(arms=common + ["PrefixStrategy_num_tokens10:EOS ×1"]))
    res = experiments.group(graph(a, b, c), CFG)
    ta, tb, tc = (exp_of(res, n)["title"] for n in (a, b, c))
    assert "only_a" in ta and "only_b" in tb and "Prefix_num_tokens10" in tc
    assert not any("#" in t or "mix0" in t for t in (ta, tb, tc)), (ta, tb, tc)


def test_a_json_named_only_by_its_model_takes_the_directory_name():
    assert settings.name_without_cell("modela_1b", ["modela_1b", "ma"], "timing_20260101") == "timing"
    assert settings.name_without_cell("ma_dsa_p2_read", ["ma", "dsa"], "gc_20260101") == "p2_read"
    assert settings.name_without_cell("modela_1b", ["modela_1b"]) == "modela_1b"
