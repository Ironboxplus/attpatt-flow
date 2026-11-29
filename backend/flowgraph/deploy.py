"""flowgraph deploy (runs on the local machine): put a built static export on the remote machine and switch to it.

  1. check the artifact: its sha256 equals the one given, and its build.json names the commit given;
  2. upload it to <root>/releases/<sha>/ (unpacked into a temporary directory, then mv);
  3. remember where <root>/current points (<root>/previous);
  4. switch the <root>/current symlink atomically (ln -sfn to a new name, then mv -T over current);
  5. restart the web unit (systemd-run, a user with Nice=19 and Restart=on-failure, the server bound to the
     configured address only; never 0.0.0.0);
  6. health check: /, /data/graph.json and /api/status answer 200 and /build.json names the commit; on failure the
     symlink goes back to the previous release, the unit is restarted and checked again, and the deploy fails.

The remote side is reached through a Remote (ssh + scp, or a local shell for tests).  Unit and timer command lines
contain no "$" (they go through ssh and systemd-run).  The refresh timer runs `flowgraph refresh` every 30 minutes
and `flowgraph status` every minute; both are transient systemd-run timers (started again after a reboot)."""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tarfile
import time
import urllib.error
import urllib.request

q = shlex.quote


class DeployError(Exception):
    pass


class LocalRemote:
    """the remote machine as a local shell (tests)"""

    def run(self, cmd: str, timeout: int = 600) -> str:
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise DeployError(f"command failed ({r.returncode}): {cmd[:200]}: {r.stderr.strip()[-400:]}")
        return r.stdout

    def put(self, local: str, remote: str) -> None:
        shutil.copyfile(local, remote)


class SshRemote:
    def __init__(self, host: str):
        self.host = host

    def run(self, cmd: str, timeout: int = 600) -> str:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", self.host, cmd], capture_output=True, text=True,
                           timeout=timeout)
        if r.returncode != 0:
            raise DeployError(f"remote command failed ({r.returncode}): {r.stderr.strip()[-400:]}")
        return r.stdout

    def put(self, local: str, remote: str) -> None:
        r = subprocess.run(["scp", "-q", "-o", "BatchMode=yes", local, f"{self.host}:{remote}"], capture_output=True,
                           text=True, timeout=1800)
        if r.returncode != 0:
            raise DeployError(f"scp failed: {r.stderr.strip()[-400:]}")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def same_commit(a: str, b: str) -> bool:
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return len(a) >= 7 and len(b) >= 7 and (a.startswith(b) or b.startswith(a))


def verify_artifact(tgz: str, sha: str, want_sha256: str) -> dict:
    got = sha256(tgz)
    if got != want_sha256.strip().lower():
        raise DeployError(f"sha256 of {os.path.basename(tgz)} is {got}, expected {want_sha256}")
    with tarfile.open(tgz, "r:gz") as t:
        names = t.getnames()
        for n in names:
            if n.startswith("/") or ".." in n.split("/"):
                raise DeployError(f"unsafe path in the artifact: {n}")
        m = next((x for x in names if x.lstrip("./") == "build.json"), None)
        if m is None or "index.html" not in {x.lstrip("./") for x in names}:
            raise DeployError("the artifact has no build.json / index.html at its top")
        b = json.load(t.extractfile(m))
    if not same_commit(b.get("sha", ""), sha):
        raise DeployError(f"build.json names commit {b.get('sha')}, expected {sha}")
    return b


def _get(url: str, timeout: float = 10) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:                 # type: ignore[attr-defined]
        return e.code, b""
    except Exception:                                   # noqa: BLE001 (not up yet)
        return 0, b""


HEALTH_PATHS = ("/", "/data/projects.json", "/api/status")


def health(url: str, sha: str, check_sha=None, retries: int = 10, wait_s: float = 2.0) -> tuple[bool, str]:
    check_sha = check_sha or same_commit
    why = ""
    for _ in range(max(1, retries)):
        codes = {p: _get(url.rstrip("/") + p)[0] for p in HEALTH_PATHS}
        code, body = _get(url.rstrip("/") + "/build.json")
        got = ""
        if code == 200:
            try:
                got = json.loads(body).get("sha", "")
            except ValueError:
                got = ""
        if all(c == 200 for c in codes.values()) and check_sha(got, sha):
            return True, f"ok ({got[:12]})"
        why = f"status {codes}, build.json {code} {got[:12] or '-'} (want {sha[:12]})"
        time.sleep(wait_s)
    return False, why


def _switch(remote, root: str, name: str) -> None:
    remote.run(f"set -e; cd {q(root)}; test -d {q('releases/' + name)}; ln -sfn {q('releases/' + name)} current.new; "
               f"mv -Tf current.new current")


def _restart(remote, d: dict) -> None:
    cmd = d.get("restart") or web_unit_command(d)
    remote.run(cmd)


