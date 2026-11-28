"""Fingerprints: the same request gives the same id; partitions are part of the identity."""
import pytest

from flowgraph import model


def test_arrow_id_stable_and_order_free():
    a = model.arrow_id("generate", ["n_b", "n_a"], {"seed": 3, "arms": {"p2": "x", "b0": "y"}})
    b = model.arrow_id("generate", ["n_a", "n_b"], {"arms": {"b0": "y", "p2": "x"}, "seed": 3})
    assert a == b
    assert a.startswith("a_") and len(a) == 18


def test_any_param_change_changes_the_id():
    base = {"seed": 3, "arms": {"p2": "x"}, "settings": {"max_new_tokens": 32}}
    ids = {model.arrow_id("generate", ["n_a"], base)}
    for change in ({"seed": 4}, {"arms": {"p2": "y"}}, {"settings": {"max_new_tokens": 64}}):
        ids.add(model.arrow_id("generate", ["n_a"], {**base, **change}))
    ids.add(model.arrow_id("prefill", ["n_a"], base))
    ids.add(model.arrow_id("generate", ["n_a", "n_b"], base))
    assert len(ids) == 6


def test_partition_enters_the_fingerprint():
    p1 = model.partition(model="m", dataset="d", split="train", seeds=[3], qrange="all")
    p2 = model.partition(model="m", dataset="d", split="test", seeds=[3], qrange="all")
    assert model.qset_id(p1) != model.qset_id(p2)
    a1 = model.arrow_id("generate", ["n_a"], {"seed": 3}, p1)
    a2 = model.arrow_id("generate", ["n_a"], {"seed": 3}, p2)
    assert a1 != a2
    assert model.output_id(a1, "answers") != model.output_id(a1, "prefill")


def test_partition_normalises_seeds():
    p = model.partition(model="m", dataset="d", split="train", seeds=[4, 3, 3])
    assert p["seeds"] == [3, 4]
    assert p["range"] == "all"


def test_every_node_has_a_complete_partition():
    # notes and unclassified nodes carry no model / dataset; the web view still reads partition.seeds
    n = model.Node(id="n_x", kind="note", label="logs")
    assert n.partition == model.partition()
    m = model.Node(id="n_y", kind="answers", label="y", partition={"model": "m1"})
    assert m.partition == model.partition("m1")


def test_node_and_arrow_validation():
    n = model.Node(id="n_x", kind="answers", label="x")
    n.validate()
    with pytest.raises(ValueError):
        model.Node(id="n_y", kind="nonsense", label="y").validate()
    with pytest.raises(ValueError):
        model.Node(id="n_y", kind="read", label="y", status="weird").validate()
    a = model.Arrow(id="a_x", type="read", inputs=["n_x"], outputs=["n_y"])
    a.validate()
    with pytest.raises(ValueError):
        model.Arrow(id="a_x", type="read", inputs=[], outputs=[], edge_source="guess").validate()


def test_graph_roundtrip_and_dangling_check():
    g = model.Graph()
    g.add_node(model.Node(id="n_a", kind="qset", label="a"))
    g.add_node(model.Node(id="n_b", kind="answers", label="b"))
    g.add_arrow(model.Arrow(id="a_1", type="generate", inputs=["n_a"], outputs=["n_b"]))
    d = g.to_dict()
    g2 = model.Graph.from_dict(d)
    assert g2.to_dict() == d
    assert g.problems() == []
    g.add_arrow(model.Arrow(id="a_2", type="read", inputs=["n_missing"], outputs=["n_b"]))
    assert any("n_missing" in p for p in g.problems())


def test_add_node_twice_merges_paths_not_duplicates():
    g = model.Graph()
    g.add_node(model.Node(id="n_a", kind="answers", label="a", paths=["x"]))
    g.add_node(model.Node(id="n_a", kind="answers", label="a", paths=["y"]))
    assert len(g.nodes) == 1
    assert g.nodes["n_a"].paths == ["x", "y"]
