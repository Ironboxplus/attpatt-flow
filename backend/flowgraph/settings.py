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
                        (max_new_tokens unset there = the tasks' generation_size, as LightEval generates)
            old layouts (shard_fields): arms from arms_shard<k>.txt / arms.txt up the tree to the run root, kept to
                        the arms the shard ran (its log's COMMAND line, else results / details task names); the other
                        fields from the COMMAND line when the shard has no results json; unread fields carry "why"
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


GEN_FIELDS = ("decode", "sampling", "max_new_tokens", "template")
# LightEval model-argument defaults (ModelConfig.system_prompt, VLLMModelConfig.add_special_tokens /
# override_chat_template): what a launch command that leaves them out ran with
LE_DEFAULTS = {"system_prompt": None, "override_chat_template": None, "add_special_tokens": True}
SHARD_NAME = re.compile(r"^(.+?)__(.+?)__shard(\d+)of(\d+)__s(\d+)$")      # a LightEval shard (directory / log)
_TASK = re.compile(r"[\w.-]+__([\w.-]+)\|\d+")                               # <suite>__<arm>|<fewshot>
_DETAILS_TASK = re.compile(r"^details_([\w.-]+__[\w.-]+\|\d+)_")
_GEN_PARAMS = re.compile(r"generation_parameters=\{([^}]*)\}")
_MODEL_ARG = re.compile(r"(?:^|[\s,])(model_name|system_prompt|override_chat_template|add_special_tokens)=([^,\s]+)")
_SKIP_DIRS = {"cache", "details", "results", "prefill", "parts", "logs"}


def _gen_fields(mname: str | None, gp: dict, mc: dict, src: str, model_table: dict | None,
                tpl_src: str | None = None) -> dict:
    """decode / sampling / max_new_tokens / template from LightEval's generation parameters and model config"""
    out = {}
    samp = {k: gp.get(k) for k in SAMPLING_KEYS if gp.get(k) is not None}
    temp = gp.get("temperature")
    out["decode"] = field("greedy" if temp in (0, 0.0) else "sample", src)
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
                             "add_special_tokens": mc.get("add_special_tokens")}, tpl_src or src)
    return out


def _task_generation_size(d: dict) -> int | None:
    """the tasks' generation_size when they all agree: LightEval generates max_new_tokens or, when that is unset,
    the task's generation_size (vllm_model greedy_until)"""
    sizes = {t.get("generation_size") for t in (d.get("config_tasks") or {}).values() if isinstance(t, dict)}
    return sizes.pop() if len(sizes) == 1 and None not in sizes else None


def results_gen_fields(res: str, root: str, model_table: dict | None = None) -> dict:
    src = _rel(res, root)
    try:
        with open(res, encoding="utf-8") as f:
            d = json.load(f)
        cg = d["config_general"]
        mc = cg.get("model_config") or {}
    except (OSError, ValueError, KeyError, TypeError):
        return {k: field(None, src) for k in GEN_FIELDS}
    gp = dict(mc.get("generation_parameters") or {})
    by_task = gp.get("max_new_tokens") is None and _task_generation_size(d) is not None
    if by_task:
        gp["max_new_tokens"] = _task_generation_size(d)
    out = _gen_fields(cg.get("model_name") or mc.get("model_name"), gp, mc, src, model_table)
    if by_task:
        out["max_new_tokens"]["from"] += " (max_new_tokens unset: the tasks' generation_size)"
    return out


def _ls(d: str) -> list[str]:
    try:
        return sorted(os.listdir(d))
    except OSError:
        return []


def _upward(start: str, stop: str):
    """start, then each parent up to and including stop (the run root); only start when it is not under stop"""
    d, stop = os.path.abspath(start), os.path.abspath(stop)
    while True:
        yield d
        if d == stop or not d.startswith(stop + os.sep):
            return
        d = os.path.dirname(d)


def shards_of(dirs, depth: int = 3) -> dict:
    """the LightEval shards of a run: {shard name: {"dir": shard dir or None, "log": shard log or None}}, from shard
    directories at or below each directory and shard-named logs in the logs/ directories met on the way (a shard
    whose directory is gone keeps its launch log)"""
    found: dict = {}

    def walk(d: str, k: int) -> None:
        b = os.path.basename(d.rstrip(os.sep))
        if SHARD_NAME.match(b):
            found.setdefault(b, {"dir": None, "log": None})["dir"] = d
            return
        if k < 0:
            return
        for n in _ls(d):
            p = os.path.join(d, n)
            if n == "logs":
                for f in _ls(p):
                    if f.endswith(".log") and SHARD_NAME.match(f[:-4]):
                        found.setdefault(f[:-4], {"dir": None, "log": None})["log"] = os.path.join(p, f)
            elif n not in _SKIP_DIRS and os.path.isdir(p):
                walk(p, k - 1)

    for d in dirs:
        walk(os.path.abspath(d), depth)
    return found


