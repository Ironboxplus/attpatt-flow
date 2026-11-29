"""Data cards: HF /statistics field names and types on synthetic parquet / JSON files; analysis per kind; cache;
timeout; the scanned tree is never written."""
import json
import os
import pathlib
import statistics as st

import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from flowgraph import datacard  # noqa: E402
from flowgraph import model as M  # noqa: E402



T0 = 1_780_000_000


def _parquet(path: pathlib.Path, table, row_group_size=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, str(path), row_group_size=row_group_size)
    os.utime(path, (T0, T0))


def six_columns(n=40):
    ints = list(range(n))                                          # 0..39
    floats = [None if i % 10 == 0 else i / 4 for i in range(n)]    # 4 nulls
    bools = [i % 3 == 0 for i in range(n)]
    labels = ["b0" if i % 2 else "b1" for i in range(n)]
    texts = ["x" * (i + 1) for i in range(n)]                      # unique, long-ish
    lists = [[1] * (i % 5) for i in range(n)]
    return pa.table({"i": ints, "f": floats, "b": bools, "s": labels, "t": texts, "l": lists}), \
        dict(i=ints, f=floats, b=bools, s=labels, t=texts, l=lists)


def col(stats, name):
    return next(c for c in stats["statistics"] if c["column_name"] == name)


def test_statistics_match_hand_computation(tmp_path):
    table, v = six_columns()
    _parquet(tmp_path / "t.parquet", table)
    s = datacard.parquet_statistics([str(tmp_path / "t.parquet")], row_cap=10_000)
    assert s["num_examples"] == 40 and s["partial"] is False
    types = {c["column_name"]: c["column_type"] for c in s["statistics"]}
    assert types == {"i": "int", "f": "float", "b": "bool", "s": "string_label", "t": "string_text", "l": "list"}

    ci = col(s, "i")["column_statistics"]
    assert (ci["min"], ci["max"], ci["nan_count"], ci["nan_proportion"]) == (0, 39, 0, 0.0)
    assert ci["mean"] == round(st.mean(v["i"]), 5) and ci["median"] == round(st.median(v["i"]), 5)
    assert ci["std"] == round(st.stdev(v["i"]), 5)
    # int histogram: bin size ceil((39 - 0 + 1) / 10) = 4 -> edges 0, 4, ..., 36 and the max
    assert ci["histogram"]["bin_edges"] == [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 39]
    assert ci["histogram"]["hist"] == [4] * 10

    cf = col(s, "f")["column_statistics"]
    fv = [x for x in v["f"] if x is not None]
    assert cf["nan_count"] == 4 and cf["nan_proportion"] == 0.1
    assert cf["min"] == min(fv) and cf["max"] == max(fv)
    assert cf["mean"] == round(st.mean(fv), 5) and cf["median"] == round(st.median(fv), 5)
    assert cf["std"] == round(st.stdev(fv), 5)
    edges = cf["histogram"]["bin_edges"]
    assert len(edges) == 11 and len(cf["histogram"]["hist"]) == 10 and sum(cf["histogram"]["hist"]) == 36
    assert edges[0] == min(fv) and edges[-1] == max(fv)

    cb = col(s, "b")["column_statistics"]
    assert cb["frequencies"] == {"True": 14, "False": 26} and cb["nan_count"] == 0

    cs = col(s, "s")["column_statistics"]
    assert cs["n_unique"] == 2 and cs["frequencies"] == {"b0": 20, "b1": 20}

    ct = col(s, "t")["column_statistics"]                 # lengths 1..40
    assert ct["min"] == 1 and ct["max"] == 40 and ct["mean"] == 20.5

    cl = col(s, "l")["column_statistics"]                 # lengths 0..4, eight of each
    assert cl["min"] == 0 and cl["max"] == 4
    assert cl["histogram"]["bin_edges"] == [0, 1, 2, 3, 4, 4] and cl["histogram"]["hist"] == [8, 8, 8, 8, 8]


def test_histogram_bins():
    h = datacard.histogram([0.0, 0.5, 1.0], 0.0, 1.0, is_int=False)
    assert len(h["bin_edges"]) == 11 and h["hist"][0] == 1 and h["hist"][-1] == 1 and sum(h["hist"]) == 3
    h = datacard.histogram(list(range(5)), 0, 4, is_int=True)          # fewer than 10 distinct ints
    assert h["bin_edges"] == [0, 1, 2, 3, 4, 4] and len(h["hist"]) == 5
    h = datacard.histogram([7, 7], 7, 7, is_int=True)
    assert h == {"hist": [2], "bin_edges": [7, 7]}
    for n in (11, 25, 101, 1000):
        h = datacard.histogram(list(range(n)), 0, n - 1, is_int=True)
        assert len(h["hist"]) <= 10 and sum(h["hist"]) == n


