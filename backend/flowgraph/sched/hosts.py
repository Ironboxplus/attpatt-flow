"""What the machine is doing, read-only: systemd units, process command lines, card memory, card locks.

HostView.collect() reads the live machine (systemctl list-units / show, /proc/*/cmdline, nvidia-smi --query-gpu, a
non-blocking flock probe of the card locks that never creates a lock file).  Tests build a HostView from given lines:
that is the I/O boundary; everything derived from it (card status, hand-chain queue, protected units) is tested as is.

A card is busy when any of these holds (old design 2.7): memory >= free_mib, its lock is held, a hand chain or job
script names it on its command line (a chain waiting for its next job keeps its card), a protected unit names it, a
claim of the scheduler holds it, or the box-wide cap (locks/max_cards) is reached."""
from __future__ import annotations

import dataclasses
import glob
import os
import re
import shlex
import subprocess

_JOB = re.compile(r"^([a-z0-9_]+):([a-z0-9_]+):([^:\s]+):([A-Za-z0-9_\-]+):(\d+)(?::(\d*))?$")


def scripts(cfg: dict) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(chain scripts: <script> <unit / pid to wait for> <card> ..., scripts started on one card: <script> <card> ...)
    from the config, else the project's own lists (expc.machines.CHAIN_SCRIPTS / CARD_FIRST)"""
    s = cfg.get("scheduler") or {}
    if s.get("chain_scripts") is not None:
        return tuple(s["chain_scripts"]), tuple(s.get("card_first_scripts") or ())
    root = s.get("attpatt_root") or os.environ.get("ATTPATT_ROOT")
    if root and os.path.isfile(os.path.join(root, "expc", "machines.py")):
        import sys
        sys.dont_write_bytecode = True
        if root not in sys.path:
            sys.path.insert(0, root)
        from expc import machines  # type: ignore
        return tuple(machines.CHAIN_SCRIPTS), tuple(machines.CARD_FIRST)
    return (), ()


def chain_cards(cmdline: str, chain: tuple[str, ...], card_first: tuple[str, ...]) -> set[int]:
    """the cards a process holds by its command line (same rule as expc.machines.chain_cards)"""
    tok = cmdline.split()
    out: set[int] = set()
    for i, t in enumerate(tok):
        base = os.path.basename(t)
        pos = 2 if base in chain else 1 if base in card_first else 4 if base == "remote_job.sh" else None
        if pos is None or i + pos >= len(tok):
            continue
        for c in re.split(r"[,+]", tok[i + pos]):
            if c.isdigit():
                out.add(int(c))
    return out


@dataclasses.dataclass
class HostView:
    units: list[dict]                      # [{unit, active, cmd}]
    procs: list[str]                       # command lines
    gpu_mem: dict[int, float]              # card -> MiB used (missing = unknown = busy)
    locked: set[int]                       # cards whose lock is held
    claims: set[int]                       # cards claimed by the scheduler itself
    box_cap: int | None = None             # locks/max_cards
    box_held: int = 0                      # card locks held on the box (every user)
    errors: list[str] = dataclasses.field(default_factory=list)

    @classmethod
    def collect(cls, cfg: dict) -> "HostView":
        s = cfg.get("scheduler") or {}
        errors: list[str] = []
        units = []
        r = _run(["systemctl", "list-units", "--all", "--plain", "--no-legend", "--no-pager", "attpatt-*"], errors)
        for line in r.splitlines():
            p = line.split()
            if not p or not p[0].endswith(".service"):
                continue
            name = p[0][: -len(".service")]
            active = p[2] if len(p) > 2 else "?"
            cmd = _run(["systemctl", "show", "-p", "ExecStart", "--value", p[0]], errors)
            m = re.search(r"argv\[\]=(.*?) ; ignore_errors", cmd, re.S)
            since = unit_since(_run(["systemctl", "show", "-p", "ActiveEnterTimestamp", "--value", p[0]], errors))
            units.append({"unit": name, "active": active, "cmd": (m.group(1) if m else cmd).strip(), "since": since})
        procs = []
        for p in glob.glob("/proc/[0-9]*/cmdline"):
            try:
                with open(p, "rb") as f:
                    line = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
            except OSError:
                continue
            if line:
                procs.append(line)
        mem: dict[int, float] = {}
        gpu = s.get("gpu_cmd") or "nvidia-smi --query-gpu=index,memory.used --format=csv,noheader,nounits"
        for line in _run(shlex.split(gpu), errors).splitlines():
            q = [x.strip() for x in line.split(",")]
            if len(q) >= 2 and q[0].isdigit():
                try:
                    mem[int(q[0])] = float(q[1])
                except ValueError:
                    pass
        locks = s.get("locks_dir") or ""
        locked = {c for c in s.get("pool") or [] if _locked(os.path.join(locks, f"card{c}.lock"))}
        held = sum(_locked(f) for f in glob.glob(os.path.join(locks, "card[0-9]*.lock")))
        cap = None
        capf = os.path.join(locks, "max_cards")
        if os.path.isfile(capf):
            m = re.search(r"\d+", re.sub(r"#.*", "", open(capf).read()))
            cap = int(m.group()) if m else None
        return cls(units=units, procs=procs, gpu_mem=mem, locked=locked, claims=set(), box_cap=cap, box_held=held,
                   errors=errors)


