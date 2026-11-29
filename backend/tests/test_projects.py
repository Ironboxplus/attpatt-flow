"""One graph = one project: data/projects.json + data/<project>/ (graph.json, meta.json, status.json, cards/), the
migration of a flat data directory (originals kept), per-project API answers that never mix projects."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from flowgraph import build, export, projects, scan_local, scan_out, serve
from flowgraph import model as M


def tiny_graph(tag: str) -> M.Graph:
    g = M.Graph()
    for i in range(2):
        g.add_node(M.Node(id=M.plain_id("answers", tag, str(i)), kind="answers", label=f"{tag}-{i}",
                          partition=M.partition("modela_1b", "dsa", "test", [i]), paths=[f"{tag}_root/modela_1b_s{i}"]))
    return g


CFG = {"models": {"modela_1b": ["ma"]}, "suites": {"dsa_test": {"dataset": "dsa", "split": "test"}},
       "cells": {"models": ["modela_1b"], "datasets": ["dsa"]}}


def write_project(root, pid, name, tag):
    cfg = dict(CFG, project={"id": pid, "name": name})
    d = projects.snapshot_dir(str(root), cfg)
    export.write(tiny_graph(tag), cfg, d)
    with open(f"{d}/status.json", "w", encoding="utf-8") as f:
        json.dump({"running": [{"unit": f"u-{pid}", "paths": [], "card": None, "command": ""}], "cards": []}, f)
    projects.register(str(root), cfg)
    return d


def test_project_comes_from_the_config_and_is_written_into_graph_json(tmp_path):
    d = write_project(tmp_path, "proj_a", "Project A", "a")
    doc = json.loads(open(f"{d}/graph.json", encoding="utf-8").read())
    assert doc["project"] == {"id": "proj_a", "name": "Project A"}
    assert d.replace("\\", "/").endswith("/proj_a")
    assert projects.project_of({}) == {"id": "default", "name": "default"}
    with pytest.raises(ValueError):
        projects.project_of({"project": {"id": "../x"}})


def test_register_keeps_order_and_updates_names(tmp_path):
    write_project(tmp_path, "proj_a", "Project A", "a")
    write_project(tmp_path, "proj_b", "Project B", "b")
    projects.register(str(tmp_path), {"project": {"id": "proj_a", "name": "A renamed"}})
    lst = projects.load(str(tmp_path))
    assert [p["id"] for p in lst] == ["proj_a", "proj_b"]
    assert lst[0] == {"id": "proj_a", "name": "A renamed", "path": "proj_a"}


def test_flat_directory_is_one_project_and_migrates_with_originals_kept(tmp_path):
    flat = tmp_path / "data"
    export.write(tiny_graph("f"), CFG, str(flat))
    (flat / "status.json").write_text("{}", encoding="utf-8")
    (flat / "cards").mkdir()
    (flat / "cards" / "n_1.json").write_text("{}", encoding="utf-8")
    lst = projects.load(str(flat))
    assert lst == [{"id": "default", "name": "default", "path": ""}]       # read in place until migrated
    before = sorted(p.name for p in flat.iterdir())
    moved = projects.migrate_flat(str(flat), {"project": {"id": "proj_m", "name": "Migrated"}})
    assert sorted(moved) == ["cards", "graph.json", "meta.json", "status.json"]
    for name in before:
        assert (flat / name).exists()                                      # originals kept
    assert (flat / "proj_m" / "graph.json").read_bytes() == (flat / "graph.json").read_bytes()
    assert (flat / "proj_m" / "cards" / "n_1.json").exists()
    assert projects.load(str(flat)) == [{"id": "proj_m", "name": "Migrated", "path": "proj_m"}]
    assert projects.migrate_flat(str(flat), {"project": {"id": "proj_m", "name": "Migrated"}}) == []   # once


def start(srv):
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


def get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None


def test_two_projects_never_mix(tmp_path):
    write_project(tmp_path, "proj_a", "Project A", "a")
    write_project(tmp_path, "proj_b", "Project B", "b")
    srv = serve.make_server(str(tmp_path), "127.0.0.1", 0)
    base = start(srv)
    try:
        code, lst = get(base + "/api/projects")
        assert code == 200 and [p["id"] for p in lst["projects"]] == ["proj_a", "proj_b"]
        labels = lambda doc: sorted(n["label"] for n in doc["nodes"])            # noqa: E731
        assert labels(get(base + "/api/graph")[1]) == ["a-0", "a-1"]             # default = first project
        assert labels(get(base + "/api/graph?project=proj_b")[1]) == ["b-0", "b-1"]
        b_node = get(base + "/api/graph?project=proj_b")[1]["nodes"][0]["id"]
        assert get(base + f"/api/node/{b_node}?project=proj_b")[0] == 200
        assert get(base + f"/api/node/{b_node}?project=proj_a")[0] == 404         # not across projects
        assert get(base + "/api/status?project=proj_b")[1]["running"][0]["unit"] == "u-proj_b"
        assert get(base + "/api/status")[1]["running"][0]["unit"] == "u-proj_a"
        assert get(base + "/api/meta?project=proj_b")[0] == 200
        assert get(base + "/api/graph?project=nope")[0] == 404
        assert get(base + "/data/proj_b/graph.json")[1]["project"]["id"] == "proj_b"
        assert [p["id"] for p in get(base + "/data/projects.json")[1]] == ["proj_a", "proj_b"]
    finally:
        srv.shutdown()


def test_flat_layout_still_served(tmp_path):
    export.write(tiny_graph("f"), CFG, str(tmp_path))
    srv = serve.make_server(str(tmp_path), "127.0.0.1", 0)
    base = start(srv)
    try:
        assert [p["id"] for p in get(base + "/api/projects")[1]["projects"]] == ["default"]
        assert [p["path"] for p in get(base + "/data/projects.json")[1]] == [""]
        assert len(get(base + "/api/graph")[1]["nodes"]) == 2
    finally:
        srv.shutdown()


def test_refresh_writes_into_the_project_directory(out_tree, cfg, tmp_path):
    from flowgraph import refresh
    c = dict(cfg, project={"id": "proj_r", "name": "R"}, remote={"out_root": str(out_tree), "work": str(tmp_path / "w")})
    (tmp_path / "w").mkdir()
    data = tmp_path / "data"
    res = refresh.run(c, str(data), workers=1, log=lambda *_: None)
    assert res["project"] == "proj_r"
    assert (data / "proj_r" / "graph.json").exists() and (data / "proj_r" / "status.json").exists()
    assert (data / "proj_r" / "cards" / "index.json").exists()
    assert projects.load(str(data))[0]["id"] == "proj_r"
    assert not (data / "graph.json").exists()


def test_snapshot_upload_tar_is_per_project(tmp_path):
    from flowgraph import sync
    d = write_project(tmp_path, "proj_a", "Project A", "a")
    names = sync.snapshot_members(d, "proj_a")
    assert "data/proj_a/graph.json" in names and "data/proj_a/status.json" in names
    assert all(n.startswith("data/proj_a/") for n in names)


def test_real_pipeline_with_a_project(out_tree, local_repo, cfg, journals, tmp_path):
    a = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    b = scan_local.inventory(str(local_repo), cfg)
    g, _ = build.build([a.to_dict(), b.to_dict()], cfg, [str(p) for p in journals])
    c = dict(cfg, project={"id": "proj_x", "name": "X"})
    export.write(g, c, projects.snapshot_dir(str(tmp_path), c))
    doc = json.loads((tmp_path / "proj_x" / "graph.json").read_text(encoding="utf-8"))
    assert export.validate(doc) == [] and doc["project"]["id"] == "proj_x"
