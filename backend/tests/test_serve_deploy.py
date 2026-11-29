"""Static export serving (files, index fallback, /data, /api), the required --host, and the deploy command against a
local stand-in for the remote machine (releases/, current, health check, roll back)."""
import hashlib
import json
import os
import pathlib
import tarfile
import threading
import urllib.error
import urllib.request

import pytest

from flowgraph import build, cli, deploy, export, scan_local, scan_out, serve


@pytest.fixture()
def data_dir(out_tree, local_repo, cfg, journals, tmp_path):
    a = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    b = scan_local.inventory(str(local_repo), cfg)
    g, _ = build.build([a.to_dict(), b.to_dict()], cfg, [str(p) for p in journals])
    d = tmp_path / "data"
    export.write(g, cfg, str(d))
    (d / "cards").mkdir()
    (d / "cards" / "n_x.json").write_text(json.dumps({"id": "n_x"}), encoding="utf-8")
    (d / "status.json").write_text(json.dumps({"running": [], "cards": []}), encoding="utf-8")
    return d


def site(root: pathlib.Path, sha: str) -> pathlib.Path:
    (root / "_next" / "static").mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text("<html>index " + sha + "</html>", encoding="utf-8")
    (root / "404.html").write_text("<html>not found</html>", encoding="utf-8")
    (root / "_next" / "static" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (root / "build.json").write_text(json.dumps({"sha": sha, "built": "2026-01-01T00:00:00Z"}), encoding="utf-8")
    return root


def start(srv):
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


def get(url):
    with urllib.request.urlopen(url) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


def test_static_index_fallback_data_and_api(data_dir, tmp_path):
    static = site(tmp_path / "out", "abc")
    srv = serve.make_server(str(data_dir), "127.0.0.1", 0, static_dir=str(static))
    base = start(srv)
    try:
        code, ctype, body = get(base + "/")
        assert code == 200 and b"index abc" in body and ctype.startswith("text/html")
        code, ctype, body = get(base + "/_next/static/app.js")
        assert code == 200 and "javascript" in ctype
        code, _, body = get(base + "/some/client/route")                 # client-side route: index.html
        assert code == 200 and b"index abc" in body
        code, ctype, body = get(base + "/data/graph.json")
        assert code == 200 and json.loads(body)["schema"] == 1 and ctype.startswith("application/json")
        assert json.loads(get(base + "/data/cards/n_x.json")[2]) == {"id": "n_x"}
        assert json.loads(get(base + "/build.json")[2])["sha"] == "abc"
        assert get(base + "/api/status")[0] == 200
        for bad in ("/data/../graph.json", "/data/%2e%2e/%2e%2e/etc/passwd", "/data/nothere.json", "/api/nothing"):
            with pytest.raises(urllib.error.HTTPError) as e:
                get(base + bad)
            assert e.value.code == 404, bad
    finally:
        srv.shutdown()


def test_static_dir_behind_a_symlink_is_resolved_per_request(data_dir, tmp_path):
    if not hasattr(os, "symlink"):
        pytest.skip("no symlinks")
    a, b = site(tmp_path / "rel" / "a", "aaa"), site(tmp_path / "rel" / "b", "bbb")
    cur = tmp_path / "current"
    try:
        os.symlink(a, cur, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not permitted here")
    srv = serve.make_server(str(data_dir), "127.0.0.1", 0, static_dir=str(cur))
    base = start(srv)
    try:
        assert json.loads(get(base + "/build.json")[2])["sha"] == "aaa"
        os.remove(cur)
        os.symlink(b, cur, target_is_directory=True)
        assert json.loads(get(base + "/build.json")[2])["sha"] == "bbb"
    finally:
        srv.shutdown()


def test_serve_needs_host(data_dir, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["serve", "--data", str(data_dir)])
    assert e.value.code == 2
    assert "--host" in capsys.readouterr().err


def artifact(tmp_path: pathlib.Path, sha: str, good: bool = True) -> tuple[pathlib.Path, str]:
    root = site(tmp_path / f"build_{sha}", sha if good else "other")
    tgz = tmp_path / f"web-out-{sha}.tgz"
    with tarfile.open(tgz, "w:gz") as t:
        for p in sorted(root.rglob("*")):
            t.add(p, arcname=str(p.relative_to(root)).replace(os.sep, "/"))
    return tgz, hashlib.sha256(tgz.read_bytes()).hexdigest()


@pytest.mark.skipif(os.name == "nt", reason="symlink switch is exercised on Linux (CI and the remote machine)")
def test_deploy_switches_checks_and_rolls_back(data_dir, tmp_path):
    remote = tmp_path / "remote"
    (remote / "upload").mkdir(parents=True)
    srv = serve.make_server(str(data_dir), "127.0.0.1", 0, static_dir=str(remote / "web" / "current"))
    base = start(srv)
    dcfg = {"root": str(remote / "web"), "upload": str(remote / "upload"), "url": base,
            "restart": "true", "health_retries": 2, "health_wait_s": 0.05}
    r = deploy.LocalRemote()
    try:
        tgz1, s1 = artifact(tmp_path, "1111111")
        res = deploy.deploy(str(tgz1), "1111111", s1, dcfg, r, log=lambda *_: None)
        assert res["current"] == "1111111" and res["previous"] is None
        assert os.path.realpath(remote / "web" / "current").endswith("1111111")
        assert json.loads(get(base + "/build.json")[2])["sha"] == "1111111"

        tgz2, s2 = artifact(tmp_path, "2222222")
        res = deploy.deploy(str(tgz2), "2222222", s2, dcfg, r, log=lambda *_: None)
        assert res["current"] == "2222222" and res["previous"] == "1111111"

        # wrong sha256: refused before anything is uploaded
        with pytest.raises(deploy.DeployError, match="sha256"):
            deploy.deploy(str(tgz2), "2222222", "0" * 64, dcfg, r, log=lambda *_: None)
        # build.json names another commit: refused before upload
        tgz3, s3 = artifact(tmp_path, "3333333", good=False)
        with pytest.raises(deploy.DeployError, match="build.json"):
            deploy.deploy(str(tgz3), "3333333", s3, dcfg, r, log=lambda *_: None)
        assert not (remote / "web" / "releases" / "3333333").exists()

        # health check fails after the switch (the server answers with another build): back to the previous one
        tgz4, s4 = artifact(tmp_path, "4444444")
        bad = dict(dcfg, url=base, check_sha=lambda got, want: False)
        with pytest.raises(deploy.DeployError, match="rolled back to 2222222"):
            deploy.deploy(str(tgz4), "4444444", s4, bad, r, log=lambda *_: None)
        assert os.path.realpath(remote / "web" / "current").endswith("2222222")
        assert json.loads(get(base + "/build.json")[2])["sha"] == "2222222"
        assert (remote / "web" / "releases" / "4444444").exists()          # kept for inspection, not current
    finally:
        srv.shutdown()


def test_unit_and_timer_commands_have_no_dollar_and_bind_the_given_host():
    d = {"ssh": "box", "root": "/srv/flow/web", "data": "/srv/flow/data", "host": "127.0.0.1", "port": 8770,
         "unit": "flow-web", "python": "/srv/py/bin/python", "code": "/srv/flow/code", "user": "runner",
         "refresh_unit": "flow-refresh", "config": "/srv/flow/config.json", "out_root": "/srv/out",
         "work": "/srv/flow", "refresh_minutes": 30, "attpatt_root": "/srv/attpatt"}
    web = deploy.web_unit_command(d)
    assert "$" not in web and "--host 127.0.0.1" in web and "--port 8770" in web and "0.0.0.0" not in web
    assert "--static /srv/flow/web/current" in web and "Nice=19" in web and "Restart=on-failure" in web
    timers = deploy.timer_commands(d)
    assert all("$" not in c for c in timers)
    assert any("--on-unit-active=30min" in c for c in timers) and any("--on-unit-active=1min" in c for c in timers)
    # status.json goes into the project's directory (data/<project>/), the refresh gets the data root
    pt = deploy.timer_commands(dict(d, project="proj_a"))
    assert any("--out /srv/flow/data/proj_a/status.json" in c for c in pt)
    assert any("refresh" in c and "--data /srv/flow/data " in c + " " for c in pt)
    assert "/data/projects.json" in deploy.HEALTH_PATHS
    with pytest.raises(deploy.DeployError):
        deploy.web_unit_command(dict(d, host="0.0.0.0"))
