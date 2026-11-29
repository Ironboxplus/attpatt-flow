"""Experiment settings read from a node's own files (read only), for the experiment signature (experiments.py).

Every field is {"value": v, "from": <path relative to the output tree, or a file name>}; value None = not read.
Not settings: model, dataset, seeds, directory names, machine, venv, times -- those differ between the members of
one experiment.

  answers   arms        arms.txt: the strategies by content, copies counted ("BaselineStrategy:EOS ×2"); not the
                        arm names (b0 / b1 are two copies of one strategy)
            decode      LightEval results json, config_general.model_config.generation_parameters: greedy when the
                        temperature is 0, else sample
            sampling    "model" when the sampling parameters equal the model's own generation_config.json (the
                        numbers then differ between models and are not part of the setting), else the explicit values
            max_new_tokens, template (system prompt, chat-template override, special tokens): the same results json
  prefill   actions     rescore parquet, column action: "own" (each answer under its own strategy) or the action kinds
            answer_tokens   the largest n_out of the rescore rows (the first N answer tokens)
            prompt_stats    whether the prompt-token columns (p_lp ...) are there
            probe       the probe line of the log ("boundary probe", ...), for prompt-feature runs
  router / routing   method (the file's "method", else the file-name prefix before the model name), feature_set,
                     learner, rule (route.json); per cell results (candidates picked by a screen, tau, fixed arm,
                     train means) are not settings
  read      read_rule   the file-name prefix before the model name (the read script's variant)
  probe / screen   name (file name without model / dataset / date) and the JSON's parameter fields"""
from __future__ import annotations

import collections
import glob
import json
import os
import re

SAMPLING_KEYS = ("temperature", "top_k", "top_p", "min_p", "repetition_penalty", "presence_penalty",
                 "frequency_penalty")
NEUTRAL = {"min_p": 0, "repetition_penalty": 1.0, "presence_penalty": 0, "frequency_penalty": 0}   # = off
_DATE = re.compile(r"(?<!\d)20\d{6}(?!\d)")
_PROBE_LINE = re.compile(r"^([a-z][a-z _-]{2,40} probe):", re.M)


def field(value, src) -> dict:
    return {"value": value, "from": src}


def _rel(path: str, root: str) -> str:
    try:
        return os.path.relpath(path, root).replace(os.sep, "/")
    except ValueError:
        return path


def arms_value(arm_specs: dict) -> list[str] | None:
    """strategies by content with copies counted: ["BaselineStrategy:EOS ×2", "recipe:pad_every4 ×1"]"""
    if not arm_specs:
        return None
    c = collections.Counter(str(v).strip() for v in arm_specs.values())
    return [f"{k} ×{n}" for k, n in sorted(c.items())]


def find_results(abs_dir: str, limit: int = 400) -> str | None:
    """the first LightEval results_*.json below a run directory (gen/<shard>/results/... or <shard>/results/...)"""
    for pat in ("gen/*/results/**/results_*.json", "*/results/**/results_*.json", "results/**/results_*.json"):
        hits = sorted(glob.glob(os.path.join(abs_dir, pat), recursive=True))[:limit]
        if hits:
            return hits[0]
    return None


