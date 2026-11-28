"""Settings card of a (model, suite): every item with the file:line it comes from, read from the AttPatt checkout
(model table of the screening script, dispatch file, launcher).  Nothing is copied into this repository; a missing
source is printed as missing, never filled in."""
from __future__ import annotations

import hashlib
import json
import os
import re

DEFAULT_MAXLEN = 40960
DEFAULT_MAXNEW = 32768


def _lines(path: str) -> list[str]:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read().splitlines()


def _rel(cfg: dict, key: str) -> tuple[str, str]:
    s = cfg.get("scheduler") or {}
    rel = s.get(key) or ""
    root = s.get("attpatt_root") or os.environ.get("ATTPATT_ROOT") or ""
    return rel, os.path.join(root, rel)


def env_pairs(path: str) -> dict[str, str]:
    """KEY=VALUE pairs of a dispatch file (comment and blank lines are not settings), as expc.combos.env_pairs"""
    out = {}
    with open(path, "rb") as f:
        for line in f.read().decode("utf-8", "replace").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def env_sha(path: str) -> str:
    """sha256 of the sorted KEY=VALUE pairs, as expc.combos.env_sha"""
    return hashlib.sha256(json.dumps(env_pairs(path), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def model_block(path: str, model: str) -> dict:
    """the model's case block of the model table: {line: text} plus the default line (MAXLEN=...; MAXNEW=... before
    the case statement)"""
    lines = _lines(path)
    default = next((i + 1 for i, l in enumerate(lines) if re.search(r"^\s*MAXLEN=\d+;\s*MAXNEW=\d+", l)), None)
    block: dict[int, str] = {}
    cur = False
    for i, l in enumerate(lines):
        if re.match(rf"\s*{re.escape(model)}\)\s*MPATH=", l):
            cur = True
        if cur:
            block[i + 1] = l
            if ";;" in l:
                break
    return {"default_line": default, "default": lines[default - 1] if default else None, "block": block}


def model_spec(model: str, cfg: dict) -> tuple[str, str]:
    """('name=path@maxlen', source) for the prefill executor, read from the model table like expc.machines.model_table
    (MPATH on the model's case line, MAXLEN in its block, else the table's default)"""
    mt_rel, mt = _rel(cfg, "model_table")
    mb = model_block(mt, model)
    if not mb["block"]:
        raise ValueError(f"{model} is not in the model table {mt_rel}")
    first = min(mb["block"])
    path = re.search(r"MPATH=(\S+)", mb["block"][first]).group(1)
    n, m = _find(mb["block"], r"\bMAXLEN=(\d+)")
    src = f"{mt_rel}:{first}"
    if m:
        maxlen = int(m.group(1))
        src += f",{n}"
    else:
        dm = re.search(r"MAXLEN=(\d+)", mb["default"] or "")
        maxlen = int(dm.group(1)) if dm else DEFAULT_MAXLEN
        src += f",{mb['default_line']}"
    return f"{model}={path}@{maxlen}", src


def _find(block: dict[int, str], pattern: str) -> tuple[int | None, re.Match | None]:
    for n, l in block.items():
        m = re.search(pattern, l)
        if m:
            return n, m
    return None, None


def card(model: str, suite: str, cfg: dict) -> list[dict]:
    """[{item, value, source}] for one (model, suite)"""
    out: list[dict] = []
    mt_rel, mt = _rel(cfg, "model_table")
    dp_rel, dp = _rel(cfg, "dispatch_env")
    gl_rel, gl = _rel(cfg, "generate_launcher")

    def add(item: str, value: str, source: str) -> None:
        out.append({"item": item, "value": value, "source": source})

    if os.path.isfile(mt):
        mb = model_block(mt, model)
        blk = mb["block"]
        if not blk:
            add("model", "missing", f"{mt_rel}: no block for {model}")
        else:
            n, m = _find(blk, r"MPATH=(\S+)")
            add("model_path", m.group(1) if m else "missing", f"{mt_rel}:{n}")
            for item, key, dflt in (("max_new_tokens", "MAXNEW", DEFAULT_MAXNEW), ("max_model_len", "MAXLEN", DEFAULT_MAXLEN)):
                n, m = _find(blk, rf"\b{key}=(\d+)")
                if m:
                    add(item, m.group(1), f"{mt_rel}:{n}")
                else:
                    dm = re.search(rf"\b{key}=(\d+)", mb["default"] or "")
                    add(item, dm.group(1) if dm else str(dflt), f"{mt_rel}:{mb['default_line']}")
            n, m = _find(blk, r"SAMPLING=\((.*?)\)")
            add("sampling", m.group(1) if m else "missing", f"{mt_rel}:{n}" if n else f"{mt_rel}: no SAMPLING for {model}")
            n, m = _find(blk, r"ATTPATT_ENABLE_THINKING=(\w+)")
            if m and m.group(1).lower() == "true":
                add("thinking", "on (template thinking, answer scored after the end-of-thinking tag)", f"{mt_rel}:{n}")
            else:
                first = min(blk)
                add("thinking", "off (no ATTPATT_ENABLE_THINKING in the model block)", f"{mt_rel}:{first}-{max(blk)}")
    else:
        add("model_table", "missing", mt_rel)
    if os.path.isfile(gl):
        n = next((i + 1 for i, l in enumerate(_lines(gl)) if re.search(r"MODE:-greedy\}\"?\s*=\s*sample", l)), None)
        add("decode", "sample (MODE=sample)", f"{gl_rel}:{n}" if n else f"{gl_rel}: MODE=sample branch not found")
    else:
        add("decode", "missing", gl_rel)
    if os.path.isfile(mt):
        lines = _lines(mt)
        n = next((i + 1 for i, l in enumerate(lines) if "lighteval" in l.lower()), None)
        add("scoring", "LightEval (the launcher's census of LightEval details)", f"{mt_rel}:{n}" if n else mt_rel)
    suites = cfg.get("suites") or {}
    sp = (suites.get(suite) or {}).get("split")
    add("split", sp or "unknown", "config suites")
    if os.path.isfile(dp):
        lines = _lines(dp)
        pairs = env_pairs(dp)
        n = next((i + 1 for i, l in enumerate(lines) if l.startswith("VENV=")), None)
        add("dispatch", f"{dp_rel} (VENV={pairs.get('VENV')}, settings sha {env_sha(dp)[:12]})", f"{dp_rel}:{n}")
        n = next((i + 1 for i, l in enumerate(lines) if re.match(r"\w*(REQUEST_SEED|SEED_RULE)\w*=", l)), None)
        if n:
            add("request_seed", lines[n - 1].strip(), f"{dp_rel}:{n}")
        else:
            add("request_seed", "missing", dp_rel)
    else:
        add("dispatch", "missing", dp_rel)
        add("request_seed", "missing", dp_rel)
    return out


def intended(model: str, cfg: dict) -> dict:
    """what a new run of this model must record: dispatch settings sha and the model's max_new_tokens"""
    _, dp = _rel(cfg, "dispatch_env")
    _, mt = _rel(cfg, "model_table")
    maxnew = None
    if os.path.isfile(mt):
        for c in card(model, "", cfg):
            if c["item"] == "max_new_tokens":
                maxnew = int(c["value"]) if c["value"].isdigit() else None
    return {"dispatch_sha": env_sha(dp) if os.path.isfile(dp) else None, "max_new_tokens": maxnew, "decode": "sample"}
