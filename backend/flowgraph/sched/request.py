"""Requests: a markdown file, YAML front matter (the machine-checkable spec) followed by the registration that the
project's gate wants (written time and three sections with content).  The request is the registration: its sha256 is
kept, a changed file is a new request.

Gate: the project's own expc.gate when the AttPatt checkout is importable, otherwise the same rules here (same
headings, same time pattern; tests compare both where the checkout exists)."""
from __future__ import annotations

import calendar
import dataclasses
import hashlib
import os
import re
import sys
import time
from typing import Any

KINDS = ("generate",)                      # route_test / screen_route / more_test_seeds come later (PLAN 2.6)
ITEMS = ("主判定", "样本", "预计")
_TIME = re.compile(r"写入时间\s*[：:]\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})(?::\d{2})?\s*UTC")
FORBIDDEN_CARDS = (0, 1, 3, 7)            # other users' cards on the shared box (project rule)
MAX_CARDS = 4


@dataclasses.dataclass
class Request:
    path: str
    text: str
    sha256: str
    spec: dict
    written: str | None
    problems: list[str]

    @property
    def kind(self) -> str:
        return str(self.spec.get("kind"))


def _gate(root: str | None):
    """expc.gate of the AttPatt checkout, or None"""
    if root and os.path.isfile(os.path.join(root, "expc", "gate.py")):
        sys.dont_write_bytecode = True
        if root not in sys.path:
            sys.path.insert(0, root)
        try:
            from expc import gate  # type: ignore
            return gate
        except Exception:                                   # noqa: BLE001 (falls back to the same rules)
            return None
    return None


def _sections(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    parts = re.split(r"(?m)^#{1,6}\s*(.+?)\s*$", text)
    for head, body in zip(parts[1::2], parts[2::2]):
        for it in ITEMS:
            if head.startswith(it) and it not in out:
                out[it] = body.strip()
    return out


def gate_problems(text: str, root: str | None = None) -> list[str]:
    g = _gate(root)
    if g is not None:
        return list(g.problems(text))
    sec = _sections(text)
    out = []
    for it in ITEMS:
        if it not in sec:
            out.append(f"缺 {it}")
        elif not re.sub(r"[\s（）()：:—\-_.。…]|待填|TODO", "", sec[it]):
            out.append(f"{it} 没有内容")
    if _TIME.search(text) is None:
        out.append("缺写入时间（写入时间：YYYY-MM-DD HH:MM UTC）")
    return out


def _split(text: str) -> tuple[dict, str]:
    m = re.match(r"\A---\s*\n(.*?)\n---\s*\n(.*)\Z", text, re.S)
    if not m:
        return {}, text
    import yaml  # type: ignore
    return (yaml.safe_load(m.group(1)) or {}), m.group(2)


def _epoch(s: str) -> float:
    return calendar.timegm(time.strptime(s.strip()[:16], "%Y-%m-%d %H:%M"))


def config_problems(cfg: dict) -> list[str]:
    """the scheduler section: one machine (this one), a pool without other users' cards, at most 4 cards"""
    s = cfg.get("scheduler") or {}
    out = []
    if not s:
        return ["config: no scheduler section"]
    if s.get("machine") != cfg.get("this_machine"):
        out.append(f"config: scheduler.machine {s.get('machine')!r} is not this machine {cfg.get('this_machine')!r}")
    pool = [int(c) for c in s.get("pool") or []]
    bad = sorted(set(pool) & set(FORBIDDEN_CARDS) | set(pool) & set(int(c) for c in s.get("forbidden_cards") or []))
    if bad:
        out.append(f"config: scheduler.pool holds forbidden cards {bad}")
    if not pool:
        out.append("config: scheduler.pool is empty")
    mc = int(s.get("max_cards") or 0)
    if not 1 <= mc <= min(MAX_CARDS, max(1, len(set(pool)))):
        out.append(f"config: scheduler.max_cards {mc} must lie between 1 and min(4, pool size)")
    for k in ("generate_root", "prefill_root", "dispatch_env", "model_table", "generate_launcher", "prefill_launcher"):
        if not s.get(k):
            out.append(f"config: scheduler.{k} missing")
    return out


def attpatt_root(cfg: dict) -> str | None:
    s = cfg.get("scheduler") or {}
    return s.get("attpatt_root") or os.environ.get("ATTPATT_ROOT")


def load(path: str, cfg: dict, now: str | None = None) -> Request:
    """read and check a request; `now` = 'YYYY-MM-DD HH:MM' UTC (default: the clock)"""
    data = open(path, "rb").read()
    text = data.decode("utf-8")
    spec, body = _split(text)
    root = attpatt_root(cfg)
    probs = list(config_problems(cfg))
    probs += gate_problems(body, root)
    m = _TIME.search(body)
    written = m.group(1) + " UTC" if m else None
    now_s = now or time.strftime("%Y-%m-%d %H:%M", time.gmtime())
    if written and _epoch(written) > _epoch(now_s):
        probs.append(f"写入时间 {written} is later than now ({now_s} UTC)")
    kind = spec.get("kind")
    if kind not in KINDS:
        probs.append(f"kind {kind!r} not in {list(KINDS)}")
    else:
        probs += _check_generate(spec, cfg, root)
    return Request(path=os.path.abspath(path), text=text, sha256=hashlib.sha256(data).hexdigest(), spec=spec,
                   written=written, problems=probs)


def _check_generate(spec: dict, cfg: dict, root: str | None) -> list[str]:
    out = []
    s = cfg.get("scheduler") or {}
    models = spec.get("models") or []
    suites = spec.get("suites") or []
    seeds = spec.get("seeds") or []
    if not models:
        out.append("models: empty")
    for mo in models:
        if mo not in (cfg.get("models") or {}):
            out.append(f"model {mo!r} not in the configured models")
    if not suites:
        out.append("suites: empty")
    for su in suites:
        if su not in (cfg.get("suites") or {}):
            out.append(f"suite {su!r} not in the configured suites")
    if not seeds or not all(isinstance(k, int) for k in seeds) or len(set(seeds)) != len(seeds):
        out.append("seeds: a list of distinct integers is needed")
    arms = spec.get("arms_file")
    if not arms:
        out.append("arms_file: missing")
    elif root and not os.path.isfile(os.path.join(root, arms)):
        out.append(f"arms_file {arms} not found in the AttPatt checkout")
    tag = str(spec.get("tag") or "")
    if "{seed}" not in tag:
        out.append("tag: must contain {seed} (one output directory per seed)")
    if spec.get("questions", "all") != "all":
        out.append("questions: only 'all' (first N needs its own rules, not in this step)")
    eng = spec.get("engines") or []
    if eng != [s.get("machine")]:
        out.append(f"engines: only [{s.get('machine')}] (this machine); got {eng}")
    if not isinstance(spec.get("prefill", False), bool):
        out.append("prefill: true or false")
    return out


def tag_of(spec: dict, seed: int) -> str:
    return str(spec["tag"]).format(seed=seed)


def as_dict(r: Request) -> dict[str, Any]:
    return {"path": r.path, "sha256": r.sha256, "kind": r.kind, "written": r.written, "problems": r.problems,
            "spec": r.spec}