def test_partial_when_over_the_row_cap(tmp_path):
    table, _ = six_columns(100)
    _parquet(tmp_path / "big.parquet", table, row_group_size=10)
    s = datacard.parquet_statistics([str(tmp_path / "big.parquet")], row_cap=30)
    assert s["num_examples"] == 100 and s["partial"] is True
    assert col(s, "i")["column_statistics"]["max"] < 99


def tree(tmp_path):
    """a made-up output tree: answers with census + details, a prefill, a route, a read, a probe, a report"""
    out = tmp_path / "out"
    ans = out / "gc_20260101" / "modela_1b_testb11" / "dsa_test" / "modela_1b"
    rows = []
    for q in range(6):
        for arm in ("b0", "b1"):
            score = 1.0 if (q < 3 if arm == "b0" else q % 2 == 0) else 0.0
            rows.append({"key": f"k{q}", "qid": f"q{q}", "arm": arm, "score": score,
                         "n_out": 64 if q == 5 else 10 + q, "n_in": 20})
    _parquet(ans / "census.parquet", pa.Table.from_pylist(rows))
    det = ans / "gen" / "modela_1b__dsa_test__shard0of1__s11" / "details" / "x" / "details_dsa__b0_t.parquet"
    _parquet(det, pa.table({
        "doc": [{"query": "question " + "w" * 400, "id": str(i), "task_name": "attpatt_dsa_test__b0|0"} for i in range(6)],
        "metric": [{"acc": float(r["score"])} for r in rows if r["arm"] == "b0"],
        "model_response": [{"text": ["answer " + str(i)], "output_tokens": [[1, 2, 3]]} for i in range(6)],
    }))
    pf = out / "pf_20260101" / "gc_20260101__modela_1b_testb11__dsa_test"
    _parquet(pf / "modela_1b" / "rescore_0_0000.parquet", pa.table({
        "key": ["k0", "k1"], "arm": ["b0", "b0"], "n_out": [3, 3], "rank": [[1, 1, 1], [1, 2, 1]],
        "top_ids": [[1, 9, 2, 9, 3, 9], [1, 9, 2, 9, 3, 9]], "lp": [[-0.1] * 3, [-0.2] * 3]}))
    (pf / "log_modela_1b_0.txt").write_text("done\n")
    rt = out / "rt_20260101"
    rt.mkdir(parents=True)
    (rt / "v4_modela_1b_dsa_test_testb11.route.json").write_text(json.dumps({
        "candidates": ["p2", "r7"], "fixed": "p2", "train_questions": 30, "train_seeds": 2, "feature_set": "dec",
        "learner": "ridge", "train_means": {"p2": 1.5, "r7": -0.5},
        "choices": {f"q{i}": {"b0": ["p2", "r7", None, "p2"][i % 4], "b1": "p2"} for i in range(8)}}))
    (rt / "v4_modela_1b_dsa_test_test11.read.json").write_text(json.dumps({
        "b0": {"router_value": 1.0, "fixed_value": 0.5, "insert_share": 0.75, "questions": 8},
        "b1": {"router_value": 3.0, "fixed_value": 1.5, "insert_share": 0.25, "questions": 8},
        "router_value": 2.0, "fixed_value": 1.0}))
    (out / "probe_x").mkdir()
    (out / "probe_x" / "prune.json").write_text(json.dumps({
        "rule": "fin", "cells": {"ma_dsa": {"seeds": 2, "questions": 30}, "mb_dsa": {"seeds": 2, "questions": 30}},
        "summary": {"w16": {"positive_cells": 1}}}))
    (out / "gc_20260101" / "summary.json").write_text(json.dumps({"summary": {"a": 1}, "n": 3}))
    for p in out.rglob("*"):
        os.utime(p, (T0, T0))
    return out, ans, pf


