"""Export schema, cell summaries (per cell, never across datasets), sharding, query filters, HTTP API, rules."""
import json
import threading
import urllib.request

import pytest

from flowgraph import build, export, query, rules, scan_local, scan_out, serve


@pytest.fixture()
def graph(out_tree, local_repo, cfg, journals):
    a = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    b = scan_local.inventory(str(local_repo), cfg)
    g, _ = build.build([a.to_dict(), b.to_dict()], cfg, [str(p) for p in journals])
    return g


def test_export_schema(graph, cfg, tmp_path):
    meta = export.write(graph, cfg, str(tmp_path / "data"), sources={"out": "fixture"})
    d = json.loads((tmp_path / "data" / "graph.json").read_text(encoding="utf-8"))
    assert export.validate(d) == []
    m = json.loads((tmp_path / "data" / "meta.json").read_text(encoding="utf-8"))
    assert m["counts"]["nodes"] == len(d["nodes"]) == meta["counts"]["nodes"]
    assert m["counts"]["unclassified"] == len(d["unclassified"])
    assert set(d) >= {"schema", "nodes", "arrows", "events", "cells", "unclassified"}


def test_validate_rejects_bad_documents(graph, cfg):
    d = export.document(graph, cfg)
    d["nodes"][0]["kind"] = "nope"
    d["arrows"].append({"id": "a_z", "type": "read", "inputs": ["n_missing"], "outputs": [], "edge_source": "structural"})
    errs = export.validate(d)
    assert any("kind" in e for e in errs) and any("n_missing" in e for e in errs)


def test_cells_are_per_cell(graph, cfg):
    d = export.document(graph, cfg)
    cells = {(c["model"], c["dataset"]): c for c in d["cells"]}
    assert set(cells) == {("modela_1b", "dsa"), ("modela_1b", "dsb"), ("modelb_2b", "dsa"), ("modelb_2b", "dsb")}
    c = cells[("modela_1b", "dsa")]
    assert c["latest"]["router_value"] == 2.0 and c["latest"]["router_minus_fixed"] == 1.0
    assert c["latest"]["seeds"] == [11]
    assert c["counts"]["answers"] >= 3
    assert "dataset" not in [k for k in d.get("summary", {})]           # no cross-dataset mean anywhere


def test_sharding_when_too_big(graph, cfg, tmp_path):
    meta = export.write(graph, cfg, str(tmp_path / "s"), max_bytes=2000)
    d = json.loads((tmp_path / "s" / "graph.json").read_text(encoding="utf-8"))
    assert meta["sharded"] is True and d["sharded"] is True
    assert d["shards"] and all((tmp_path / "s" / s["file"]).exists() for s in d["shards"])
    total = len(d["nodes"]) + sum(len(json.loads((tmp_path / "s" / s["file"]).read_text(encoding="utf-8"))["nodes"])
                                  for s in d["shards"])
    assert total == len(graph.nodes)


def test_query_filters(graph, cfg):
    d = export.document(graph, cfg)
    r = query.filter_graph(d, model="modela_1b", split="test")
    assert r["nodes"] and all(n["partition"].get("model") == "modela_1b" and n["partition"].get("split") == "test"
                              for n in r["nodes"])
    ids = {n["id"] for n in r["nodes"]}
    assert all(set(a["inputs"]) | set(a["outputs"]) <= ids for a in r["arrows"])
    assert all(n["kind"] == "read" for n in query.filter_graph(d, kind="read")["nodes"])
    assert {n["label"] for n in query.filter_graph(d, q="p2s3")["nodes"]} >= {"modela_1b_p2s3/dsa_train"}
    late = query.filter_graph(d, since="2026-05-01T00:00:00Z")
    assert all((n.get("updated") or "") >= "2026-05-01" for n in late["nodes"])


def test_lineage(graph, cfg):
    d = export.document(graph, cfg)
    read = next(n for n in d["nodes"] if n["label"] == "v4_modela_1b_dsa_test_test11")
    lin = query.lineage(d, read["id"])
    labels = {d_["label"] for d_ in lin["upstream"]}
    assert "modela_1b_p2s3/dsa_train" in labels
    assert lin["downstream"] == []


def test_selection_on_test_side_is_refused(graph, cfg):
    d = export.document(graph, cfg)
    test_node = next(n for n in d["nodes"] if n["partition"].get("split") == "test" and n["kind"] == "prefill")
    train_node = next(n for n in d["nodes"] if n["partition"].get("split") == "train" and n["kind"] == "prefill")
    rules.check_selection_inputs("train_router", [train_node])
    for t in ("screen", "decide", "train_router"):
        with pytest.raises(rules.RuleError):
            rules.check_selection_inputs(t, [train_node, test_node])
    rules.check_selection_inputs("route", [test_node])           # test side is fine for route / read


def test_http_api(graph, cfg, tmp_path):
    export.write(graph, cfg, str(tmp_path / "d"))
    srv = serve.make_server(str(tmp_path / "d"), "127.0.0.1", 0, status_fn=lambda: {"running": [], "cards": []})
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        g = json.load(urllib.request.urlopen(base + "/api/graph?kind=read&model=modela_1b"))
        assert g["nodes"] and all(n["kind"] == "read" for n in g["nodes"])
        nid = g["nodes"][0]["id"]
        n = json.load(urllib.request.urlopen(base + f"/api/node/{nid}"))
        assert n["node"]["id"] == nid and "upstream" in n and "producer" in n
        ev = json.load(urllib.request.urlopen(base + "/api/events?since=2026-01-01T00:00:00Z"))
        assert isinstance(ev["events"], list) and ev["events"]
        st = json.load(urllib.request.urlopen(base + "/api/status"))
        assert st == {"running": [], "cards": []}
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/api/node/n_nothere")
        assert e.value.code == 404
    finally:
        srv.shutdown()