def deploy(tgz: str, sha: str, want_sha256: str, d: dict, remote, log=print) -> dict:
    build = verify_artifact(tgz, sha, want_sha256)
    root, up = d["root"], d["upload"]
    name = sha
    log(f"artifact ok: build.json {build.get('sha')} built {build.get('built')}")
    remote.run(f"mkdir -p {q(root + '/releases')} {q(up)}")
    dst = f"{up}/web-{name}.tgz"
    remote.put(tgz, dst)
    rel, tmp = f"{root}/releases/{name}", f"{root}/releases/{name}.tmp"
    remote.run(f"set -e; rm -rf {q(tmp)}; mkdir -p {q(tmp)}; tar -xzf {q(dst)} -C {q(tmp)}; rm -rf {q(rel)}; "
               f"mv {q(tmp)} {q(rel)}; rm -f {q(dst)}")
    log(f"uploaded to releases/{name}")
    prev = remote.run(f"readlink {q(root + '/current')} || true").strip()
    prev = os.path.basename(prev.rstrip("/")) or None
    if prev == name:
        prev = remote.run(f"cat {q(root + '/previous')} 2>/dev/null || true").strip() or None
    elif prev:
        remote.run(f"echo {q(prev)} > {q(root + '/previous.new')} && mv -f {q(root + '/previous.new')} "
                   f"{q(root + '/previous')}")
    _switch(remote, root, name)
    log(f"current -> releases/{name} (previous {prev or '-'})")
    _restart(remote, d)
    ok, why = health(d["url"], sha, d.get("check_sha"), d.get("health_retries", 10), d.get("health_wait_s", 2.0))
    if ok:
        log(f"health check {why}")
        return {"current": name, "previous": prev, "release": rel}
    log(f"health check failed: {why}")
    if not prev:
        raise DeployError(f"health check failed ({why}); no previous release to go back to")
    _switch(remote, root, prev)
    _restart(remote, d)
    ok2, why2 = health(d["url"], prev, None, d.get("health_retries", 10), d.get("health_wait_s", 2.0))
    raise DeployError(f"health check failed ({why}); rolled back to {prev} (check after roll back: "
                      f"{'ok' if ok2 else why2})")


# ---------------------------------------------------------------- units (no "$" anywhere: ssh + systemd-run)

def _env(d: dict) -> list[str]:
    env = [f"PYTHONPATH={d['code']}", "PYTHONDONTWRITEBYTECODE=1", "OMP_NUM_THREADS=4", "OPENBLAS_NUM_THREADS=4"]
    if d.get("attpatt_root"):
        env.append(f"ATTPATT_ROOT={d['attpatt_root']}")
    return [x for e in env for x in ("--setenv", e)]


def _check(d: dict) -> None:
    host = str(d.get("host") or "")
    if not host or host in ("0.0.0.0", "::", "*"):
        raise DeployError("the web unit binds one configured address; refusing an empty or all-interfaces host")
    for k in ("unit", "user", "python", "code", "root", "data"):
        if not d.get(k):
            raise DeployError(f"deploy.{k} is not set")


def web_unit_command(d: dict) -> str:
    _check(d)
    u = d["unit"]
    run = ["sudo", "systemd-run", "--unit", u, "--uid", d["user"], "--gid", d["user"], "-p", "Nice=19",
           "-p", "Restart=on-failure", "-p", "RestartSec=5", "-p", f"WorkingDirectory={d['root']}", *_env(d),
           d["python"], "-m", "flowgraph", "serve", "--host", str(d["host"]), "--port", str(int(d["port"])),
           "--static", f"{d['root']}/current", "--data", d["data"]]
    cmd = (f"sudo systemctl stop {q(u)} 2>/dev/null; sudo systemctl reset-failed {q(u)} 2>/dev/null; "
           + " ".join(q(x) for x in run))
    if "$" in cmd:
        raise DeployError("a unit command line must not contain $")
    return cmd


def timer_commands(d: dict) -> list[str]:
    _check(d)
    name = d.get("refresh_unit") or "attpatt-flow-refresh"
    mins = int(d.get("refresh_minutes", 30))
    base = ["sudo", "systemd-run", "--uid", d["user"], "--gid", d["user"], "-p", "Nice=19",
            "-p", f"WorkingDirectory={d['work']}", *_env(d)]
    refresh = base[:2] + ["--unit", name, "--on-active=2min", f"--on-unit-active={mins}min"] + base[2:] + \
        [d["python"], "-m", "flowgraph", "refresh", "--config", d["config"], "--data", d["data"],
         "--workers", str(int(d.get("workers", 16)))]
    status = base[:2] + ["--unit", name + "-status", "--on-active=30s", "--on-unit-active=1min"] + base[2:] + \
        [d["python"], "-m", "flowgraph", "status", "--out-root", d["out_root"], "--config", d["config"],
         "--out", d["data"] + "/" + str(d.get("project") or "default") + "/status.json"]
    out = []
    for unit, cmd in ((name, refresh), (name + "-status", status)):
        out.append(f"sudo systemctl stop {q(unit)}.timer {q(unit)}.service 2>/dev/null; "
                   f"sudo systemctl reset-failed {q(unit)}.timer {q(unit)}.service 2>/dev/null; "
                   + " ".join(q(x) for x in cmd))
    if any("$" in c for c in out):
        raise DeployError("a unit command line must not contain $")
    return out


def install_code(d: dict, remote, log=print) -> None:
    """the flowgraph package into deploy.code (its own directory: the scheduler's code copy is never touched)"""
    from . import sync
    local_tmp = os.path.join(sync.REPO, ".flowgraph")
    os.makedirs(local_tmp, exist_ok=True)
    tar = os.path.join(local_tmp, "flowgraph_web_pkg.tgz")
    n = sync.package_tar(tar)
    up = d["upload"]
    remote.put(tar, f"{up}/flowgraph_web_pkg.tgz")
    code = d["code"]
    remote.run(f"set -e; rm -rf {q(code + '.new')}; mkdir -p {q(code + '.new')}; "
               f"tar -xzf {q(up + '/flowgraph_web_pkg.tgz')} -C {q(code + '.new')}; rm -rf {q(code + '.old')}; "
               f"if [ -d {q(code)} ]; then mv {q(code)} {q(code + '.old')}; fi; mv {q(code + '.new')} {q(code)}; "
               f"rm -f {q(up + '/flowgraph_web_pkg.tgz')}")
    log(f"installed {n} files into deploy.code")
