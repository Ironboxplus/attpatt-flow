"""Plan 7.6: one card = one step of the actual flow (kind + role + method family + upstream steps), read from the
data; branches and joins stay a graph; the setting signatures of 7.4 are the step's variants."""
import json

from flowgraph import datacard, experiments
from flowgraph import model as M

from test_signature import CFG, NO_INSERT, ans, ans_setting, graph

PAD = ["BaselineStrategy:EOS ×1", "recipe:pad_every4 ×1"]
EOT = ["BaselineStrategy:EOS ×1", "recipe:eot_every4 ×1"]
F = lambda v: {"value": v, "from": "x"}  # noqa: E731


def step_of(res, n):
    return next(s for s in res["steps"] if n.id in s["members"])


def node(kind, path, setting, split="train", model="modela_1b", dataset="dsa", seed=1):
    return M.Node(id=M.plain_id(kind, "t", path), kind=kind, label=path,
                  partition=M.partition(model, dataset, split, [seed]), paths=[path], status="ok", setting=setting)


def pre(path, split="train", seed=1):
    return node("prefill", path, {"actions": F("own"), "answer_tokens": F(128), "prompt_stats": F(True)}, split, seed=seed)


def router(path, method):
    return node("router", path, {"method": F(method)})


def arrow(i, typ, ins, outs):
    return M.Arrow(id=f"a{i}", type=typ, inputs=[n.id for n in ins], outputs=[n.id for n in outs])


def test_runs_of_one_step_with_other_arm_sets_share_one_card():
    a = ans("s1/modela_1b_p2s1/dsa_train/modela_1b", "modela_1b", "dsa", 1, ans_setting(arms=PAD), split="train")
    b = ans("s2/modelb_2b_r7s2/dsb_train/modelb_2b", "modelb_2b", "dsb", 2, ans_setting(arms=EOT), split="train")
    c = ans("s3/modela_1b_x/dsa_train/modela_1b", "modela_1b", "dsa", 3, ans_setting(arms=NO_INSERT), split="train")
    res = experiments.group(graph(a, b, c), CFG)
    s = step_of(res, a)
    assert s is step_of(res, b) is step_of(res, c)
    assert s["kind"] == "answers" and s["role"] == "train" and s["title"] == "训练集回答"
    assert len(s["variants"]) == 3                                   # = the signature groups
    assert sorted(s["variants"]) == sorted({e["id"] for e in res["experiments"]})
    assert s["strategies"] == 2                                      # pad_every4, eot_every4 (no insertion apart)


def test_other_steps_are_not_merged():
    tr = ans("s1/modela_1b_p2s1/dsa_train/modela_1b", "modela_1b", "dsa", 1, ans_setting(), split="train")
    te = ans("s1/modela_1b_testb11/dsa_test/modela_1b", "modela_1b", "dsa", 11, ans_setting(), split="test")
    pf = pre("pf/modela_1b/dsa_train/rescore")
    res = experiments.group(graph(tr, te, pf, arrows=[arrow(1, "prefill", [tr], [pf])]), CFG)
    got = {(step_of(res, n)["kind"], step_of(res, n)["role"]) for n in (tr, te, pf)}
    assert got == {("answers", "train"), ("answers", "test"), ("prefill", "train")}
    assert len(res["steps"]) == 3
    assert step_of(res, pf)["up"] == [step_of(res, tr)["id"]]


def test_one_upstream_two_methods_is_a_branch_and_two_upstreams_a_join():
    pf = pre("pf/modela_1b/dsa_train/rescore")
    pt = pre("pf/modela_1b/dsa_test/rescore", split="test")
    ra = router("rt/prefix_modela_1b.route.json", "prefix(k=3)")
    rb = router("rt/prefix_k5_modela_1b.route.json", "prefix(k=5)")       # same family, other parameters
    rc = router("rt/suffix_modela_1b.route.json", "suffix")
    pr = node("probe", "pb/boundary_modela_1b.json", {"name": F("boundary")})
    rd = node("routing", "rt/prefix_modela_1b_test.assign.json", {}, split="test")
    arrows = [arrow(1, "train_router", [pf], [ra]), arrow(2, "train_router", [pf], [rb]),
              arrow(3, "train_router", [pf], [rc]), arrow(4, "probe", [pf], [pr]), arrow(5, "route", [ra, pt], [rd])]
    res = experiments.group(graph(pf, pt, ra, rb, rc, pr, rd, arrows=arrows), CFG)
    sp = step_of(res, pf)["id"]
    assert step_of(res, ra) is step_of(res, rb)                       # parameters are variants
    assert step_of(res, ra) is not step_of(res, rc)                   # another method: its own line
    downstream = [s for s in res["steps"] if sp in s["up"]]
    assert {s["kind"] for s in downstream} == {"router", "probe"} and len(downstream) == 3
    assert step_of(res, ra)["title"] == "router 训练 · prefix"
    join = step_of(res, rd)
    assert sorted(join["up"]) == sorted([step_of(res, ra)["id"], step_of(res, pt)["id"]])
    assert len(step_of(res, ra)["variants"]) == 2