def launch_line(log: str | None, limit: int = 400) -> tuple[int, str] | None:
    """(line number, text) of the launcher's "COMMAND:" line in a shard log"""
    if not log:
        return None
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, 1):
                if line.startswith("COMMAND:"):
                    return i, line.strip()
                if i >= limit:
                    break
    except OSError:
        pass
    return None


def _scalar(v: str):
    v = v.strip().strip("'\"")
    low = v.lower()
    if low in ("null", "none", ""):
        return None
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return v


def parse_command(text: str) -> dict:
    """a LightEval launch command: model arguments, generation parameters and the tasks (arm names) it ran"""
    args = {}
    for m in _MODEL_ARG.finditer(_GEN_PARAMS.sub("", text)):
        args.setdefault(m.group(1), _scalar(m.group(2)))
    gp = {}
    g = _GEN_PARAMS.search(text)
    if g:
        for item in g.group(1).split(","):
            kv = re.split(r"[:=]", item, maxsplit=1)
            if len(kv) == 2 and kv[0].strip():
                gp[kv[0].strip()] = _scalar(kv[1])
    return {"args": args, "gen": gp, "arms": sorted({m.group(1) for m in _TASK.finditer(text)})}


def _results_of(shard_dir: str | None) -> str | None:
    if not shard_dir:
        return None
    hits = sorted(glob.glob(os.path.join(shard_dir, "results", "**", "results_*.json"), recursive=True))
    return hits[0] if hits else None


def _arms_in_results(res: str | None) -> list[str]:
    try:
        with open(res, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError, TypeError):
        return []
    names = list(d.get("config_tasks") or {}) + list(d.get("results") or {})
    return sorted({m.group(1) for n in names for m in [_TASK.fullmatch(n)] if m})


def _arms_in_details(shard_dir: str | None) -> list[str]:
    if not shard_dir:
        return []
    names = glob.glob(os.path.join(shard_dir, "details", "**", "details_*.parquet"), recursive=True)
    return sorted({t.group(1) for n in names for m in [_DETAILS_TASK.match(os.path.basename(n))] if m
                   for t in [_TASK.fullmatch(m.group(1))] if t})


def _arm_items(text: str) -> list[tuple[str, str]]:
    return [(k.strip(), v) for item in text.strip().split(";") if "=" in item for k, v in [item.split("=", 1)]]


def unread_reason(abs_dir: str, has_shards: bool) -> str:
    """why a run's settings cannot be read, from what is in its directory"""
    if has_shards:
        return "没跑完或日志不在：分片目录里没有 results json，也没有带 COMMAND 行的启动日志"
    names = set(_ls(abs_dir))
    if not names:
        return "目录是空的"
    if names <= {"arms.txt", "nshards.txt", "gen", "assign.json", "dispatch_env.txt"}:
        return "没启动或 dry run：只有计划文件（arms.txt / nshards.txt），没有分片"
    if any(n.startswith("census") for n in names) and not any(n in names for n in ("arms.txt", "gen")):
        return "收编来的结果表：只有 census 表，没有 LightEval 运行文件"
    return "目录里没有 LightEval 运行文件（分片目录、results json 或带 COMMAND 行的启动日志）"


