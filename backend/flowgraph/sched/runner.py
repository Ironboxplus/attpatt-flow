"""The scheduler's real path: submit, run (one round or a loop), status, retry, cancel (old design
dataflow_scheduler_20261128.md 2.7, 2.8, 2.12).

One round (run_once):
1. refresh: every submitted / running arrow whose unit is no longer active is checked: rc file (missing = the unit
   never ran to the end), then its output (a prefill is done only when flowgraph.prefill_check says match); a failure
   is recorded with the reason and the last 30 log lines, and every arrow after it becomes blocked;
2. readiness of planned arrows: arrows it comes after are done, no `waits_for` unit is active, its answers are
   finished (census written, their generation unit not active), its output directory does not exist yet (the rescore
   resumes from whatever is in its output directory, so a new prefill never writes into an existing one);
3. dispatch (only with allow_gpu): a free pool card (hosts.card_status: memory, card lock, hand chains / protected
   units naming it, box cap; plus the scheduler's own claims within the grace time and its own running arrows), at
   most max_cards flow arrows at once; the record is written first (store.mark_submitted), then params.json, then the
   unit;
4. idle: a pool card free with nothing ready for longer than idle_alarm_s gets an IDLE line in the scheduler log.
No GPU arrow is retried automatically; `retry` with a reason makes a failed / blocked arrow planned again.

Process backends: systemd (production: `sudo systemd-run --uid --gid --unit attpatt-flow-<id12> --collect`, the unit
runs flowgraph.sched.executor on the arrow directory) and local (tests: a detached process, pid file, rc file)."""
from __future__ import annotations

import contextlib
import datetime
import json
import os
import signal
import subprocess
import sys
import time
from collections import Counter

from flowgraph import attpatt, prefill_check, scan_out
from flowgraph.sched import hosts, planner, request, settings
from flowgraph.sched.store import STATES, Store

DEFAULT_PREFILL = {
    # the manual chain's command (AttPatt tmp/irl/prefix_rescore_chain.sh: one run per call, `-` = start now)
    "argv": ["bash", "tmp/irl/v100_answer_rescore.sh", "{card}", "{out_dir}", "0/1", "--actions", "own",
             "--max-answer-tokens", "{prefix_tokens}", "--prompt-stats", "--", "{model_spec}"],
    "env": {"RESCORE_ROOT": "{run_dir}", "JOBLOG": "{base_dir}/jobs.log"},
    "cwd": "{attpatt_root}",
}


class Refused(Exception):
    pass


# ---------------------------------------------------------------------------------------------------- helpers
def _s(cfg: dict) -> dict:
    return cfg["scheduler"]


def store_of(cfg: dict) -> Store:
    return Store(os.path.join(_s(cfg)["work_dir"], "sched.sqlite"))


def _log(cfg: dict, line: str, now: float) -> None:
    d = os.path.join(_s(cfg)["work_dir"], "logs")
    os.makedirs(d, exist_ok=True)
    t = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with open(os.path.join(d, "sched.log"), "a", encoding="utf-8") as f:
        f.write(f"[{t} UTC] {line}\n")


@contextlib.contextmanager
def _lock(cfg: dict):
    """one scheduler at a time on a work directory (released when the process ends, also when it is killed)"""
    import fcntl
    os.makedirs(_s(cfg)["work_dir"], exist_ok=True)
    f = open(os.path.join(_s(cfg)["work_dir"], "sched.lock"), "a")
    try:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused("another scheduler holds the work directory lock") from None
        yield
    finally:
        f.close()


def _tail(path: str, n: int = 30) -> str:
    try:
        with open(path, "rb") as f:
            return "\n".join(f.read().decode("utf-8", "replace").splitlines()[-n:])
    except OSError:
        return ""


def _active_units(host: hosts.HostView) -> set[str]:
    return {u["unit"] for u in host.units if u.get("active") in ("active", "activating", "reloading", "deactivating")}