def test_long_tail_upstream_merged_unless_it_feeds_a_read():
    q = M.Node(id=M.qset_id(M.partition("modela_1b", "dsa", "train")), kind="qset", label="q",
               partition=M.partition("modela_1b", "dsa", "train"))
    main = [ans(f"m/modela_1b_s{i}/dsa_train/modela_1b", "modela_1b", "dsa", i, ans_setting(), split="train")
            for i in range(3)]
    lone = ans("lone/modela_1b_s9/dsa_train/modela_1b", "modela_1b", "dsa", 9, ans_setting(), split="train")
    other = node("ptail", "pt/odd_20260101", {})          # a rare upstream step (unclassified items are not steps)
    base = [arrow(1, "generate", [q], main), arrow(3, "generate", [other], [lone])]
    res = experiments.group(graph(q, *main, lone, other, arrows=base), CFG)
    s = step_of(res, lone)
    assert s is step_of(res, main[0]) and s["tail_members"] == [lone.id]
    assert any(x.startswith("上游不同") for x in s["issues"])
    # the same lone run feeding a read is kept apart
    rd = node("read", "r/v4_modela_1b_dsa.read.json", {"read_rule": F("v4")}, split="test")
    res = experiments.group(graph(q, *main, lone, other, rd, arrows=base + [arrow(2, "read", [lone], [rd])]), CFG)
    assert step_of(res, lone) is not step_of(res, main[0])
    # a run with no recorded upstream joins its family's step that has one (unknown, not another flow)
    nou = ans("nou/modela_1b_s8/dsa_train/modela_1b", "modela_1b", "dsa", 8, ans_setting(), split="train")
    res = experiments.group(graph(q, *main, nou, arrows=base[:1]), CFG)
    assert step_of(res, nou) is step_of(res, main[0])


def test_step_ids_do_not_depend_on_arms_models_or_seeds():
    one = experiments.group(graph(ans("r/modela_1b_a/dsa_train/modela_1b", "modela_1b", "dsa", 1,
                                      ans_setting(arms=PAD), split="train")), CFG)
    two = experiments.group(graph(ans("q/modelb_2b_b/dsb_train/modelb_2b", "modelb_2b", "dsb", 7,
                                      ans_setting(arms=EOT), split="train")), CFG)
    assert one["steps"][0]["id"] == two["steps"][0]["id"]
    assert one["experiments"][0]["step"] == one["steps"][0]["id"]


def test_unread_members_are_one_variant_of_their_step():
    a = ans("gc/modela_1b_s1/dsa_train/modela_1b", "modela_1b", "dsa", 1, ans_setting(arms=None), split="train")
    b = ans("other/x/modelb_2b_s2/dsb_train/modelb_2b", "modelb_2b", "dsb", 2, ans_setting(arms=None), split="train")
    c = ans("gc/modela_1b_s3/dsa_train/modela_1b", "modela_1b", "dsa", 3, ans_setting(), split="train")
    res = experiments.group(graph(a, b, c), CFG)
    s = step_of(res, a)
    assert s is step_of(res, c) and len(s["variants"]) == 2
    unread = [e for e in res["experiments"] if e["setting_complete"] is False]
    assert len(unread) == 1 and set(unread[0]["members"]) == {a.id, b.id}
    assert "设置未读到" in unread[0]["title"]