def _model_generation_config(model_path: str | None) -> dict | None:
    if not model_path:
        return None
    p = os.path.join(model_path, "generation_config.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


_FLAG = {"--temperature": "temperature", "--top-p": "top_p", "--top-k": "top_k", "--min-p": "min_p",
         "--presence-penalty": "presence_penalty", "--repetition-penalty": "repetition_penalty",
         "--frequency-penalty": "frequency_penalty"}


def launcher_sampling(path: str | None, label: str | None = None) -> dict:
    """the launcher's per-model table: {model path: {"sampling": params, "src": "launcher:line (model table)",
    "max_new": n, "max_src": "launcher:line (model table)"}}.

    For models whose directory has no generation_config.json the table's sampling (model card values) is the model's
    recommendation; its MAXNEW is the project's length rule (one default, lower for a model with a shorter context).
    Reads "MAXNEW=<n>" before the model branches (the default), then per branch "MPATH=<dir>",
    "SAMPLING=(--temperature 1.0 --top-p 0.95 ...)" and an own "MAXNEW=<n>"."""
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return {}
    name = label or os.path.basename(path)
    out: dict = {}
    mpath, default = None, (None, None)
    for i, line in enumerate(lines, 1):
        if line.lstrip().startswith("#"):
            continue
        where = f"{name}:{i} (model table)"
        m = re.search(r"\bMPATH=(\S+)", line)
        if m:
            mpath = m.group(1).rstrip(";").rstrip("/")
            out.setdefault(mpath, {"sampling": {}, "src": None, "max_new": default[0], "max_src": default[1]})
        x = re.search(r"\bMAXNEW=(\d+)", line)
        if x:
            if mpath is None:
                default = (int(x.group(1)), where)
            else:
                out[mpath].update(max_new=int(x.group(1)), max_src=where)
        s_ = re.search(r"\bSAMPLING=\(([^)]*)\)", line)
        if s_ and mpath:
            toks = s_.group(1).split()
            params = {}
            for a_, b_ in zip(toks, toks[1:]):
                if a_ in _FLAG:
                    try:
                        params[_FLAG[a_]] = float(b_) if "." in b_ else int(b_)
                    except ValueError:
                        pass
            out[mpath].update(sampling=params, src=where)
    return out


def _same(a: dict, b: dict) -> bool:
    return all(b.get(k) is not None and float(a[k]) == float(b[k]) for k in a)


def answers_fields(abs_dir: str, root: str, arm_specs: dict | None, arms_src: str | None,
                   model_table: dict | None = None, also: tuple[str, ...] = ()) -> dict:
    """also = other directories to look for the results json in (the run directory of a table under it)"""
    out = {"arms": field(arms_value(arm_specs or {}), arms_src if arm_specs else None)}
    res = find_results(abs_dir)
    for d in also:
        res = res or find_results(d)
    if res is None:
        for k in ("decode", "sampling", "max_new_tokens", "template"):
            out[k] = field(None, None)
        return out
    src = _rel(res, root)
    try:
        with open(res, encoding="utf-8") as f:
            cg = json.load(f)["config_general"]
        mc = cg.get("model_config") or {}
    except (OSError, ValueError, KeyError):
        for k in ("decode", "sampling", "max_new_tokens", "template"):
            out[k] = field(None, src)
        return out
    gp = mc.get("generation_parameters") or {}
    samp = {k: gp.get(k) for k in SAMPLING_KEYS if gp.get(k) is not None}
    temp = gp.get("temperature")
    out["decode"] = field("greedy" if temp in (0, 0.0) else "sample", src)
    mname = cg.get("model_name") or mc.get("model_name")
    gc = _model_generation_config(mname)
    table = (model_table or {}).get(str(mname or "").rstrip("/"))
    if table and not table.get("src"):
        table = dict(table, src=None) if table.get("max_new") else None
    has_table_sampling = bool(table and table.get("src"))
    if temp in (0, 0.0):
        out["sampling"] = field("greedy", src)
    elif gc is None and not has_table_sampling:
        out["sampling"] = field(None, src)                # the model's own config is not on this machine
    else:
        # the model's recommendation: its generation_config.json (a key it leaves out = the neutral value, e.g.
        # min_p 0), or the launcher's model table (model card values; the only source when the model directory
        # has no generation_config.json)
        hits = []
        if gc is not None:
            own = {k: gc.get(k, NEUTRAL.get(k)) for k in samp}
            if all(own[k] is not None and float(own[k]) == float(samp[k]) for k in samp):
                hits.append("generation_config.json")
        if has_table_sampling and _same(samp, table["sampling"]) and _same(table["sampling"], samp):
            hits.append(table["src"])
        srcs = hits or (["generation_config.json"] if gc is not None else []) + ([table["src"]] if has_table_sampling else [])
        out["sampling"] = field("model" if hits else {"explicit": samp}, src + " + " + " / ".join(srcs))
    mnt = gp.get("max_new_tokens")
    if table and table.get("max_new") is not None and mnt == table["max_new"]:
        # the project's length rule for this model (32768, lower where the context is shorter): not a setting
        # that differs between experiments, like the model-recommended sampling numbers
        out["max_new_tokens"] = field("model", f"{src} + {table['max_src']}")
    else:
        out["max_new_tokens"] = field(mnt, src)
    out["template"] = field({"system_prompt": mc.get("system_prompt"),
                             "chat_template": "override" if mc.get("override_chat_template") else "model",
                             "add_special_tokens": mc.get("add_special_tokens")}, src)
    return out


def prefill_fields(abs_dir: str, root: str, logs: list[str]) -> dict:
    files = sorted(glob.glob(os.path.join(abs_dir, "*", "rescore_*.parquet")))
    out = {"actions": field(None, None), "answer_tokens": field(None, None), "prompt_stats": field(None, None)}
    probe = None
    for lg in logs:
        try:
            with open(os.path.join(abs_dir, lg), "rb") as f:
                text = f.read(1 << 16).decode("utf-8", "replace")
        except OSError:
            continue
        m = _PROBE_LINE.search(text)
        if m:
            probe = field(m.group(1), _rel(os.path.join(abs_dir, lg), root))
            break
    if probe:
        out["probe"] = probe
    if not files:
        return out
    try:
        import pyarrow.parquet as pq  # type: ignore
        pf = pq.ParquetFile(files[0])
        cols = pf.schema_arrow.names
        t = pf.read(columns=[c for c in ("action", "src", "arm", "n_out") if c in cols])
    except Exception:                                      # noqa: BLE001 (no pyarrow / unreadable: not read)
        return out
    src = _rel(files[0], root)
    acts = set(t.column("action").to_pylist()) if "action" in t.column_names else set()
    own_names = set()
    for c in ("src", "arm"):
        if c in t.column_names:
            own_names |= {re.sub(r"^(r[0-9]+)s[0-9]+$", r"\1", str(x)) for x in t.column(c).to_pylist()}
    if acts and acts <= own_names | {"b0"}:
        out["actions"] = field("own", src)
    elif acts:
        out["actions"] = field(sorted({str(a).split("@")[0] for a in acts}), src)
    if "n_out" in t.column_names:
        vals = [v for v in t.column("n_out").to_pylist() if isinstance(v, int)]
        cps = sorted({int(str(a).split("@")[1]) for a in acts if "@" in str(a) and str(a).split("@")[1].isdigit()})
        out["answer_tokens"] = field({"checkpoints": cps} if cps else (max(vals) if vals else None), src)
    out["prompt_stats"] = field("p_lp" in cols, src)
    return out


def route_fields(d: dict, prefix: str, rel: str) -> dict:
    """a file name without a variant prefix is the script's default variant; a router file with feature_set and
    learner but no rule field was written before rules existed (one fixed rule): rule "none" """
    if d.get("method"):
        out = {"method": field(d["method"], rel)}
    elif prefix:
        out = {"method": field(prefix, rel + " (file name)")}
    else:
        out = {"method": field("default", rel + " (file name has no variant prefix)")}
    for k in ("feature_set", "learner", "rule"):
        out[k] = field(d.get(k), rel if d.get(k) is not None else None)
    if d.get("rule") is None and d.get("feature_set") is not None and d.get("learner") is not None and "rule" not in d:
        out["rule"] = field("none", rel + " (no rule field)")
    grid = d.get("tau_grid")
    if isinstance(grid, list):
        out["tau_grid"] = field(f"{len(grid)} values" + (" + never" if "never" in grid else ""), rel)
    return out


def read_fields(d, prefix: str, rel: str) -> dict:
    """the read rule: the file's "method" (reads named by a method), else the file-name prefix, else the default variant"""
    if isinstance(d, dict) and isinstance(d.get("method"), str) and d["method"]:
        return {"read_rule": field(d["method"], rel)}
    if prefix:
        return {"read_rule": field(prefix, rel + " (file name)")}
    return {"read_rule": field("default", rel + " (file name has no variant prefix)")}


def route_required(fields: dict) -> list[str]:
    """Files named by a method (a "method" field with parameters in brackets) and carry no feature_set / learner / rule"""
    if fields.get("method", {}).get("value") and "(" in str(fields["method"]["value"]):
        return ["method"]
    return ["method", "feature_set", "learner", "rule"]


def name_without_cell(stem: str, names: list[str], fallback: str | None = None) -> str:
    """a file stem without model / dataset names (whole names) and dates: "ma_dsa_p2_holdout_read" ->
    "p2_holdout_read"; a stem that is only a model name takes the directory name (fallback) instead:
    timing_20260101/modela_1b.json -> "timing" """
    def strip(t: str) -> str:
        for n in sorted(set(names), key=lambda x: (-len(x), x)):
            if n:
                t = re.sub(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", "", t)
        t = _DATE.sub("", t)
        return re.sub(r"[_.-]{2,}", "_", t).strip("_.-")
    return strip(stem) or (strip(fallback) if fallback else "") or stem


PARAM_KEYS = ("rule", "dec", "n", "method", "feature_set", "learner", "threshold", "candidates_rule")


def json_fields(d, name: str, rel: str) -> dict:
    out = {"name": field(name, rel + " (file name)")}
    if isinstance(d, dict):
        params = {k: d[k] for k in PARAM_KEYS if k in d and isinstance(d[k], (str, int, float, bool))}
        if isinstance(d.get("variants"), dict):
            params["variants"] = sorted(d["variants"])[:20]
        if params:
            out["params"] = field(params, rel)
    return out
