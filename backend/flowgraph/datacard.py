"""Data cards: one JSON per node with data files (cards/<node id>.json), after the Hugging Face dataset card.

  files[]      path (relative to the output root), format, rows, bytes, mtime
  statistics   the field names and type values of the HF dataset viewer's /statistics response
               (num_examples, partial, statistics[] of {column_name, column_type, column_statistics});
               column types int / float / bool / string_label / string_text / list:
                 int, float      nan_count, nan_proportion, min, max, mean, median, std (ddof 1), histogram
                 bool            nan_count, nan_proportion, frequencies {"True": n, "False": m}
                 string_label    nan_count, nan_proportion, n_unique, frequencies (n_unique <= 30 and
                                 n_unique <= 0.2 x non-null values, the viewer's rule)
                 string_text     the numeric statistics of the string lengths
                 list            the numeric statistics of the list lengths (only the lengths are read)
               histogram: float = 10 equal bins between min and max; int = bins of size
               ceil((max - min + 1) / 10) from min, then max as the last edge (at most 10 bins); a value equal to
               the last edge counts in the last bin.  Means / medians / std rounded to 5 decimals.
               Struct columns are flattened ("a.b"); other types are listed in skipped_columns.
               Over row_cap rows only the first row groups are read and partial is true.
  sample       the first 5 rows, strings cut to 300 characters, lists to 20 items
  analysis     per kind (answers: per arm questions / accuracy / answer length / at max length, b0 x b1 pairs,
               LightEval metric per arm, three examples; prefill: rows, positions per answer, the rows-vs-answers
               validator; routing: share of each chosen class; read: values; router / probe / screen: inputs and
               the main numbers already in the JSON; qset: questions; report: the shallow numbers)
  issues       e.g. "统计超时" (a file took longer than the per-file timeout; the card has what was read before)

Cache: (node, files with size + mtime, the files it depends on) -> card, in a sqlite file; a hit reads no data file.
Every file of the output tree is only read.  Workers: a process pool (each with one Arrow thread)."""
from __future__ import annotations

import bisect
import collections
import concurrent.futures as cf
import datetime
import glob
import hashlib
import json
import math
import os
import re
import signal
import sqlite3
import time

CARD_VERSION = 1
ROW_CAP = 20000
SAMPLE_ROWS = 5
STR_CUT = 300
LIST_CUT = 20
BINS = 10
MAX_LABELS = 30
MAX_LABEL_PROPORTION = 0.2
MAX_FILES = 50
MAX_COLUMNS = 48
DECIMALS = 5
TIMEOUT_S = 60.0
CARD_KINDS = ("answers", "prefill", "ptail", "routing", "read", "router", "probe", "screen", "qset", "report")
# details columns that are big and say nothing in a table (token ids, logits)
HEAVY = ("input_tokens", "output_tokens", "logprobs", "logits", "argmax_logits_eq_gold", "unconditioned_logprobs",
         "fewshot_samples", "images", "kwargs")


class Timeout(Exception):
    pass


# ---------------------------------------------------------------- statistics (pure python over column values)

def _r(x):
    return None if x is None else round(float(x), DECIMALS)


def histogram(vals: list, lo, hi, is_int: bool) -> dict:
    if is_int:
        step = max(1, math.ceil((hi - lo + 1) / BINS))
        edges = list(range(int(lo), int(hi) + 1, step)) + [int(hi)]
    elif lo == hi:
        edges = [lo, hi]
    else:
        size = (hi - lo) / BINS
        edges = [_r(lo + i * size) for i in range(BINS)] + [hi]
    nb = len(edges) - 1
    hist = [0] * nb
    for v in vals:
        i = bisect.bisect_right(edges, v) - 1
        hist[min(max(i, 0), nb - 1)] += 1
    return {"hist": hist, "bin_edges": edges}


def _isnan(x) -> bool:
    return x is None or (isinstance(x, float) and x != x)