def test_answers_step_table_rows_are_strategies_no_insertion_first(tmp_path):
    def with_specs(arms, specs):
        s = ans_setting(arms=arms)
        s["arms"]["specs"] = specs
        return s
    a = ans("s1/modela_1b_p/dsa_train/modela_1b", "modela_1b", "dsa", 1,
            with_specs(PAD, {"b0": "BaselineStrategy:EOS", "p2": "recipe:pad_every4"}), split="train")
    b = ans("s2/modela_1b_q/dsa_train/modela_1b", "modela_1b", "dsa", 2,
            with_specs(EOT, {"b0": "BaselineStrategy:EOS", "r7": "recipe:eot_every4"}), split="train")
    g = graph(a, b)
    res = experiments.group(g, CFG)
    cards = tmp_path / "cards"
    cards.mkdir()
    for n, acc in ((a, {"b0": 0.5, "p2": 0.75}), (b, {"b0": 0.25, "r7s0": 0.5})):
        (cards / f"{n.id}.json").write_text(json.dumps({"analysis": {"arms": {k: {"accuracy": v} for k, v in acc.items()}}}),
                                            encoding="utf-8")
    doc = {"nodes": g.to_dict()["nodes"], "experiments": res["experiments"], "steps": res["steps"]}
    assert datacard.step_cards(doc, str(cards)) == 1
    t = json.loads((cards / f"step_{res['steps'][0]['id']}.json").read_text(encoding="utf-8"))
    assert [r["label"] for r in t["rows"]] == ["不插入", "eot_every4", "pad_every4"]
    assert t["cells"]["BaselineStrategy"]["modela_1b|dsa"] == {"value": 0.375, "seeds": [1, 2], "n": 2}
    assert t["cells"]["recipe:eot_every4"]["modela_1b|dsa"]["value"] == 0.5          # r7s0 -> r7
    assert t["metric"] == "accuracy"


FN = lambda v, p: {"value": v, "from": f"{p} (file name)"}  # noqa: E731


def test_a_file_name_prefix_is_not_a_method_family():
    # plan 7.7: v4 / v4n / old_x / default are file names of one router flow; only a method written in the file is a family
    pf = pre("pf/modela_1b/dsa_train/rescore")
    rs = [node("router", f"rt/{p}_modela_1b.route.json", {"method": FN(p, f"rt/{p}_modela_1b.route.json")})
          for p in ("v4", "v4n", "old", "default")]
    rs.append(node("router", "rt/plain_modela_1b.route.json",
                   {"method": {"value": "default", "from": "rt/plain_modela_1b.route.json (file name has no variant prefix)"}}))
    ins = [node("router", f"ins/ma_ds{c}.route.json", {"method": F(f"InsMKL-v{v} (w70_hyb_a3)")}) for c, v in (("a", 1), ("b", 2))]
    arrows = [arrow(i, "train_router", [pf], [r]) for i, r in enumerate(rs + ins)]
    res = experiments.group(graph(pf, *rs, *ins, arrows=arrows), CFG)
    s = step_of(res, rs[0])
    assert all(step_of(res, r) is s for r in rs)
    assert s["title"] == "router 训练" and not s.get("family")
    k = step_of(res, ins[0])
    assert k is step_of(res, ins[1]) and k is not s and k["title"] == "router 训练 · InsMKL"


def test_an_upstream_subset_joins_the_superset_card():
    # plan 7.7: reads of one method line with and without routed answers upstream are one card
    rt = node("routing", "rt/ma_dsa.route.json", {}, split="test")
    ra = [ans(f"g/modela_1b_r{i}/dsa_test/modela_1b", "modela_1b", "dsa", i, ans_setting(), split="test") for i in (11, 12, 13)]
    with_r = [node("read", f"rt/ma_dsa_s{i}.read.json", {"read_rule": F("x")}, split="test", seed=i) for i in (11, 12, 13)]
    without = [node("read", f"rt/mb_dsa_s{i}.read.json", {"read_rule": F("x")}, split="test", seed=i) for i in (21, 22, 23)]
    arrows = [arrow(1, "generate_routed", [rt], ra)] + [arrow(10 + i, "read", [rt, ra[i]], [r]) for i, r in enumerate(with_r)] \
        + [arrow(20 + i, "read", [rt], [r]) for i, r in enumerate(without)]
    res = experiments.group(graph(rt, *ra, *with_r, *without, arrows=arrows), CFG)
    s = step_of(res, with_r[0])
    assert all(step_of(res, r) is s for r in with_r + without)
    assert sorted(s["up"]) == sorted({step_of(res, rt)["id"], step_of(res, ra[0])["id"]})