# ---------------------------------------------------------------------------------------------------- backends
class LocalBackend:
    """a detached process per arrow (tests): pid file under <work>/units, rc file from the executor"""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.dir = os.path.join(_s(cfg)["work_dir"], "units")

    def _pid(self, unit: str) -> int | None:
        try:
            with open(os.path.join(self.dir, unit + ".pid")) as f:
                return int(f.read().strip())
        except (OSError, ValueError):
            return None

    def start(self, unit: str, arrow_dir: str) -> None:
        os.makedirs(self.dir, exist_ok=True)
        code = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env = dict(os.environ, PYTHONPATH=code, PYTHONDONTWRITEBYTECODE="1")
        p = subprocess.Popen([sys.executable, "-m", "flowgraph.sched.executor", arrow_dir], env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        with open(os.path.join(self.dir, unit + ".pid"), "w") as f:
            f.write(str(p.pid))

    def is_active(self, unit: str) -> bool:
        pid = self._pid(unit)
        if pid is None:
            return False
        try:
            with open(f"/proc/{pid}/stat") as f:
                return f.read().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            pass
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        try:                                          # our own child that ended: reap it
            return os.waitpid(pid, os.WNOHANG) == (0, 0)
        except ChildProcessError:
            return True

    def stop(self, unit: str) -> None:
        pid = self._pid(unit)
        if pid is not None:
            with contextlib.suppress(OSError):
                os.killpg(pid, signal.SIGTERM)


class SystemdBackend:
    """production: one transient unit per arrow, collected when it ends"""

    def __init__(self, cfg: dict):
        s = _s(cfg)
        self.user = s["run_as"]                        # the unit user (config; no default)
        self.python = s.get("python") or sys.executable
        self.code = s.get("code_dir") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def argv(self, unit: str, arrow_dir: str) -> list[str]:
        a = ["sudo", "systemd-run", f"--uid={self.user}", f"--gid={self.user}", f"--unit={unit}", "--collect",
             "--quiet", "-p", f"WorkingDirectory={arrow_dir}", f"--setenv=PYTHONPATH={self.code}",
             "--setenv=PYTHONDONTWRITEBYTECODE=1", f"--setenv=HOME=/home/{self.user}",
             self.python, "-m", "flowgraph.sched.executor", arrow_dir]
        bad = [x for x in a if "$" in x]
        if bad:
            raise ValueError(f"a `$` in the unit command line: {bad}")
        return a

    def start(self, unit: str, arrow_dir: str) -> None:
        r = subprocess.run(self.argv(unit, arrow_dir), capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(f"systemd-run rc {r.returncode}: {(r.stderr or r.stdout).strip()[:300]}")

    def is_active(self, unit: str) -> bool:
        r = subprocess.run(["systemctl", "is-active", unit + ".service"], capture_output=True, text=True, timeout=30)
        return r.stdout.strip() in ("active", "activating", "deactivating", "reloading")

    def stop(self, unit: str) -> None:
        subprocess.run(["sudo", "systemctl", "stop", unit + ".service"], capture_output=True, text=True, timeout=120)


def backend_of(cfg: dict):
    return SystemdBackend(cfg) if _s(cfg).get("backend", "systemd") == "systemd" else LocalBackend(cfg)


# ---------------------------------------------------------------------------------------------------- executor params
def prefill_params(cfg: dict, out_root: str, a: dict, card: int) -> dict:
    s = _s(cfg)
    t = (s.get("executors") or {}).get("prefill") or DEFAULT_PREFILL
    spec, _src = settings.model_spec(a["model"], cfg)
    out_dir = os.path.join(out_root, a["output"])
    vals = {"card": str(card), "out_dir": out_dir, "run_dir": os.path.join(out_root, a["input"]), "model": a["model"],
            "model_spec": spec, "base_dir": os.path.dirname(out_dir), "prefix_tokens": str(s.get("prefix_tokens", 128)),
            "attpatt_root": s.get("attpatt_root") or ""}
    p = {"argv": [x.format_map(vals) for x in t["argv"]],
         "env": {k: v.format_map(vals) for k, v in (t.get("env") or {}).items()},
         "cwd": (t.get("cwd") or "").format_map(vals) or None}
    if "$" in json.dumps(p):
        raise ValueError("a `$` in the executor parameters")
    return p


# ---------------------------------------------------------------------------------------------------- submit
def submit(path: str, cfg: dict, out_root: str, host: hosts.HostView, now: float | None = None,
           req_now: str | None = None) -> dict:
    now = time.time() if now is None else now
    req = request.load(path, cfg, now=req_now)
    if req.problems:
        raise Refused("request problems: " + "; ".join(req.problems))
    ad = attpatt.load(request.attpatt_root(cfg), cfg.get("test_names"))
    g = scan_out.inventory(out_root, cfg, adapter=ad, proc_cmdlines=host.procs,
                           check_prefill=planner.prefill_rels(req, cfg))
    p = planner.plan_generate(req, g, host, cfg, out_root)
    gens = [a for a in p["arrows"] if a["type"] != "prefill"]
    if gens:
        raise Refused(f"{len(gens)} generate arrows: this step runs prefill arrows only (no generate executor yet)")
    if p["summary"]["conflicts"]:
        raise Refused(f"{p['summary']['conflicts']} conflicts in the plan: decide them first")
    with _lock(cfg):
        st = store_of(cfg)
        rid = st.add_request(req, now)
        new, old = st.add_arrows(rid, p["arrows"], now)
        _log(cfg, f"submit {rid} {req.path}: {new} new arrows, {old} already in the catalog", now)
        st.close()
    return {"request": rid, "new": new, "existing": old, "plan": p}


# ---------------------------------------------------------------------------------------------------- cards
def cards(cfg: dict, host: hosts.HostView, st: Store | None, now: float) -> list[dict]:
    s = _s(cfg)
    out = hosts.card_status(host, cfg)
    if st is None:
        return out
    grace = float(s.get("claim_grace_s", 180))
    claims = st.claim_ages(now)
    running = {a["card"]: a["id"] for a in st.arrows(("submitted", "running"))}
    for c in out:
        if c["card"] in claims and claims[c["card"]][1] < grace:
            aid, age = claims[c["card"]]
            c["reasons"].append(f"own claim by {aid} ({age:.0f} s ago)")
        if c["card"] in running:
            c["reasons"].append(f"own arrow {running[c['card']]} on it")
        c["free"] = not c["reasons"]
    return out


# ---------------------------------------------------------------------------------------------------- one round
def _validate(cfg: dict, out_root: str, a: dict) -> tuple[bool, str | None, dict]:
    rcf = os.path.join(a["dir"], "rc")
    if not os.path.isfile(rcf):
        return False, "the unit never started or ended without an rc file (never started / killed)", {}
    rc = int(open(rcf).read().strip() or -1)
    if rc != 0:
        return False, f"rc {rc}", {}
    out_dir = os.path.join(out_root, a["output"])
    if a["type"] == "prefill":
        import glob
        if not glob.glob(os.path.join(out_dir, "*", "rescore_*.parquet")):
            return False, "rc 0 but no rescore rows were written", {}
        r = prefill_check.check(out_dir, os.path.join(out_root, a["input"], a["model"]))
        c = {k: r[k] for k in ("verdict", "rows", "answers", "matched", "mismatched", "extra", "missing", "examples")}
        if r["verdict"] != "match":
            return False, f"{r['verdict']}: {r['reason']}", c
        return True, None, c
    return False, f"no validator for arrow type {a['type']}", {}


def _block_dependents(st: Store, failed: str) -> list[str]:
    out, todo = [], [failed]
    while todo:
        f = todo.pop()
        for a in st.arrows(("planned",)):
            if f in (a.get("after") or []):
                st.set_state(a["id"], "blocked", f"after {f} failed")
                out.append(a["id"])
                todo.append(a["id"])
    return out


def _refresh(cfg: dict, out_root: str, st: Store, be, now: float) -> list[dict]:
    finished = []
    for a in st.arrows(("submitted", "running")):
        if be.is_active(a["unit"]):
            if a["state"] == "submitted":
                st.set_running(a["id"], now)
            continue
        ok, why, check = _validate(cfg, out_root, a)
        tail = _tail(os.path.join(a["dir"], "run.log"))
        if ok:
            st.finish(a["id"], "done", now, check=check, log_tail=tail)
            _log(cfg, f"done {a['id']} {a['type']} {a['output']} card {a['card']}: {check.get('rows')} rows match", now)
        else:
            st.finish(a["id"], "failed", now, reason=why, check=check, log_tail=tail)
            blocked = _block_dependents(st, a["id"])
            _log(cfg, f"FAILED {a['id']} {a['type']} {a['output']} card {a['card']}: {why}"
                      + (f"; blocked {', '.join(blocked)}" if blocked else ""), now)
        finished.append(st.arrow(a["id"]))
    return finished


def _not_ready(a: dict, st: Store, active: set[str], out_root: str) -> str | None:
    for b in a.get("after") or []:
        x = st.arrow(b)
        if x is None or x["state"] != "done":
            return f"after {b} ({x['state'] if x else 'not in the catalog'})"
    # per-answer readiness (coordinator 2026-11-29): the arrow's own answer is finished when its sample unit has
    # ended and its census is written; it does not wait for the rest of a generation chain (waits_for is kept for
    # the report).  The chain's card stays busy through the free-card rules (the chain names it) and the card locks.
    gen_unit = f"attpatt-sample-{a['model']}-{a['suite']}-{a['tag']}"
    if gen_unit in active:
        return f"waits for unit {gen_unit}"
    if a["type"] == "prefill":
        if not os.path.isfile(os.path.join(out_root, a["input"], a["model"], "census.parquet")):
            return "answers not finished (no census)"
    return None


def _outside(cfg: dict, out_root: str, host: hosts.HostView, st: Store, now: float, planned: list[dict]) -> dict:
    """planned prefill arrows whose output directory exists: written outside the scheduler.  While a hand chain or a
    process names it: wait (never a target).  Afterwards: adopted as done when its rows match its answers, else it
    waits for the directory to be moved aside.  {arrow id: why it waits}"""
    writers = {}
    for q in hosts.hand_queue(host, out_root, cfg)["prefill"]:
        if q.get("base"):
            writers[f"{q['base']}/{q['run'].replace('/', '__')}"] = f"hand chain unit {q['unit']}"
    waits = {}
    for a in planned:
        if a["type"] != "prefill":
            continue
        out_dir = os.path.join(out_root, a["output"])
        w = writers.get(a["output"]) or next((f"process {p[:80]}" for p in host.procs if out_dir in p), None)
        if not os.path.exists(out_dir):
            if w:
                waits[a["id"]] = f"queued outside the scheduler in {w}: never a target"
            continue
        r = prefill_check.check(out_dir, os.path.join(out_root, a["input"], a["model"]))
        if w and r["verdict"] != "match":
            waits[a["id"]] = f"being written outside the scheduler by {w}: never a target"
            continue
        if r["verdict"] == "match":
            c = {k: r[k] for k in ("verdict", "rows", "answers", "matched", "mismatched", "extra", "missing", "examples")}
            st.finish(a["id"], "done", now, reason="adopted: made outside the scheduler, rows match the answers", check=c)
            _log(cfg, f"adopted {a['id']} {a['output']}: made outside the scheduler, {r['rows']} rows match", now)
        else:
            waits[a["id"]] = (f"output directory already exists ({r['verdict']}: {r['reason'][:120]}): a prefill never "
                              "writes into an existing one (move it aside)")
    return waits


def run_once(cfg: dict, out_root: str, host: hosts.HostView, allow_gpu: bool, now: float | None = None,
             backend=None, max_dispatch: int | None = None) -> dict:
    now = time.time() if now is None else now
    s = _s(cfg)
    be = backend or backend_of(cfg)
    with _lock(cfg):
        st = store_of(cfg)
        try:
            finished = _refresh(cfg, out_root, st, be, now)
            active = _active_units(host)
            cancelled = {r for r in {a["request"] for a in st.arrows()} if (st.request(r) or {}).get("state") != "active"}
            planned = [a for a in st.arrows(("planned",)) if a["request"] not in cancelled]
            outside = _outside(cfg, out_root, host, st, now, planned)
            ready, waiting = [], {}
            for a in st.arrows(("planned",)):
                if a["request"] in cancelled:
                    continue
                why = outside.get(a["id"]) or _not_ready(a, st, active, out_root)
                if why:
                    waiting[a["id"]] = why
                else:
                    ready.append(a)
            ready.sort(key=lambda a: (-(a.get("priority") or 0), a["created_at"], a["id"]))
            dispatched, not_dispatched = [], []
            cs = cards(cfg, host, st, now)
            free = [c["card"] for c in cs if c["free"]]
            own = len(st.arrows(("submitted", "running")))
            cap = int(s.get("max_cards", 4))
            for a in ready:
                if not allow_gpu:
                    not_dispatched.append(f"{a['id']}: --allow-gpu 0")
                    continue
                if max_dispatch is not None and len(dispatched) >= max_dispatch:
                    not_dispatched.append(f"{a['id']}: --max-dispatch {max_dispatch} reached this round")
                    continue
                if own + 1 > cap:
                    not_dispatched.append(f"{a['id']}: flow cap reached ({own} of {cap} flow arrows running)")
                    continue
                if not free:
                    not_dispatched.append(f"{a['id']}: no free pool card")
                    continue
                card = free.pop(0)
                unit = s.get("unit_prefix", "attpatt-flow-") + a["id"][2:14]
                st.mark_submitted(a["id"], card, unit, now)                     # the record first
                try:
                    p = prefill_params(cfg, out_root, a, card)
                    os.makedirs(a["dir"], exist_ok=True)
                    for f in ("rc", "run.log"):
                        with contextlib.suppress(FileNotFoundError):
                            os.remove(os.path.join(a["dir"], f))
                    tmp = os.path.join(a["dir"], ".params.json.tmp")
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(p, f, indent=1, ensure_ascii=False)
                    os.replace(tmp, os.path.join(a["dir"], "params.json"))
                    be.start(unit, a["dir"])
                except Exception as e:                                          # noqa: BLE001
                    st.finish(a["id"], "failed", now, reason=f"unit did not start: {e}")
                    _log(cfg, f"FAILED {a['id']} start on card {card}: {e}", now)
                    continue
                own += 1
                dispatched.append(dict(st.arrow(a["id"])))
                _log(cfg, f"dispatch {a['id']} {a['type']} {a['output']} card {card} unit {unit}", now)
            cs = cards(cfg, host, st, now)
            idle = _idle(cfg, st, cs, bool(ready) and len(dispatched) < len(ready), waiting, now)
            return {"finished": finished, "dispatched": dispatched, "not_dispatched": not_dispatched,
                    "waiting": waiting, "cards": cs, "idle": idle}
        finally:
            st.close()


def _idle(cfg: dict, st: Store, cs: list[dict], ready_left: bool, waiting: dict, now: float) -> list[dict]:
    alarm = float(_s(cfg).get("idle_alarm_s", 600))
    known = st.idle_get()
    out = []
    for c in cs:
        card = c["card"]
        if not c["free"] or ready_left:
            if card in known:
                st.idle_clear(card)
            continue
        since = known.get(card, {}).get("since", now)
        last = known.get(card, {}).get("last_alarm")
        why = "nothing ready" + (f" ({len(waiting)} planned arrows waiting: "
                                 + "; ".join(sorted(set(waiting.values())))[:300] + ")" if waiting else
                                 " (no planned arrows)")
        if now - since > alarm and (last is None or now - last >= alarm):
            _log(cfg, f"IDLE card {card} since "
                      f"{datetime.datetime.fromtimestamp(since, datetime.timezone.utc):%Y-%m-%d %H:%M} UTC "
                      f"({(now - since) / 60:.0f} min): {why}", now)
            last = now
        st.idle_set(card, since, last)
        out.append({"card": card, "since": since, "reason": why})
    return out


def run(cfg: dict, out_root: str, host_fn, allow_gpu: bool, interval: float = 20.0, once: bool = False,
        max_dispatch: int | None = None) -> int:
    """rounds every `interval` s; a round that raises is logged (ERROR round) and the next round runs; five failed
    rounds in a row stop the loop (rc 1: the unit ends failed, visible to the watcher).  Arrows are never retried."""
    errors = 0
    while True:
        try:
            r = run_once(cfg, out_root, host_fn(), allow_gpu, max_dispatch=max_dispatch)
            errors = 0
        except Exception as e:                                          # noqa: BLE001
            errors += 1
            _log(cfg, f"ERROR round {errors} in a row: {type(e).__name__}: {str(e)[:300]}", time.time())
            if once:
                raise
            if errors >= 5:
                _log(cfg, "ERROR stopping after 5 failed rounds in a row", time.time())
                return 1
            time.sleep(interval)
            continue
        if once:
            print(json.dumps({k: r[k] for k in ("dispatched", "not_dispatched", "waiting", "idle")}, default=str,
                             ensure_ascii=False, indent=1))
            return 0
        time.sleep(interval)


# ---------------------------------------------------------------------------------------------------- status, retry, cancel
def status(cfg: dict, host: hosts.HostView | None, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    st = store_of(cfg)
    try:
        arrows = st.arrows()
        counts = Counter(a["state"] for a in arrows)
        return {"arrows": {k: counts.get(k, 0) for k in STATES},
                "list": [{k: a.get(k) for k in ("id", "type", "model", "suite", "seed", "state", "card", "unit",
                                                "attempts", "reason", "output")} for a in arrows],
                "cards": cards(cfg, host, st, now) if host is not None else [], "idle": st.idle_get()}
    finally:
        st.close()


def brief(cfg: dict) -> str:
    """one line for a watcher (no machine reads): counts per state || running arrows with their cards || the last
    IDLE line of the scheduler log || failed arrows with reasons"""
    st = store_of(cfg)
    try:
        arrows = st.arrows()
    finally:
        st.close()
    counts = Counter(a["state"] for a in arrows)
    run = [f"{a['id']} card {a['card']} {a.get('model')} {a.get('suite')} {a.get('tag')}"
           for a in arrows if a["state"] in ("submitted", "running")]
    fail = [f"{a['id']}: {(a['reason'] or '').splitlines()[0][:160] if a['reason'] else '-'}"
            for a in arrows if a["state"] in ("failed", "blocked")]
    last, err = "none", None
    try:
        with open(os.path.join(_s(cfg)["work_dir"], "logs", "sched.log"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        idle = [x.strip() for x in lines if " IDLE card " in x]
        errs = [x.strip() for x in lines if "] ERROR " in x]
        last = idle[-1] if idle else "none"
        err = errs[-1] if errs else None
    except OSError:
        pass
    return (" | ".join(f"{k} {counts.get(k, 0)}" for k in STATES)
            + " || running: " + ("; ".join(run) or "none")
            + " || last IDLE: " + last
            + " || failed: " + ("; ".join(fail) or "none")
            + (f" || last ERROR: {err}" if err else ""))


def retry(cfg: dict, aid: str, reason: str) -> None:
    if not reason.strip():
        raise Refused("retry needs a reason")
    with _lock(cfg):
        st = store_of(cfg)
        a = st.arrow(aid)
        if a is None or a["state"] not in ("failed", "blocked"):
            raise Refused(f"{aid}: only a failed or blocked arrow can be retried ({a and a['state']})")
        st.add_retry_reason(aid, reason)
        st.set_state(aid, "planned", None)
        for b in st.arrows(("blocked",)):
            if b["reason"] == f"after {aid} failed":
                st.set_state(b["id"], "planned", None)
        _log(cfg, f"retry {aid}: {reason}", time.time())
        st.close()


def cancel(cfg: dict, rid: str, stop: bool = False) -> None:
    with _lock(cfg):
        st = store_of(cfg)
        st.set_request_state(rid, "cancelled")
        be = backend_of(cfg)
        for a in st.arrows():
            if a["request"] != rid:
                continue
            if a["state"] in ("planned", "blocked"):
                st.set_state(a["id"], "cancelled", "request cancelled")
            elif stop and a["state"] in ("submitted", "running"):
                be.stop(a["unit"])
        _log(cfg, f"cancel {rid}" + (" (running units stopped)" if stop else ""), time.time())
        st.close()
