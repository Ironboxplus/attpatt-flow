"""Thin adapter over the AttPatt checkout (ATTPATT_ROOT): the functions the scanners use, imported from expc.

  is_test_name   expc.combos.is_test_name (test-side suite / task / directory names)
  test_names     expc.combos.test_names (tmp/irl/arms_census.TEST, read without importing it)
  parse_arms     expc.fingerprint.parse_arms (arms.txt -> {arm without the recipe copy suffix: spec})
  prefill_tag    expc.inventory.prefill_tag (prefill directory name of a run's suite directory)
  settings       expc.fingerprint.of_run (settings fingerprint read back from the run's own files)
  timing         expc.adapters.timing (queue start / done of a run's pilot.log)
  launch_first_n expc.adapters.launch_first_n ("first N per task" of the last queue start)

Without AttPatt (CI, the synthetic fixtures) a minimal fallback with the same contract is used and every result is
marked source = "fallback"; on a machine with AttPatt, tests/test_catalog_adapter.py checks that both agree.  Nothing
here writes into the checkout: bytecode writing is switched off before the import."""
from __future__ import annotations

import hashlib
import os
import re
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable

_COPY = re.compile(r"^(r[0-9]+)s[0-9]+$")
_FIRST = re.compile(r"\(first (\d+) per task\)")
_QUEUE = re.compile(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] queue (start|done)")


@dataclass
class Adapter:
    source: str
    is_test_name: Callable[[str], bool]
    test_names: Callable[[], tuple]
    parse_arms: Callable[[str], dict]
    prefill_tag: Callable[[str, str], str]
    settings: Callable[[str], dict]
    timing: Callable[[str], dict | None]
    launch_first_n: Callable[[str], int | None]


def _fb_parse_arms(text: str) -> dict:
    out = {}
    for item in text.strip().split(";"):
        if "=" in item:
            a, spec = item.split("=", 1)
            a = a.strip()
            out[_COPY.sub(lambda m: m.group(1), a)] = spec.strip()
    return out


def _fb_prefill_tag(suite_dir: str, out_root: str) -> str:
    return os.path.relpath(suite_dir, out_root).replace(os.sep, "/").replace("/", "__")


def _fb_timing(model_dir: str) -> dict | None:
    p = os.path.join(os.path.dirname(os.path.abspath(model_dir)), "pilot.log")
    if not os.path.isfile(p):
        return None
    start = end = None
    with open(p, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = _QUEUE.match(line)
            if m and m.group(2) == "start" and start is None:
                start = m.group(1)
            elif m and m.group(2) == "done":
                end = m.group(1)
    if not start or not end:
        return {"start": start, "end": end, "source": p} if start else None
    sec = time.mktime(time.strptime(end, "%Y-%m-%d %H:%M:%S")) - time.mktime(time.strptime(start, "%Y-%m-%d %H:%M:%S"))
    return {"start": start, "end": end, "seconds": int(sec), "source": p}


def _fb_launch_first_n(pilot_log: str) -> int | None:
    if not os.path.isfile(pilot_log):
        return None
    first = None
    with open(pilot_log, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "queue start" in line:
                m = _FIRST.search(line)
                first = int(m.group(1)) if m else None
    return first


def _fb_settings(model_dir: str) -> dict:
    """what can be read without AttPatt: the dispatch file's KEY=VALUE pairs (comments do not count) and whether any
    LightEval results json exists (legacy = none)"""
    suite_dir = os.path.dirname(os.path.abspath(model_dir))
    disp = os.path.join(suite_dir, "dispatch_env.txt")
    pairs = {}
    if os.path.isfile(disp):
        with open(disp, "rb") as f:
            for line in f.read().decode("utf-8", "replace").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    pairs[k.strip()] = v.strip()
    gen = os.path.join(model_dir, "gen")
    has_results = False
    if os.path.isdir(gen):
        for shard in sorted(os.listdir(gen)):
            for dp, _dn, fn in os.walk(os.path.join(gen, shard, "results")):
                if any(n.startswith("results_") and n.endswith(".json") for n in fn):
                    has_results = True
                    break
            if has_results:
                break
    venv = pairs.get("VENV")
    key = {k: v for k, v in pairs.items() if k != "VENV"}
    return {"source": "fallback", "legacy": not has_results, "venv": venv,
            "key": hashlib.sha256(repr(sorted(key.items())).encode()).hexdigest()[:12] if pairs else None,
            "max_new_tokens": None, "decode": None}


def _fallback(test_names: list[str] | None) -> Adapter:
    names = tuple(test_names or ())

    def is_test(name: str) -> bool:
        n = str(name).lower()
        return any(t in n for t in names) or n.endswith("_test") or "_test_" in n

    return Adapter("fallback", is_test, lambda: names, _fb_parse_arms, _fb_prefill_tag, _fb_settings, _fb_timing,
                   _fb_launch_first_n)


def load(root: str | None, test_names: list[str] | None = None) -> Adapter:
    """root = the AttPatt checkout (None or missing -> fallback; the CLI passes ATTPATT_ROOT)"""
    if not root or not os.path.isfile(os.path.join(root, "expc", "fingerprint.py")):
        return _fallback(test_names)
    sys.dont_write_bytecode = True                 # never write __pycache__ into the checkout
    if root not in sys.path:
        sys.path.insert(0, root)
    from expc import adapters, combos, fingerprint, inventory  # type: ignore  # noqa: E402

    def settings(model_dir: str) -> dict:
        try:
            fp: dict[str, Any] = fingerprint.of_run(model_dir)
        except Exception as e:                       # noqa: BLE001 (reported on the node, not hidden)
            return {"source": "attpatt", "legacy": True, "venv": None, "key": None, "error": f"{type(e).__name__}: {e}"[:200]}
        return {"source": "attpatt", "legacy": bool(fp.get("legacy")), "venv": fp.get("venv"),
                "key": fp.get("settings_hash"), "hash": fp.get("hash"), "max_new_tokens": fp.get("max_new_tokens"),
                "decode": fp.get("decode"), "dispatch_sha": fp.get("dispatch_sha"),
                "engine_seeds": fp.get("engine_seeds")}

    return Adapter("attpatt", combos.is_test_name, combos.test_names, fingerprint.parse_arms, inventory.prefill_tag,
                   settings, adapters.timing, adapters.launch_first_n)