def test_unclassified_is_not_a_step_and_screens_probes_are_one_card_each():
    pf = pre("pf/modela_1b/dsa_train/rescore")
    odd = [node("unclassified", f"odd_{i}", {}) for i in range(3)]
    sc = [node("screen", f"gc/ma_ds{c}_{n}.json", {"name": F(n)}) for n in ("stage1_pick", "p2_holdout_read", "format_check")
          for c in "abc"]
    pr = [node("probe", f"pb/{n}_{i}.json", {"name": F(n)}) for n in ("overhead", "boundary(k=2)", "prune") for i in range(3)]
    arrows = [arrow(i, "probe", [pf], [p]) for i, p in enumerate(pr)]
    res = experiments.group(graph(pf, *odd, *sc, *pr, arrows=arrows), CFG)
    assert not any(s["kind"] == "unclassified" for s in res["steps"])
    assert all(e["step"] for e in res["experiments"] if e["kind"] != "unclassified")
    assert len({step_of(res, n)["id"] for n in sc}) == 1 and step_of(res, sc[0])["title"] == "插法筛选"
    assert len({step_of(res, n)["id"] for n in pr}) == 1 and step_of(res, pr[0])["title"] == "探针"


def test_unrecorded_upstream_never_joins_a_named_method_card():
    """plan 7.7 review: routed runs without a recorded routing go to the routed card with no method family, marked
    上游未记录; never to a named method line (an older run cannot belong to a method that appeared later)"""
    pt = pre("pf/modela_1b/dsa_test/x", split="test", seed=11)
    ik = node("router", "ins/ma_dsa.route.json", {"method": F("InsMKL-v1 (w70)")})
    ir = node("routing", "ins/ma_dsa.assign.json", {"method": F("InsMKL-v1 (w70)")}, split="test")
    named = [ans(f"g/modela_1b_insmkl1_r{i}/dsa_test/modela_1b", "modela_1b", "dsa", i, ans_setting(), split="test")
             for i in range(11, 16)]
    vk = node("router", "rt/v4_ma_dsa.route.json", {"method": FN("v4", "rt/v4_ma_dsa.route.json")})
    vr = node("routing", "rt/v4_ma_dsa.assign.json", {"method": FN("v4", "rt/v4_ma_dsa.route.json")}, split="test")
    plain = [ans(f"g/modela_1b_v4r{i}/dsa_test/modela_1b", "modela_1b", "dsa", i, ans_setting(), split="test")
             for i in (11, 12)]
    lone = [ans(f"pc/table_{i}/dsa_test/modela_1b", "modela_1b", "dsa", i, ans_setting(), split="test") for i in (11, 12, 13)]
    arrows = [arrow(1, "route", [ik], [ir]), arrow(2, "generate_routed", [ir], named), arrow(3, "route", [vk, pt], [vr]),
              arrow(4, "generate_routed", [vr], plain)] + [arrow(10 + i, "generate_routed", [], [n]) for i, n in enumerate(lone)]
    res = experiments.group(graph(pt, ik, ir, *named, vk, vr, *plain, *lone, arrows=arrows), CFG)
    ins_card, plain_card = step_of(res, named[0]), step_of(res, plain[0])
    assert ins_card is not plain_card
    assert ins_card["title"] == "按路由生成的回答 · InsMKL"
    assert all(step_of(res, n) is plain_card for n in lone)
    assert sorted(plain_card["unrecorded_members"]) == sorted(n.id for n in lone)
    assert any(x.startswith("上游未记录") for x in plain_card["issues"])
    assert not ins_card.get("unrecorded_members")