def inv(out, ans, pf):
    g = M.Graph()
    part = M.partition("modela_1b", "dsa", "test", [11])
    a = M.Node(id="n_ans", kind="answers", label="answers", partition=part, metrics={"max_new_tokens": 64},
               paths=[str(ans.relative_to(out)).replace(os.sep, "/"),
                      str(ans.relative_to(out)).replace(os.sep, "/") + "/census.parquet"])
    p = M.Node(id="n_pf", kind="prefill", label="prefill", partition=part,
               paths=[str(pf.relative_to(out)).replace(os.sep, "/")])
    r = M.Node(id="n_route", kind="routing", label="routing", partition=part,
               paths=["rt_20260101/v4_modela_1b_dsa_test_testb11.route.json"])
    rd = M.Node(id="n_read", kind="read", label="read", partition=part,
                paths=["rt_20260101/v4_modela_1b_dsa_test_test11.read.json", "attpatt:tmp/irl/reads.json#x"])
    pr = M.Node(id="n_probe", kind="probe", label="probe", paths=["probe_x/prune.json"])
    rep = M.Node(id="n_rep", kind="report", label="report", paths=["gc_20260101/summary.json"])
    q = M.Node(id=M.qset_id(M.partition("modela_1b", "dsa", "test")), kind="qset", label="q",
               partition=M.partition("modela_1b", "dsa", "test"))
    for n in (a, p, r, rd, pr, rep, q):
        g.add_node(n)
    g.add_arrow(M.Arrow(id="a_gen", type="generate", inputs=[q.id], outputs=["n_ans"]))
    g.add_arrow(M.Arrow(id="a_pf", type="prefill", inputs=["n_ans"], outputs=["n_pf"]))
    return g.to_dict()


def test_cards_per_kind_and_tree_unchanged(tmp_path, snapshot):
    out, ans, pf = tree(tmp_path)
    before = snapshot(out)
    res = datacard.run(inv(out, ans, pf), str(out), str(tmp_path / "cards"), cache=str(tmp_path / "c.sqlite"),
                       workers=1)
    assert snapshot(out) == before                                  # read only
    assert res["cards"] == 7 and res["timeouts"] == 0
    card = lambda nid: json.loads((tmp_path / "cards" / f"{nid}.json").read_text(encoding="utf-8"))  # noqa: E731

    a = card("n_ans")
    assert a["statistics"]["num_examples"] == 12
    assert [f["path"].rsplit("/", 1)[-1] for f in a["files"]].count("census.parquet") == 1   # dir + file path: once
    assert any(f["format"] == "parquet" and f["rows"] == 6 for f in a["files"] if "details_" in f["path"])
    assert len(a["sample"]) == 5
    an = a["analysis"]
    assert an["arms"]["b0"] == {"questions": 6, "accuracy": 0.5, "n_out_mean": round((10 + 11 + 12 + 13 + 14 + 64) / 6, 3),
                                "at_max_length": 1}
    assert an["arms"]["b1"]["accuracy"] == 0.5
    # b0 right on q0..q2, b1 right on q0, q2, q4
    assert an["pairs"] == {"arms": ["b0", "b1"], "both_right": 2, "both_wrong": 2, "only_b0": 1, "only_b1": 1}
    assert an["lighteval"]["metric"] == "acc" and an["lighteval"]["arms"]["b0"]["accuracy"] == 0.5
    ex = an["examples"][0]
    assert len(ex["query"]) <= datacard.STR_CUT + 1 and ex["arm"] == "b0"

    p = card("n_pf")
    assert p["analysis"]["rows"] == 2 and p["analysis"]["positions"]["mean"] == 3
    assert p["analysis"]["check"]["verdict"] in ("match", "partial", "mismatch", "no_answers", "unknown")
    lcol = next(c for c in p["statistics"]["statistics"] if c["column_name"] == "rank")
    assert lcol["column_type"] == "list"
    assert all(len(r["top_ids"]) <= datacard.LIST_CUT for r in p["sample"])

    r = card("n_route")
    assert r["analysis"]["questions"] == 8
    shares = r["analysis"]["choices"]
    assert shares["p2"]["count"] == 4 + 8 and shares["no insertion"]["count"] == 2

    rd = card("n_read")
    assert rd["analysis"]["router_value"] == 2.0 and rd["analysis"]["router_minus_fixed"] == 1.0
    assert rd["analysis"]["insert_share"] == 0.5
    assert [f["path"] for f in rd["files"]] == ["rt_20260101/v4_modela_1b_dsa_test_test11.read.json"]

    pr = card("n_probe")
    assert pr["analysis"]["cells"] == ["ma_dsa", "mb_dsa"]
    assert pr["statistics"]["num_examples"] == 2

    q = card(M.qset_id(M.partition("modela_1b", "dsa", "test")))
    assert q["analysis"]["questions"] == 6 and q["files"] == []

    idx = json.loads((tmp_path / "cards" / "index.json").read_text(encoding="utf-8"))
    assert set(idx["nodes"]) == {"n_ans", "n_pf", "n_route", "n_read", "n_probe", "n_rep",
                                 M.qset_id(M.partition("modela_1b", "dsa", "test"))}


