"""Selection spec -> manifest: experiments, nodes and filters across projects, "<project>/<id>" references,
unresolved items listed (never dropped silently); CLI and API are read-only."""
import json
import os
import threading
import urllib.parse
import urllib.request

from flowgraph import cli, export, projects, selection, serve
from flowgraph import model as M

CFG = {"models": {"modela_1b": ["ma"], "modelb_2b": ["mb"]},
       "suites": {"dsa_test": {"dataset": "dsa", "split": "test"}, "dsa_train": {"dataset": "dsa", "split": "train"}},
       "cells": {"models": ["modela_1b", "modelb_2b"], "datasets": ["dsa"]}}


def project(root, pid):
    g = M.Graph()
    for model in ("modela_1b", "modelb_2b"):
        for split in ("train", "test"):
            for seed in (1, 2):
                path = f"{pid}_gc/{model}_s{seed}/dsa_{split}"
                g.add_node(M.Node(id=M.plain_id("answers", pid, path), kind="answers", label=path,
                                  partition=M.partition(model, "dsa", split, [seed]), paths=[path], arms=["b0", "b1"],
                                  machine="box-a" if model == "modela_1b" else "box-b",
                                  status="failed" if (model, split, seed) == ("modelb_2b", "test", 2) else "ok"))
    cfg = dict(CFG, project={"id": pid, "name": pid.upper()})
    export.write(g, cfg, projects.snapshot_dir(str(root), cfg))
    projects.register(str(root), cfg)
    return g


def test_filter_experiment_node_and_unresolved(tmp_path):
    ga = project(tmp_path, "proj_a")
    project(tmp_path, "proj_b")
    doc_a = json.loads((tmp_path / "proj_a" / "graph.json").read_text(encoding="utf-8"))
    exp = next(e for e in doc_a["experiments"] if e["kind"] == "answers")
    one = sorted(ga.nodes)[0]
    spec = {"items": [
        {"project": "proj_a", "filter": {"model": "modela_1b", "split": "test", "seeds": [2]}},
        {"project": "proj_b", "filter": {"status": ["failed"]}},
        {"project": "proj_a", "experiment": exp["id"]},
        {"node": f"proj_a/{one}"},
        {"project": "proj_a", "node": "n_missing"},
        {"project": "nope", "filter": {}},
        {"project": "proj_a", "filter": {"dataset": "dsz"}},
    ]}
    m = selection.resolve(spec, str(tmp_path))
    refs = [i["ref"] for i in m["items"]]
    assert len(refs) == len(set(refs))                                     # no duplicates across spec items
    assert all(r.split("/", 1)[0] in ("proj_a", "proj_b") and r.split("/", 1)[1].startswith("n_") for r in refs)
    first = [i for i in m["items"] if i["ref"].startswith("proj_a/") and i["partition"]["split"] == "test"
             and i["partition"]["seeds"] == [2] and i["partition"]["model"] == "modela_1b"]
    assert len(first) == 1 and first[0]["machine"] == "box-a" and first[0]["arms"] == ["b0", "b1"]
    b = [i for i in m["items"] if i["ref"].startswith("proj_b/")]
    assert len(b) == 1 and b[0]["status"] == "failed"
    assert {f"proj_a/{x}" for x in exp["members"]} <= set(refs)           # the whole experiment
    assert f"proj_a/{one}" in refs
    reasons = sorted(u["reason"] for u in m["unresolved"])
    assert reasons == ["no node n_missing in project proj_a", "no project nope", "the filter matched nothing"]
    assert m["projects"] == ["proj_a", "proj_b"] and m["project"] is None
    for i in m["items"]:
        assert set(i) == {"ref", "kind", "partition", "arms", "paths", "machine", "status", "label"}


def test_single_project_manifest_and_schema(tmp_path):
    project(tmp_path, "proj_a")
    m = selection.resolve({"items": [{"project": "proj_a", "filter": {"kind": "answers", "model": ["modelb_2b"]}}]},
                          str(tmp_path))
    assert m["project"] == "proj_a" and len(m["items"]) == 4 and m["unresolved"] == []
    errs = selection.validate_spec({"items": [{"project": "p", "filter": {"colour": "red"}}]})
    assert errs and "colour" in errs[0]
    assert selection.validate_spec({"items": [{"node": "no-slash"}]})             # a node needs a project
    assert "items" in selection.SCHEMA["properties"]


def test_cli_and_api_are_read_only(tmp_path, capsys):
    project(tmp_path, "proj_a")
    before = {p: os.path.getmtime(os.path.join(dp, p)) for dp, _, fs in os.walk(tmp_path) for p in fs}
    spec = {"items": [{"project": "proj_a", "filter": {"seeds": [1]}}]}
    sp = tmp_path / "spec.json"
    sp.write_text(json.dumps(spec), encoding="utf-8")
    assert cli.main(["select", "--spec", str(sp), "--data", str(tmp_path)]) == 0
    m = json.loads(capsys.readouterr().out)
    assert len(m["items"]) == 4
    srv = serve.make_server(str(tmp_path), "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/select?spec=" + urllib.parse.quote(json.dumps(spec))
        with urllib.request.urlopen(url) as r:
            assert json.loads(r.read())["items"] == m["items"]
    finally:
        srv.shutdown()
    after = {p: os.path.getmtime(os.path.join(dp, p)) for dp, _, fs in os.walk(tmp_path) for p in fs if p != "spec.json"}
    assert {k: v for k, v in before.items() if k in after} == after