def numeric_stats(xs: list, is_int: bool) -> dict:
    n = len(xs)
    nan = sum(1 for x in xs if _isnan(x))
    inf = sum(1 for x in xs if isinstance(x, float) and math.isinf(x))
    vals = sorted(x for x in xs if not _isnan(x) and not (isinstance(x, float) and math.isinf(x)))
    out = {"nan_count": nan, "nan_proportion": _r(nan / n) if n else 0.0}
    if inf:
        out["inf_count"] = inf                          # not in the /statistics layout: stats are over finite values
    if not vals:
        out.update(min=None, max=None, mean=None, median=None, std=None, histogram=None)
        return out
    k = len(vals)
    mean = sum(vals) / k
    med = vals[k // 2] if k % 2 else (vals[k // 2 - 1] + vals[k // 2]) / 2
    std = math.sqrt(sum((v - mean) ** 2 for v in vals) / (k - 1)) if k > 1 else None
    lo, hi = vals[0], vals[-1]
    if is_int:
        lo, hi = int(lo), int(hi)
    out.update(min=lo, max=hi, mean=_r(mean), median=_r(med), std=_r(std), histogram=histogram(vals, lo, hi, is_int))
    return out


def column_type_of(values: list, hint: str | None = None) -> str | None:
    """hint from the Arrow type when there is one (int / float / bool / string / list); else from the values"""
    kind = hint
    if kind is None:
        seen = {type(v) for v in values if v is not None}
        if not seen:
            return None
        if seen <= {bool}:
            kind = "bool"
        elif seen <= {int}:
            kind = "int"
        elif seen <= {int, float}:
            kind = "float"
        elif seen <= {str}:
            kind = "string"
        elif seen <= {list, tuple}:
            kind = "list"
        else:
            return None
    if kind == "string":
        nn = [v for v in values if v is not None]
        uniq = len(set(nn))
        return "string_label" if nn and uniq <= MAX_LABELS and uniq <= MAX_LABEL_PROPORTION * len(nn) else "string_text"
    return kind


def column_statistics(values: list, ctype: str) -> dict:
    n = len(values)
    if ctype in ("int", "float"):
        return numeric_stats([None if _isnan(v) else v for v in values], ctype == "int")
    if ctype == "bool":
        nan = sum(v is None for v in values)
        c = collections.Counter(v for v in values if v is not None)
        return {"nan_count": nan, "nan_proportion": _r(nan / n) if n else 0.0,
                "frequencies": {"True": c.get(True, 0), "False": c.get(False, 0)}}
    if ctype == "string_label":
        nan = sum(v is None for v in values)
        c = collections.Counter(v for v in values if v is not None)
        return {"nan_count": nan, "nan_proportion": _r(nan / n) if n else 0.0, "n_unique": len(c),
                "frequencies": dict(sorted(c.items(), key=lambda kv: (-kv[1], str(kv[0]))))}
    if ctype in ("string_text", "list"):
        return numeric_stats([None if v is None else len(v) for v in values], True)
    raise ValueError(ctype)


def table_statistics(columns: dict[str, list], hints: dict[str, str | None], num_examples: int, partial: bool,
                     lengths: dict[str, list] | None = None) -> dict:
    """columns: name -> values (for list columns, `lengths` may carry the lengths instead of the values)"""
    stats, skipped = [], []
    for name in list(columns)[:MAX_COLUMNS]:
        vals = columns[name]
        ctype = column_type_of(vals, hints.get(name))
        if ctype is None:
            skipped.append(name)
            continue
        if ctype == "list" and lengths and name in lengths:
            cs = numeric_stats(lengths[name], True)
        else:
            cs = column_statistics(vals, ctype)
        stats.append({"column_name": name, "column_type": ctype, "column_statistics": cs})
    skipped += list(columns)[MAX_COLUMNS:]
    return {"num_examples": num_examples, "statistics": stats, "partial": partial, "skipped_columns": skipped}


def _cut(v):
    if isinstance(v, str):
        return v if len(v) <= STR_CUT else v[:STR_CUT] + "…"
    if isinstance(v, (list, tuple)):
        return [_cut(x) for x in list(v)[:LIST_CUT]]
    if isinstance(v, dict):
        return {k: _cut(x) for k, x in v.items()}
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return str(v)
    if isinstance(v, (bytes, bytearray)):
        return f"<{len(v)} bytes>"
    return v


def _flatten(d: dict, prefix: str = "", depth: int = 2) -> dict:
    out = {}
    for k, v in d.items():
        name = f"{prefix}{k}"
        if isinstance(v, dict) and depth > 1:
            out.update(_flatten(v, name + ".", depth - 1))
        else:
            out[name] = v
    return out


# ---------------------------------------------------------------- file access (patched in the cache test)

class _Deadline:
    """per-file timeout: a real-time alarm where the platform has one (Unix), and a check after each file"""

    def __init__(self, seconds: float):
        self.s = seconds
        self.t = None
        self.armed = False

    def start(self):
        self.t = time.monotonic()
        if hasattr(signal, "setitimer") and self.s > 0:
            try:
                signal.signal(signal.SIGALRM, _alarm)
                signal.setitimer(signal.ITIMER_REAL, max(self.s, 1e-6))
                self.armed = True
            except ValueError:                           # not the main thread
                self.armed = False

    def check(self):
        if self.t is not None and time.monotonic() - self.t > self.s:
            raise Timeout()

    def stop(self):
        if self.armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            self.armed = False


def _alarm(signum, frame):                               # noqa: ARG001
    raise Timeout()


_DEADLINE: _Deadline | None = None


def _file_step(fn, *args):
    d = _DEADLINE
    if d is None:
        return fn(*args)
    d.start()
    try:
        r = fn(*args)
        d.check()
        return r
    finally:
        d.stop()


def _open_parquet(path: str):
    import pyarrow.parquet as pq  # type: ignore
    return pq.ParquetFile(path)


def _load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _arrow_hint(t) -> str | None:
    import pyarrow as pa  # type: ignore
    if pa.types.is_boolean(t):
        return "bool"
    if pa.types.is_integer(t):
        return "int"
    if pa.types.is_floating(t):
        return "float"
    if pa.types.is_string(t) or pa.types.is_large_string(t):
        return "string"
    if pa.types.is_list(t) or pa.types.is_large_list(t) or pa.types.is_fixed_size_list(t):
        return "list"
    return None


def _read_parquet_rows(paths: list[str], row_cap: int, columns: list[str] | None = None,
                       drop: tuple = ()) -> tuple[dict, dict, dict, list[dict], int, bool]:
    """first row groups of the files up to row_cap rows -> (columns, hints, list lengths, first rows, total rows,
    partial); structs flattened, dropped names skipped"""
    import pyarrow as pa  # type: ignore
    import pyarrow.compute as pc  # type: ignore
    total, tables, read = 0, [], 0
    files = []
    for p in paths:
        f = _file_step(_open_parquet, p)
        files.append(f)
        total += f.metadata.num_rows
    for f in files:
        for i in range(f.num_row_groups):
            if read >= row_cap:
                break
            cols = None
            if columns:
                names = set(f.schema_arrow.names)
                cols = [c for c in columns if c in names] or None
            t = _file_step(f.read_row_group, i, cols)
            while any(pa.types.is_struct(fld.type) for fld in t.schema):
                t = t.flatten()
            keep = [n for n in t.column_names if not any(n == d or n.endswith("." + d) or ("." + d + ".") in n
                                                         or n.startswith(d + ".") for d in drop)]
            t = t.select(keep)
            if read + t.num_rows > row_cap:
                t = t.slice(0, row_cap - read)
            tables.append(t)
            read += t.num_rows
    if not tables:
        return {}, {}, {}, [], total, False
    try:
        t = pa.concat_tables(tables, promote_options="permissive")
    except TypeError:                                   # older pyarrow
        t = pa.concat_tables(tables, promote=True)
    cols, hints, lengths = {}, {}, {}
    for name in t.column_names:
        c = t.column(name)
        h = _arrow_hint(c.type)
        if pa.types.is_null(c.type):
            h = None
        hints[name] = h
        if h == "list":
            lengths[name] = pc.list_value_length(c).to_pylist()
            cols[name] = lengths[name]                  # only the lengths are kept for list columns
        else:
            cols[name] = c.to_pylist()
    first = t.slice(0, SAMPLE_ROWS).to_pylist()
    return cols, hints, lengths, first, total, read < total


def parquet_statistics(paths: list[str], row_cap: int = ROW_CAP, columns: list[str] | None = None,
                       drop: tuple = ()) -> dict:
    cols, hints, lengths, first, total, partial = _read_parquet_rows(paths, row_cap, columns, drop)
    s = table_statistics(cols, hints, total, partial, lengths)
    s["_sample"] = [{k: _cut(v) for k, v in r.items()} for r in first]
    return s


def json_records(d) -> list[dict]:
    """the largest table inside a JSON document: a dict of dicts (one row per key), a list of dicts, or a dict of
    scalars / lists (key, value) -- at the top or one level down"""
    cands = [d] + ([v for v in d.values() if isinstance(v, (dict, list))] if isinstance(d, dict) else [])
    if isinstance(d, dict):                              # the dict-valued entries of a mixed top level (read: b0, b1)
        sub = {k: v for k, v in d.items() if isinstance(v, dict)}
        if 2 <= len(sub) < len(d):
            cands.append(sub)
    best, best_rank = [], (-1, -1)
    for c in cands:
        rows, rank = [], 0
        if isinstance(c, dict) and c and all(isinstance(v, dict) for v in c.values()):
            rows = [{"key": k, **_flatten(v, depth=1)} for k, v in c.items()]
            rank = 2
        elif isinstance(c, list) and c and all(isinstance(v, dict) for v in c):
            rows = [_flatten(v, depth=1) for v in c]
            rank = 2
        elif isinstance(c, dict) and c and c is not d and all(not isinstance(v, dict) for v in c.values()):
            rows = [{"key": k, "value": v} for k, v in c.items()]
            rank = 1
        if len(rows) >= 2 and (rank, len(rows)) > best_rank:
            best, best_rank = rows, (rank, len(rows))
    return best


def json_statistics(rows: list[dict]) -> dict:
    names = []
    for r in rows:
        for k in r:
            if k not in names:
                names.append(k)
    cols = {}
    for k in names:
        vals = [r.get(k) for r in rows]
        vals = [json.dumps(v, sort_keys=True) if isinstance(v, dict) else v for v in vals]
        cols[k] = vals
    s = table_statistics(cols, {}, len(rows), False)
    s["_sample"] = [{k: _cut(v) for k, v in r.items()} for r in rows[:SAMPLE_ROWS]]
    return s


# ---------------------------------------------------------------- which files belong to a node

def _walk(top: str, pred) -> list[str]:
    out = []
    for dp, dn, fn in os.walk(top):
        dn.sort()
        out.extend(os.path.join(dp, f) for f in sorted(fn) if pred(f))
    return out


def _details(d: str) -> list[str]:
    out = []
    gen = os.path.join(d, "gen")
    tops = [os.path.join(gen, s, "details") for s in sorted(os.listdir(gen))] if os.path.isdir(gen) else []
    tops.append(os.path.join(d, "details"))
    for t in tops:
        if os.path.isdir(t):
            out.extend(_walk(t, lambda f: f.startswith("details_") and f.endswith(".parquet")))
    return out


def node_files(n: dict, root: str) -> dict:
    """{"primary": [...], "details": [...], "json": [...]} absolute paths of the node's data files"""
    kind = n["kind"]
    paths = [p for p in n.get("paths") or [] if ":" not in p.split("/")[0]]
    absd = [os.path.normpath(os.path.join(root, p)) for p in paths]
    out = {"primary": [], "details": [], "json": []}
    if kind == "answers":
        for d in absd:
            if os.path.isdir(d):
                c = os.path.join(d, "census.parquet")
                if os.path.isfile(c) and c not in out["primary"]:
                    out["primary"].append(c)
                out["details"].extend(x for x in _details(d) if x not in out["details"])
            elif d.endswith("census.parquet") and os.path.isfile(d) and d not in out["primary"]:
                out["primary"].append(d)
    elif kind in ("prefill", "ptail"):
        for d in absd[:1]:
            if os.path.isdir(d):
                out["primary"] = sorted(glob.glob(os.path.join(d, "*", "rescore_*.parquet")))
    elif kind in ("routing", "read", "router", "probe", "screen", "report"):
        out["json"] = [p for p in absd if p.endswith(".json") and os.path.isfile(p)]
        if kind == "routing":
            out["json"].sort(key=lambda p: p.endswith(".assign.json"))   # the route file first
    return out


def _sig(paths: list[str], root: str) -> list:
    out = []
    for p in paths:
        try:
            s = os.stat(p)
            out.append([os.path.relpath(p, root).replace(os.sep, "/"), s.st_size, s.st_mtime_ns])
        except OSError:
            out.append([os.path.relpath(p, root).replace(os.sep, "/"), None, None])
    return out


# ---------------------------------------------------------------- analysis per kind

def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x else None


def _shallow(d: dict, limit: int = 16) -> dict:
    out = {}
    for k, v in d.items():
        if _num(v) is not None or isinstance(v, (str, bool)) and len(str(v)) <= 80:
            out[k] = v
        if len(out) >= limit:
            break
    return out


def _arm_of_task(name: str) -> str:
    try:
        return str(name).split("|")[0].rsplit("__", 1)[1]
    except IndexError:
        return "?"


def _answers_analysis(n: dict, census: dict | None, details: list[str]) -> dict:
    out: dict = {}
    maxlen = _num((n.get("metrics") or {}).get("max_new_tokens"))
    if census and "arm" in census.get("cols", {}):
        c = census["cols"]
        arms = collections.OrderedDict()
        for i, arm in enumerate(c["arm"]):
            arms.setdefault(arm, []).append(i)
        res = {}
        for arm, idx in arms.items():
            sc = [c["score"][i] for i in idx if "score" in c and _num(c["score"][i]) is not None]
            no = [c["n_out"][i] for i in idx if "n_out" in c and _num(c["n_out"][i]) is not None]
            res[arm] = {"questions": len(idx), "accuracy": _r(sum(sc) / len(sc)) if sc else None,
                        "n_out_mean": round(sum(no) / len(no), 3) if no else None,
                        "at_max_length": sum(1 for x in no if x >= maxlen) if maxlen and no else None}
        out["arms"] = res
        out["questions"] = len(set(c.get("qid") or [])) or None
        out["max_new_tokens"] = maxlen
        if {"b0", "b1"} <= set(arms) and "qid" in c and "score" in c:
            s = {a: {c["qid"][i]: c["score"][i] for i in arms[a]} for a in ("b0", "b1")}
            both = set(s["b0"]) & set(s["b1"])
            right = lambda x: _num(x) is not None and x > 0  # noqa: E731
            out["pairs"] = {"arms": ["b0", "b1"],
                            "both_right": sum(right(s["b0"][q]) and right(s["b1"][q]) for q in both),
                            "both_wrong": sum(not right(s["b0"][q]) and not right(s["b1"][q]) for q in both),
                            "only_b0": sum(right(s["b0"][q]) and not right(s["b1"][q]) for q in both),
                            "only_b1": sum(not right(s["b0"][q]) and right(s["b1"][q]) for q in both)}
        out["score_source"] = "census.parquet (per question and arm)"
    if details:
        per_arm: dict = collections.defaultdict(list)
        metric_name = None
        examples = []
        for p in details:
            f = _file_step(_open_parquet, p)
            names = set(f.schema_arrow.names)
            want = [x for x in ("doc", "metric", "model_response") if x in names]
            for i in range(f.num_row_groups):
                t = _file_step(f.read_row_group, i, want)
                for r in t.to_pylist():
                    doc, met, resp = r.get("doc") or {}, r.get("metric") or {}, r.get("model_response") or {}
                    arm = _arm_of_task(doc.get("task_name"))
                    if metric_name is None:
                        metric_name = next((k for k, v in met.items() if _num(v) is not None), None)
                    v = _num(met.get(metric_name)) if metric_name else None
                    if v is not None:
                        per_arm[arm].append(v)
                    if len(examples) < 3:
                        text = (resp.get("text") or [""])
                        examples.append({"arm": arm, "id": doc.get("id"), "query": _cut(doc.get("query") or ""),
                                         "response": _cut(text[0] if text else ""),
                                         "metric": {k: _cut(x) for k, x in met.items() if not isinstance(x, list)}})
        out["lighteval"] = {"metric": metric_name,
                            "arms": {a: {"rows": len(v), "accuracy": _r(sum(v) / len(v)) if v else None}
                                     for a, v in sorted(per_arm.items())}}
        out["examples"] = examples
    return out


def _prefill_analysis(n: dict, s: dict, cols: dict, answers_dir: str | None, check: bool) -> dict:
    out: dict = {"rows": s.get("num_examples")}
    pos = cols.get("n_out") or cols.get("n_prompt") or []
    pos = [x for x in pos if _num(x) is not None]
    if pos:
        out["positions"] = {"mean": _r(sum(pos) / len(pos)), "min": min(pos), "max": max(pos),
                            "field": "n_out" if cols.get("n_out") else "n_prompt"}
    if "arm" in cols:
        out["arms"] = dict(collections.Counter(cols["arm"]))
    if check and n["kind"] == "prefill":
        from . import prefill_check
        if answers_dir:
            r = prefill_check.check(os.path.dirname(os.path.dirname(s["_files"][0])) if s.get("_files") else "",
                                    answers_dir)
            out["check"] = {k: r.get(k) for k in ("verdict", "rows", "answers", "matched", "mismatched", "extra",
                                                  "missing", "tie_tolerated", "reason")}
        else:
            out["check"] = {"verdict": "unknown", "reason": "the answers it was made from are not known"}
    return out


def _routing_analysis(docs: list) -> dict:
    out: dict = {}
    route = next((d for d in docs if isinstance(d, dict) and "choices" in d), None)
    if route:
        ch = route.get("choices") or {}
        c = collections.Counter()
        for v in ch.values():
            for x in (v.values() if isinstance(v, dict) else [v]):
                c["no insertion" if x in (None, "b0", "") else str(x)] += 1
        tot = sum(c.values())
        out["questions"] = len(ch)
        out["choices"] = {k: {"count": v, "share": _r(v / tot)} for k, v in sorted(c.items(), key=lambda kv: -kv[1])}
        out["candidates"] = route.get("candidates")
        out["fixed"] = route.get("fixed")
    assign = next((d for d in docs if isinstance(d, dict) and d and all(isinstance(v, list) for v in d.values())), None)
    if assign:
        c = collections.Counter(a for v in assign.values() for a in (v or ["(none)"]))
        out["assigned"] = dict(c.most_common(20))
    return out


def _read_analysis(n: dict, d: dict) -> dict:
    out = {}
    rv, fv = _num(d.get("router_value")), _num(d.get("fixed_value"))
    out["router_value"], out["fixed_value"] = rv, fv
    out["router_minus_fixed"] = _r(rv - fv) if rv is not None and fv is not None else None
    arms = {k: v for k, v in d.items() if isinstance(v, dict)}
    shares = [_num(v.get("insert_share")) for v in arms.values() if _num(v.get("insert_share")) is not None]
    out["insert_share"] = _r(sum(shares) / len(shares)) if shares else None
    out["arms"] = {k: _shallow(v) for k, v in arms.items()}
    out["seeds"] = (n.get("partition") or {}).get("seeds") or []
    out["missing_routed_answers"] = d.get("missing_routed_answers")
    return out


def _router_analysis(d: dict) -> dict:
    keys = ("candidates", "fixed", "feature_set", "learner", "rule", "tau", "train_questions", "train_seeds",
            "train_means", "value_lower")
    out = {k: d.get(k) for k in keys if k in d}
    if isinstance(d.get("train_dirs"), list):
        out["train_dirs"] = len(d["train_dirs"])
    return out


def _probe_analysis(d: dict) -> dict:
    out: dict = {}
    if isinstance(d.get("cells"), dict):
        out["cells"] = sorted(d["cells"])
    if isinstance(d.get("variants"), dict):
        out["variants"] = len(d["variants"])
    if isinstance(d.get("summary"), dict):
        out["summary"] = {k: _shallow(v) if isinstance(v, dict) else v for k, v in list(d["summary"].items())[:20]}
    out.update({k: v for k, v in _shallow(d).items() if k not in out})
    return out


def _screen_analysis(d: dict) -> dict:
    out = _shallow(d)
    if isinstance(d.get("arms"), dict):
        out["arms"] = len(d["arms"])
        out["arm_values"] = {k: _cut(v) for k, v in list(d["arms"].items())[:24]}
    return out


# ---------------------------------------------------------------- one node

def _deps(n: dict, ctx: dict, root: str) -> tuple[list[str], str | None]:
    """files outside the node that its card reads: the census of the answers of a question set; the answers' details
    of a prefill (the validator).  -> (paths, answers dir)"""
    if n["kind"] == "qset":
        for a in ctx.get("downstream", {}).get(n["id"], []):
            f = node_files(a, root)["primary"]
            if f:
                return f[:1], None
        return [], None
    if n["kind"] == "prefill":
        a = ctx.get("upstream", {}).get(n["id"])
        if a and a.get("paths"):
            d = os.path.join(root, a["paths"][0])
            if os.path.isdir(d):
                return _details(d), d
    return [], None


def card_for(n: dict, root: str, ctx: dict, timeout_s: float = TIMEOUT_S, check_prefill: bool = True) -> dict:
    global _DEADLINE
    files = node_files(n, root)
    allf = files["primary"] + files["details"] + files["json"]
    card: dict = {"version": CARD_VERSION, "id": n["id"], "kind": n["kind"], "label": n.get("label"),
                  "files": [], "files_total": len(allf), "statistics": None, "sample": [], "analysis": {},
                  "issues": []}
    _DEADLINE = _Deadline(timeout_s)
    try:
        for p in allf[:MAX_FILES]:
            st = os.stat(p)
            fmt = "parquet" if p.endswith(".parquet") else "json" if p.endswith(".json") else "file"
            card["files"].append({"path": os.path.relpath(p, root).replace(os.sep, "/"), "format": fmt, "rows": None,
                                  "bytes": st.st_size,
                                  "mtime": datetime.datetime.fromtimestamp(st.st_mtime, datetime.timezone.utc)
                                  .strftime("%Y-%m-%dT%H:%M:%SZ")})
        for f in card["files"]:
            if f["format"] == "parquet":
                f["rows"] = _file_step(_open_parquet, os.path.join(root, f["path"])).metadata.num_rows
        kind = n["kind"]
        if kind == "answers":
            census = None
            if files["primary"]:
                cols, hints, lengths, first, total, partial = _read_parquet_rows(files["primary"], ROW_CAP)
                s = table_statistics(cols, hints, total, partial, lengths)
                card["statistics"], card["sample"] = s, [{k: _cut(v) for k, v in r.items()} for r in first]
                census = {"cols": cols}
            elif files["details"]:
                s = parquet_statistics(files["details"], ROW_CAP, drop=HEAVY)
                card["sample"] = s.pop("_sample")
                card["statistics"] = s
            card["analysis"] = _answers_analysis(n, census, files["details"][:8])
        elif kind in ("prefill", "ptail") and files["primary"]:
            cols, hints, lengths, first, total, partial = _read_parquet_rows(files["primary"], ROW_CAP)
            s = table_statistics(cols, hints, total, partial, lengths)
            card["statistics"], card["sample"] = s, [{k: _cut(v) for k, v in r.items()} for r in first]
            _deps_files, adir = _deps(n, ctx, root)
            card["analysis"] = _prefill_analysis(n, dict(s, _files=files["primary"]), cols, adir, check_prefill)
        elif files["json"]:
            docs = [_file_step(_load_json, p) for p in files["json"]]
            for f, d in zip(card["files"], docs):
                if f["format"] == "json":
                    f["rows"] = len(json_records(d)) or None
            rows = json_records(docs[0])
            if rows:
                s = json_statistics(rows)
                card["sample"] = s.pop("_sample")
                card["statistics"] = s
            d0 = docs[0] if isinstance(docs[0], dict) else {}
            if kind == "routing":
                card["analysis"] = _routing_analysis(docs)
            elif kind == "read":
                card["analysis"] = _read_analysis(n, d0)
            elif kind == "router":
                card["analysis"] = _router_analysis(d0)
                card["analysis"]["route_files"] = len(docs)
            elif kind == "probe":
                card["analysis"] = _probe_analysis(d0)
            elif kind == "screen":
                card["analysis"] = _screen_analysis(d0)
            else:
                card["analysis"] = _shallow(d0)
        elif kind == "qset":
            deps, _ = _deps(n, ctx, root)
            out = {"range": (n.get("partition") or {}).get("range") or "all", "questions": None}
            if deps:
                cols, *_rest = _read_parquet_rows(deps[:1], 10 ** 7, columns=["qid"])
                out["questions"] = len(set(cols.get("qid") or [])) or None
                out["from"] = os.path.relpath(deps[0], root).replace(os.sep, "/")
            card["analysis"] = out
    except Timeout:
        card["issues"].append("统计超时")
    except Exception as e:                               # noqa: BLE001 (a broken file is reported on its card)
        card["issues"].append(f"读不出：{type(e).__name__}: {str(e)[:200]}")
    finally:
        if _DEADLINE is not None:
            _DEADLINE.stop()
        _DEADLINE = None
    return card


# ---------------------------------------------------------------- the whole inventory

def _context(doc: dict) -> dict:
    nodes = {n["id"]: n for n in doc["nodes"]}
    up, down = {}, collections.defaultdict(list)
    for a in doc.get("arrows") or []:
        if a["type"] == "prefill":
            src = [nodes[i] for i in a["inputs"] if i in nodes and nodes[i]["kind"] == "answers"]
            for o in a["outputs"]:
                if src:
                    up[o] = src[0]
        if a["type"] == "generate":
            for i in a["inputs"]:
                if i in nodes and nodes[i]["kind"] == "qset":
                    down[i].extend(nodes[o] for o in a["outputs"] if o in nodes and nodes[o]["kind"] == "answers")
    for k in down:
        down[k].sort(key=lambda n: n["id"])
    return {"upstream": up, "downstream": dict(down)}


def wanted(doc: dict, root: str) -> list[dict]:
    out = []
    for n in sorted(doc["nodes"], key=lambda n: n["id"]):
        if n["kind"] not in CARD_KINDS:
            continue
        if n["kind"] == "qset" or any(":" not in p.split("/")[0] for p in n.get("paths") or []):
            out.append(n)
    return out


def pick_sample(nodes: list[dict], k: int) -> list[dict]:
    """k nodes spread over the kinds (round robin over kinds in a fixed order, ids in order within a kind)"""
    by = collections.defaultdict(list)
    for n in nodes:
        by[n["kind"]].append(n)
    order = [x for x in CARD_KINDS if x in by]
    out, i = [], 0
    while len(out) < k and any(by[x] for x in order):
        x = order[i % len(order)]
        if by[x]:
            step = max(1, len(by[x]) // 3)
            out.append(by[x].pop(min(len(by[x]) - 1, (i // len(order)) * step % max(1, len(by[x])))))
        i += 1
    return out


def signature(n: dict, root: str, ctx: dict) -> str:
    f = node_files(n, root)
    deps, _ = _deps(n, ctx, root)
    body = [CARD_VERSION, n["kind"], n.get("label"), (n.get("metrics") or {}).get("max_new_tokens"),
            (n.get("partition") or {}), _sig(f["primary"] + f["details"] + f["json"], root), _sig(deps, root)]
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def pool_context():
    """forkserver on POSIX (spawn elsewhere): the parent may hold Arrow / sqlite threads, and fork() from a threaded
    process can deadlock a child"""
    import multiprocessing as mp
    methods = mp.get_all_start_methods()
    return mp.get_context("forkserver" if "forkserver" in methods else "spawn")


def _init_worker():
    try:
        import pyarrow as pa  # type: ignore
        pa.set_cpu_count(1)
        pa.set_io_thread_count(1)
    except Exception:                                    # noqa: BLE001
        pass


def _job(args):
    n, root, ctx, timeout_s, check = args
    return card_for(n, root, ctx, timeout_s, check)


def _finite(obj):
    """inf / -inf / nan as the strings "inf" / "-inf" / "nan" (JSON has no such numbers)"""
    if isinstance(obj, float) and not math.isfinite(obj):
        return "nan" if obj != obj else ("inf" if obj > 0 else "-inf")
    if isinstance(obj, dict):
        return {k: _finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_finite(v) for v in obj]
    return obj


def _dump(obj) -> str:
    return json.dumps(_finite(obj), ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
                      allow_nan=False)


def _write(path: str, text: str) -> None:
    with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def run(doc: dict, root: str, out_dir: str, cache: str | None = None, workers: int = 4, timeout_s: float = TIMEOUT_S,
        limit: int | None = None, check_prefill: bool = True, log=None) -> dict:
    t0 = time.time()
    os.makedirs(out_dir, exist_ok=True)
    ctx = _context(doc)
    nodes = wanted(doc, root)
    if limit:
        nodes = pick_sample(nodes, limit)
    db = None
    if cache:
        os.makedirs(os.path.dirname(os.path.abspath(cache)), exist_ok=True)
        db = sqlite3.connect(cache)
        db.execute("create table if not exists cards (id text primary key, sig text, card text)")
    sigs, cards, todo = {}, {}, []
    for n in nodes:
        sigs[n["id"]] = signature(n, root, ctx)
        if db is not None:
            r = db.execute("select sig, card from cards where id = ?", (n["id"],)).fetchone()
            if r and r[0] == sigs[n["id"]]:
                cards[n["id"]] = json.loads(r[1])
                continue
        todo.append(n)
    cached = len(cards)
    jobs = [(n, root, ctx, timeout_s, check_prefill) for n in todo]
    if workers <= 1 or len(jobs) <= 1:
        results = [_job(j) for j in jobs]
    else:
        with cf.ProcessPoolExecutor(max_workers=min(workers, 32), mp_context=pool_context(),
                                    initializer=_init_worker) as ex:
            results = list(ex.map(_job, jobs, chunksize=1))
    timeouts = 0
    for c in results:
        cards[c["id"]] = c
        bad = "统计超时" in c["issues"]
        timeouts += bad
        if db is not None and not bad:
            db.execute("insert or replace into cards (id, sig, card) values (?, ?, ?)", (c["id"], sigs[c["id"]], _dump(c)))
    if db is not None:
        db.commit()
        db.close()
    index = {}
    for nid in sorted(cards):
        c = cards[nid]
        _write(os.path.join(out_dir, f"{nid}.json"), _dump(c))
        index[nid] = {"kind": c["kind"], "rows": (c.get("statistics") or {}).get("num_examples"),
                      "partial": (c.get("statistics") or {}).get("partial"), "issues": len(c["issues"]),
                      "files": c.get("files_total", 0)}
    by_kind = dict(sorted(collections.Counter(c["kind"] for c in cards.values()).items()))
    res = {"cards": len(cards), "cached": cached, "computed": len(results), "timeouts": timeouts, "by_kind": by_kind,
           "issues": sum(1 for c in cards.values() if c["issues"]), "seconds": round(time.time() - t0, 1)}
    _write(os.path.join(out_dir, "index.json"),
           _dump({"generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "counts": res, "nodes": index}))
    if log:
        log(json.dumps(res, ensure_ascii=False))
    return res


# ---------------------------------------------------------------- experiment cards (per cell, never merged)

def _cell(n: dict) -> str:
    p = n.get("partition") or {}
    return f"{p.get('model')}|{p.get('dataset')}" if p.get("model") and p.get("dataset") else "-"


def _mean(xs):
    v = [x for x in xs if _num(x) is not None]
    return _r(sum(v) / len(v)) if v else None


def experiment_cards(doc: dict, cards_dir: str) -> int:
    """cards/exp_<id>.json: the members' analysis as a table by cell (statistics are not merged)"""
    nodes = {n["id"]: n for n in doc["nodes"]}
    written = 0
    for e in doc.get("experiments") or []:
        cells: dict = collections.OrderedDict()
        rows = []
        for mid in e["members"]:
            p = os.path.join(cards_dir, f"{mid}.json")
            if not os.path.isfile(p) or mid not in nodes:
                continue
            with open(p, encoding="utf-8") as f:
                c = json.load(f)
            an = c.get("analysis") or {}
            n = nodes[mid]
            cell = _cell(n)
            row = {"id": mid, "cell": cell, "seeds": (n.get("partition") or {}).get("seeds") or [],
                   "rows": (c.get("statistics") or {}).get("num_examples"), "issues": c.get("issues") or []}
            if e["kind"] == "answers":
                row["accuracy"] = {a: v.get("accuracy") for a, v in (an.get("arms") or {}).items()}
                if not row["accuracy"] and an.get("lighteval"):
                    row["accuracy"] = {a: v.get("accuracy") for a, v in an["lighteval"]["arms"].items()}
                row["pairs"] = an.get("pairs")
            elif e["kind"] == "read":
                for k in ("router_value", "router_minus_fixed", "fixed_value", "insert_share"):
                    row[k] = an.get(k)
            elif e["kind"] == "routing":
                row["choices"] = {k: v.get("share") for k, v in (an.get("choices") or {}).items()}
            elif e["kind"] == "prefill":
                row["verdict"] = (an.get("check") or {}).get("verdict")
            rows.append(row)
            cells.setdefault(cell, []).append(row)
        if not rows:
            continue
        table = {}
        for cell, rs in cells.items():
            t = {"members": [r["id"] for r in rs], "seeds": sorted({s for r in rs for s in r["seeds"]}),
                 "rows": sum(r["rows"] or 0 for r in rs)}
            if e["kind"] == "answers":
                arms = sorted({a for r in rs for a in (r.get("accuracy") or {})})
                t["accuracy"] = {a: _mean([(r.get("accuracy") or {}).get(a) for r in rs]) for a in arms}
            elif e["kind"] == "read":
                for k in ("router_value", "router_minus_fixed", "fixed_value", "insert_share"):
                    t[k] = _mean([r.get(k) for r in rs])
            elif e["kind"] == "prefill":
                t["verdicts"] = dict(collections.Counter(r.get("verdict") or "unknown" for r in rs))
            table[cell] = t
        _write(os.path.join(cards_dir, f"exp_{e['id']}.json"),
               _dump({"id": e["id"], "kind": e["kind"], "cells": table, "rows": rows}))
        written += 1
    return written


_COPY_SUFFIX = re.compile(r"^(r[0-9]+)s[0-9]+$")


def _member_accuracy(an: dict) -> dict:
    """arm -> accuracy of one answers member, as the experiment cards read it (census first, else LightEval)"""
    acc = {a: v.get("accuracy") for a, v in (an.get("arms") or {}).items()}
    if not acc and an.get("lighteval"):
        acc = {a: v.get("accuracy") for a, v in an["lighteval"]["arms"].items()}
    return acc


def strategy_key(spec: str) -> tuple[str, str]:
    """(row key, row label) of a strategy: every no-insertion arm is one row "不插入" """
    from .signature import strategy_text
    spec = str(spec).strip()
    if spec.startswith("BaselineStrategy"):
        return "BaselineStrategy", "不插入"
    return spec, strategy_text(spec)


def step_cards(doc: dict, cards_dir: str) -> int:
    """cards/step_<id>.json (plan 7.6): the step's table, rows by kind (answers: the strategies by content, mean
    accuracy of the members' arms with that strategy, from the same member cards as the experiment cards; read: the
    router variants, router - fixed; other kinds: the variants, member counts), columns = model|dataset cells"""
    nodes = {n["id"]: n for n in doc["nodes"]}
    exps = {e["id"]: e for e in doc.get("experiments") or []}
    written = 0
    for s in doc.get("steps") or []:
        rows: dict = collections.OrderedDict()
        acc: dict = collections.defaultdict(lambda: collections.defaultdict(lambda: {"vals": [], "seeds": set(), "n": 0}))
        metric = {"answers": "accuracy", "read": "router_minus_fixed"}.get(s["kind"])
        skipped = 0
        for vid in s["variants"]:
            e = exps.get(vid)
            if not e:
                continue
            for mid in e["members"]:
                n = nodes.get(mid)
                if n is None or _cell(n) == "-":
                    continue
                cell, seeds = _cell(n), (n.get("partition") or {}).get("seeds") or []
                if s["kind"] == "answers":
                    p = os.path.join(cards_dir, f"{mid}.json")
                    if not os.path.isfile(p):
                        continue
                    with open(p, encoding="utf-8") as f:
                        an = json.load(f).get("analysis") or {}
                    specs = ((n.get("setting") or {}).get("arms") or {}).get("specs") or {}
                    per: dict = collections.defaultdict(list)
                    for arm, a in _member_accuracy(an).items():
                        spec = specs.get(arm) or specs.get(_COPY_SUFFIX.sub(lambda m: m.group(1), str(arm)))
                        if spec is None or _num(a) is None:
                            skipped += spec is None
                            continue
                        per[strategy_key(spec)].append(a)
                    for (key, label), xs in per.items():
                        r = rows.setdefault(key, {"label": label, "variants": set()})
                        r["variants"].add(vid)
                        c = acc[key][cell]
                        c["vals"].append(sum(xs) / len(xs))
                        c["seeds"] |= set(seeds)
                        c["n"] += 1
                else:
                    r = rows.setdefault(vid, {"label": e["title"], "variants": {vid}})
                    c = acc[vid][cell]
                    c["n"] += 1
                    c["seeds"] |= set(seeds)
                    v = _num((n.get("metrics") or {}).get(metric)) if metric else None
                    if v is not None:
                        c["vals"].append(v)
        if not rows:
            continue
        order = sorted(rows, key=lambda k: (k != "BaselineStrategy", -len(acc[k]), rows[k]["label"]))
        _write(os.path.join(cards_dir, f"step_{s['id']}.json"), _dump({
            "id": s["id"], "kind": s["kind"], "role": s.get("role"), "metric": metric, "skipped_arms": skipped,
            "rows": [{"key": k, "label": rows[k]["label"], "variants": sorted(rows[k]["variants"])} for k in order],
            "cells": {k: {c: {"value": _mean(x["vals"]), "seeds": sorted(x["seeds"]), "n": x["n"]}
                          for c, x in sorted(acc[k].items())} for k in order}}))
        written += 1
    return written