def shard_fields(dirs, root: str, parse_arms, model_table: dict | None = None,
                 want: tuple[str, ...] = ("arms",) + GEN_FIELDS, max_shards: int = 64) -> dict:
    """the setting of a run read from its LightEval shards (old layouts: the arms file up the tree, the launch log).

    arms: per shard, arms_shard<k>.txt or arms.txt in the shard's directory, then each parent up to the run root;
    kept are the arms that shard ran (the tasks of its log's COMMAND line, else the task names of its results json,
    else of its details files); the union over the shards.  The other fields: the shard's results json, else its
    COMMAND line.  A field the shards disagree on is not read.  Unread fields carry "why"."""
    dirs = [os.path.abspath(d) for d in dirs]
    first = _rel(dirs[0], root).split("/")[0]
    stop = os.path.join(os.path.abspath(root), first)
    shards = sorted(shards_of(dirs).items())[:max_shards]
    out: dict = {}
    arm_rows, gen_rows = [], []
    for name, info in shards:
        k = SHARD_NAME.match(name).group(3)
        sdir, log = info["dir"], info["log"]
        base = os.path.dirname(sdir) if sdir else os.path.dirname(os.path.dirname(log))
        if log is None:
            log = next((p for d in _upward(base, stop) for p in [os.path.join(d, "logs", name + ".log")]
                        if os.path.isfile(p)), None)
        cmd = launch_line(log)
        parsed = parse_command(cmd[1]) if cmd else None
        res = _results_of(sdir)
        if "arms" in want:
            ran, ran_src = None, None
            if parsed and parsed["arms"]:
                ran, ran_src = parsed["arms"], f"{_rel(log, root)}:{cmd[0]} (COMMAND)"
            if ran is None and res:
                ran = _arms_in_results(res) or None
                ran_src = f"task names in {_rel(res, root)}" if ran else None
            if ran is None:
                ran = _arms_in_details(sdir) or None
                ran_src = "details file names" if ran else None
            afile = next((p for d in _upward(base, stop) for c in (f"arms_shard{k}.txt", "arms.txt")
                          for p in [os.path.join(d, c)] if os.path.isfile(p)), None)
            arm_rows.append((afile, ran, ran_src))
        if any(f in want for f in GEN_FIELDS):
            if res:
                gen_rows.append(results_gen_fields(res, root, model_table))
            elif parsed:
                src = f"{_rel(log, root)}:{cmd[0]} (COMMAND)"
                mc = dict(LE_DEFAULTS, **{a: parsed["args"][a] for a in LE_DEFAULTS if a in parsed["args"]})
                unset = [a for a in LE_DEFAULTS if a not in parsed["args"]]
                gen_rows.append(_gen_fields(parsed["args"].get("model_name"), parsed["gen"], mc, src, model_table,
                                            src + (" + LightEval defaults for " + ", ".join(unset) if unset else "")))
    reason = None if shards else unread_reason(dirs[0], False)
    if "arms" in want:
        out["arms"] = _merge_arms(arm_rows, root, parse_arms, reason)
    for f in GEN_FIELDS:
        if f not in want:
            continue
        vals = [r[f] for r in gen_rows if r[f]["value"] is not None]
        if not gen_rows:
            out[f] = dict(field(None, None), why=reason or unread_reason(dirs[0], True))
        elif not vals:
            out[f] = dict(field(None, gen_rows[0][f]["from"]), why="results json / COMMAND 行里没有这一项")
        elif any(v["value"] != vals[0]["value"] for v in vals):
            out[f] = dict(field(None, vals[0]["from"]), why="各分片不一致")
        else:
            more = f" (+{len(vals) - 1} shards, same)" if len(vals) > 1 else ""
            out[f] = field(vals[0]["value"], vals[0]["from"] + more)
    return out


def _merge_arms(rows: list, root: str, parse_arms, reason: str | None) -> dict:
    if not rows:
        return dict(field(None, None), why=reason or "没有分片")
    if any(a is None for a, _r, _s in rows):
        return dict(field(None, None), why="从分片目录逐级向上到运行根都没有 arms 文件（arms_shard<k>.txt / arms.txt）")
    specs: dict = {}
    for afile, ran, _s in rows:
        try:
            with open(afile, encoding="utf-8", errors="replace") as f:
                items = _arm_items(f.read())
        except OSError:
            return dict(field(None, _rel(afile, root)), why="arms 文件读不了")
        keys = {k for k, _v in items}
        if ran is not None and set(ran) - keys:
            return dict(field(None, _rel(afile, root)),
                        why="arms 文件里没有这些实际跑了的臂：" + "、".join(sorted(set(ran) - keys)))
        kept = [(k, v) for k, v in items if ran is None or k in ran]
        for k, v in kept:
            if specs.get(k, v) != v:
                return dict(field(None, _rel(afile, root)), why=f"各分片的 arms 文件对 {k} 的定义不一致")
            specs[k] = v
    afile, ran, ran_src = rows[0]
    src = _rel(afile, root) + (f" filtered by {ran_src}" if ran_src else " (no record of the arms that ran)")
    files = {a for a, _r, _s in rows}
    if len(rows) > 1:
        src += f" (+{len(rows) - 1} shards, {len(files)} arms file{'s' if len(files) > 1 else ''})"
    parsed = parse_arms(";".join(f"{k}={v}" for k, v in specs.items()))
    return dict(field(arms_value(parsed), src), specs=parsed)


def answers_fields(abs_dir: str, root: str, arm_specs: dict | None, arms_src: str | None,
                   model_table: dict | None = None, also: tuple[str, ...] = (), parse_arms=None,
                   shard_dirs: tuple[str, ...] = ()) -> dict:
    """also = other directories to look for the results json in (the run directory of a table under it);
    parse_arms given = fields still unread are read from the run's shards (shard_fields: old layouts), over
    shard_dirs (default the directory itself)"""
    out = {"arms": field(arms_value(arm_specs or {}), arms_src if arm_specs else None)}
    if arm_specs:
        out["arms"]["specs"] = dict(arm_specs)       # arm name -> strategy (the step's table by strategy, plan 7.6)
    res = find_results(abs_dir)
    for d in also:
        res = res or find_results(d)
    if res is None:
        out.update({k: field(None, None) for k in GEN_FIELDS})
    else:
        out.update(results_gen_fields(res, root, model_table))
    want = tuple(k for k in ("arms",) + GEN_FIELDS if out[k]["value"] is None)
    if parse_arms is not None and want:
        more = shard_fields(shard_dirs or (abs_dir,), root, parse_arms, model_table, want)
        for k in want:
            if more[k]["value"] is not None:
                out[k] = more[k]
            else:
                out[k] = dict(out[k], why=more[k].get("why"))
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