def unit_since(text: str) -> float | None:
    """epoch of systemd's ActiveEnterTimestamp ('Sat 2026-11-28 21:35:52 UTC'; local time when the zone is not UTC)"""
    import calendar
    import time as _t
    p = text.split()
    if len(p) < 3:
        return None
    try:
        st = _t.strptime(f"{p[1]} {p[2]}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return float(calendar.timegm(st)) if (len(p) < 4 or p[3] == "UTC") else _t.mktime(st)


def _run(cmd: list[str], errors: list[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        errors.append(f"{cmd[0]}: {e}")
        return ""
    if r.returncode != 0 and not r.stdout:
        errors.append(f"{' '.join(cmd[:3])}: rc {r.returncode} {r.stderr.strip()[:200]}")
    return r.stdout


def _locked(path: str) -> bool:
    """a card lock held by somebody (non-blocking probe; the lock file is never created)"""
    if not os.path.exists(path):
        return False
    import fcntl  # POSIX only; the scheduler runs on the experiment machine
    with open(path) as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(f, fcntl.LOCK_UN)
    return False


def _is_active(u: dict) -> bool:
    return u.get("active") in ("active", "activating", "reloading")


def protected(host: HostView, cfg: dict) -> list[str]:
    """active units the scheduler must never stop or reuse: the configured ones and every active unit with a
    protected prefix (hand chains, sample units)"""
    s = cfg.get("scheduler") or {}
    names = set(s.get("protected_units") or [])
    pref = tuple(s.get("protected_prefixes") or ())
    return sorted(u["unit"] for u in host.units if _is_active(u) and (u["unit"] in names or u["unit"].startswith(pref)))


def card_status(host: HostView, cfg: dict) -> list[dict]:
    s = cfg.get("scheduler") or {}
    free_mib = float(s.get("free_mib", 500))
    prot = set(protected(host, cfg))
    sc = scripts(cfg)
    by_unit: dict[int, list[str]] = {}
    for u in host.units:
        if _is_active(u):
            for c in chain_cards(u["cmd"], *sc):
                by_unit.setdefault(c, []).append(u["unit"])
    by_proc: set[int] = set()
    for p in host.procs:
        by_proc |= chain_cards(p, *sc)
    cap_full = host.box_cap is not None and host.box_held + 1 > host.box_cap
    out = []
    for c in s.get("pool") or []:
        reasons = []
        mem = host.gpu_mem.get(c)
        if mem is None:
            reasons.append("memory unknown")
        elif mem >= free_mib:
            reasons.append(f"memory {mem:.0f} MiB in use")
        if c in host.locked:
            reasons.append("card lock held")
        units = by_unit.get(c, [])
        for u in units:
            reasons.append(f"named by unit {u}" + (" (protected)" if u in prot else ""))
        if c in by_proc and not units:
            reasons.append("named by a hand chain / job process")
        if c in host.claims:
            reasons.append("claimed by the scheduler")
        if cap_full:
            reasons.append(f"box cap reached ({host.box_held} of {host.box_cap} card locks held)")
        out.append({"card": c, "free": not reasons, "mem_mib": mem, "reasons": reasons})
    return out


def _segments(cmd: str) -> list[list[str]]:
    """shell-ish split of a command line into simple commands (on ; && || ( ) and newlines)"""
    text = re.sub(r"(\&\&|\|\||[;()\n])", " ; ", cmd)
    out, cur = [], []
    for t in text.split():
        if t == ";":
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def _rel_to(path: str, root: str) -> str | None:
    p = path.replace("\\", "/").rstrip("/")
    r = root.replace("\\", "/").rstrip("/")
    if p.startswith(r + "/"):
        return p[len(r) + 1:]
    return None


def hand_queue(host: HostView, out_root: str, cfg: dict) -> dict:
    """generate jobs and prefill runs named by active hand chains (config generate_chain_script, prefill_chain_script):
    {"generate": [{model, suite, arms, tag, seed, first_n, card, unit}], "prefill": [{run, card, unit, base}]}
    (a chain runs its items in order; which of them are already done is read from the outputs, not from here)"""
    s = cfg.get("scheduler") or {}
    gchain, pchain = s.get("generate_chain_script"), s.get("prefill_chain_script")
    gen, pre = [], []
    for u in host.units:
        if not _is_active(u):
            continue
        for seg in _segments(u["cmd"]):
            for i, t in enumerate(seg):
                base = os.path.basename(t)
                if gchain and base == gchain and i + 2 < len(seg):
                    card = int(seg[i + 2]) if seg[i + 2].isdigit() else None
                    for j in seg[i + 3:]:
                        m = _JOB.match(j)
                        if m:
                            gen.append({"model": m.group(1), "suite": m.group(2), "arms": m.group(3), "tag": m.group(4),
                                        "seed": int(m.group(5)), "first_n": m.group(6) or None, "card": card,
                                        "unit": u["unit"]})
                elif pchain and base == pchain and i + 4 < len(seg):
                    card = int(seg[i + 2]) if seg[i + 2].isdigit() else None
                    base = _rel_to(seg[i + 3], out_root)          # the chain's output base
                    for j in seg[i + 5:]:
                        rel = _rel_to(j, out_root)
                        if rel:
                            pre.append({"run": rel, "card": card, "unit": u["unit"], "base": base,
                                        "since": u.get("since")})
    return {"generate": gen, "prefill": pre}


def running_units(host: HostView) -> dict[str, dict]:
    return {u["unit"]: u for u in host.units if _is_active(u)}