def test_cache_hit_reads_no_file(tmp_path, monkeypatch):
    out, ans, pf = tree(tmp_path)
    d = inv(out, ans, pf)
    datacard.run(d, str(out), str(tmp_path / "c1"), cache=str(tmp_path / "c.sqlite"), workers=1)
    opened = []
    real = datacard._open_parquet
    monkeypatch.setattr(datacard, "_open_parquet", lambda p: opened.append(p) or real(p))
    real_json = datacard._load_json
    monkeypatch.setattr(datacard, "_load_json", lambda p: opened.append(p) or real_json(p))
    res = datacard.run(d, str(out), str(tmp_path / "c2"), cache=str(tmp_path / "c.sqlite"), workers=1)
    assert opened == [] and res["cached"] == res["cards"]
    a1 = (tmp_path / "c1" / "n_ans.json").read_text(encoding="utf-8")
    assert (tmp_path / "c2" / "n_ans.json").read_text(encoding="utf-8") == a1
    # a changed file (new mtime) is read again
    os.utime(ans / "census.parquet", (T0 + 5, T0 + 5))
    res = datacard.run(d, str(out), str(tmp_path / "c3"), cache=str(tmp_path / "c.sqlite"), workers=1)
    assert res["cached"] == res["cards"] - 2                    # the answers and the qset that reads its census
    assert any(p.endswith("census.parquet") for p in opened)


def test_timeout_writes_an_issue_and_goes_on(tmp_path):
    out, ans, pf = tree(tmp_path)
    res = datacard.run(inv(out, ans, pf), str(out), str(tmp_path / "cards"), workers=1, timeout_s=1e-9)
    assert res["timeouts"] >= 1
    a = json.loads((tmp_path / "cards" / "n_ans.json").read_text(encoding="utf-8"))
    assert "统计超时" in a["issues"]


def test_process_pool_gives_the_same_cards(tmp_path):
    out, ans, pf = tree(tmp_path)
    d = inv(out, ans, pf)
    datacard.run(d, str(out), str(tmp_path / "a"), workers=1)
    datacard.run(d, str(out), str(tmp_path / "b"), workers=2)
    for f in sorted(os.listdir(tmp_path / "a")):
        if f == "index.json":
            continue
        assert (tmp_path / "a" / f).read_text(encoding="utf-8") == (tmp_path / "b" / f).read_text(encoding="utf-8"), f


def test_infinite_values_are_counted_not_averaged():
    # real outputs hold inf (a first trial on the real tree stopped on one); stats over the finite values, inf counted apart
    inf = float("inf")
    s = datacard.numeric_stats([1.0, inf, 2.0, None, -inf, float("nan")], False)
    assert s["nan_count"] == 2 and s["inf_count"] == 2
    assert s["min"] == 1.0 and s["max"] == 2.0 and s["mean"] == 1.5
    assert sum(s["histogram"]["hist"]) == 2


def test_card_with_infinite_values_is_written_as_json(tmp_path):
    text = datacard._dump({"sample": [{"x": float("inf"), "y": float("-inf"), "z": float("nan"), "w": 1.5}]})
    back = json.loads(text)
    assert back["sample"][0] == {"x": "inf", "y": "-inf", "z": "nan", "w": 1.5}
    st_ = datacard.json_statistics([{"a": 1.0, "b": float("inf")}, {"a": 2.0, "b": 3.0}])
    datacard._dump(st_)                                  # no ValueError


def test_pool_never_forks_a_threaded_parent():
    # the parent holds Arrow / sqlite threads; fork() there may deadlock a child (CPython warns on Linux)
    import multiprocessing as mp
    ctx = datacard.pool_context()
    assert ctx.get_start_method() != "fork"
    assert ctx.get_start_method() in mp.get_all_start_methods()


def test_experiment_cards_summarise_per_cell(tmp_path):
    out, ans, pf = tree(tmp_path)
    d = inv(out, ans, pf)
    datacard.run(d, str(out), str(tmp_path / "cards"), workers=1)
    doc = {"experiments": [{"id": "e_x", "kind": "answers", "members": ["n_ans"]},
                           {"id": "e_r", "kind": "read", "members": ["n_read"]}],
           "nodes": d["nodes"]}
    n = datacard.experiment_cards(doc, str(tmp_path / "cards"))
    assert n == 2
    e = json.loads((tmp_path / "cards" / "exp_e_x.json").read_text(encoding="utf-8"))
    row = e["cells"]["modela_1b|dsa"]
    assert row["members"] == ["n_ans"] and row["accuracy"] == {"b0": 0.5, "b1": 0.5}
    r = json.loads((tmp_path / "cards" / "exp_e_r.json").read_text(encoding="utf-8"))
    assert r["cells"]["modela_1b|dsa"]["router_value"] == 2.0