def test_a_real_shaped_flow_has_at_most_20_cards():
    """the shape of the real snapshot (plan 7.7 section 6): file-name router variants, a named method line, reads with
    and without routed answers, probes and screens under many script names, routed runs without a recorded upstream"""
    nodes, arrows = [], []
    n_ = [0]

    def add(n):
        nodes.append(n)
        return n

    def arr(typ, ins, outs):
        n_[0] += 1
        arrows.append(arrow(n_[0], typ, ins, outs))

    for model in ("modela_1b", "modelb_2b"):
        for ds in ("dsa", "dsb"):
            qtr = add(M.Node(id=M.qset_id(M.partition(model, ds, "train")), kind="qset", label="q",
                             partition=M.partition(model, ds, "train")))
            qte = add(M.Node(id=M.qset_id(M.partition(model, ds, "test")), kind="qset", label="q",
                             partition=M.partition(model, ds, "test")))
            tr = [add(ans(f"gc/{model}_p{i}s{i}/{ds}_train/{model}", model, ds, i, ans_setting(), split="train")) for i in (1, 2)]
            te = add(ans(f"gc/{model}_testb11/{ds}_test/{model}", model, ds, 11, ans_setting(), split="test"))
            arr("generate", [qtr], tr)
            arr("generate", [qte], [te])
            pt = add(node("ptail", f"pt/{model}_{ds}", {}, model=model, dataset=ds))
            arr("ptail", [qtr], [pt])
            ptr = [add(pre(f"pf/{model}_p{i}/{ds}_train/x", seed=i)) for i in (1, 2)]
            for a, p in zip(tr, ptr):
                arr("prefill", [a], [p])
            pte = add(pre(f"pf/{model}_testb11/{ds}_test/x", split="test", seed=11))
            arr("prefill", [te], [pte])
            for p in ("v4", "v4n", "old", "default"):
                stem = f"rt/{p}_{model}_{ds}"
                r = add(node("router", f"{stem}.route.json", {"method": FN(p, stem)}, model=model, dataset=ds))
                arr("train_router", ptr, [r])
                rd = add(node("routing", f"{stem}.assign.json", {"method": FN(p, stem)}, split="test", model=model, dataset=ds))
                arr("route", [r, pte], [rd])
                ra = add(ans(f"gc/{model}_{p}r11/{ds}_test/{model}", model, ds, 11, ans_setting(), split="test"))
                arr("generate_routed", [rd], [ra])
                for k, ins in enumerate(([rd, ra, te], [rd])):
                    arr("read", ins, [add(node("read", f"{stem}_{k}.read.json", {"read_rule": FN(p, stem)}, split="test",
                                               model=model, dataset=ds, seed=11))])
            ik = add(node("router", f"ins/{model}_{ds}.route.json", {"method": F("InsMKL-v1 (w70)")}, model=model, dataset=ds))
            ir = add(node("routing", f"ins/{model}_{ds}.assign.json", {"method": F("InsMKL-v1 (w70)")}, split="test",
                          model=model, dataset=ds))
            arr("route", [ik], [ir])
            ia = add(ans(f"gc/{model}_insmkl1_r11/{ds}_test/{model}", model, ds, 11, ans_setting(), split="test"))
            arr("generate_routed", [ir], [ia])
            arr("read", [ir, ia], [add(node("read", f"ins/{model}_{ds}.read.json", {"read_rule": F("InsMKL-v1")},
                                            split="test", model=model, dataset=ds, seed=11))])
            lone = add(ans(f"pc/table_check/{model}_{ds}/x", model, ds, 11, ans_setting(), split="test"))
            arr("generate_routed", [], [lone])
            for n in ("overhead", "boundary", "prune", "gate"):
                pr = add(node("probe", f"pb/{n}_{model}_{ds}.json", {"name": F(n)}, model=model, dataset=ds))
                arr("probe", ptr + [pt], [pr])
            for n in ("stage1_pick", "p2_holdout_read"):
                add(node("screen", f"gc/{model}_{ds}_{n}.json", {"name": F(n)}, model=model, dataset=ds))
    for i in range(3):
        add(node("unclassified", f"odd_{i}", {}))
    res = experiments.group(graph(*nodes, arrows=arrows), CFG)
    titles = sorted(s["title"] for s in res["steps"])
    assert len(res["steps"]) <= 20, titles
    routed = [s for s in res["steps"] if s["role"] == "routed"]
    assert len(routed) <= 2, [s["title"] for s in routed]
    reads = [s for s in res["steps"] if s["kind"] == "read"]
    assert len(reads) == 2, [s["title"] for s in reads]


def test_step_card_says_what_the_step_does_without_paths():
    a = ans("gc_20260101/modela_1b_p2s1/dsa_train/modela_1b", "modela_1b", "dsa", 1, ans_setting(arms=PAD), split="train")
    s = experiments.group(graph(a), CFG)["steps"][0]
    assert s["what"] and "gc_20260101" not in s["what"] and "{M}" not in s["what"]
    assert s["done"] == 1 and s["total"] == 1 and s["counts"]["ok"] == 1
    assert s["coverage"]["cells"]["modela_1b|dsa"]["seeds_ok"] == 1
