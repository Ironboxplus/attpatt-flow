"""Validator: do a prefill's rescore rows describe the answers of the run they are named after?

A prefill (prefix rescore) row is keyed by (key, arm, action) and carries n_out (answer tokens scored, the answer cut
to the first PREFIX_TOKENS), rank (rank of each scored answer token) and top_ids (the top-k ids at each scored
position, flattened n_out x k).  The scored token itself is not stored, but rank and top_ids pin it down: the answer
token at position i is among the top-k ids exactly when its rank is <= k.  So every position of every row can be
checked against the run's own answer tokens (LightEval details: model_response.output_tokens), plus the length:
n_out == min(len(answer), cut), cut = the largest n_out of the directory.

The rescore resumes from the parts already in its output directory by (key, arm, action), not by answer text
(AttPatt tmp/irl/answer_rescore.py, the `done` set before scoring), so a directory first filled from other answers keeps
those rows: this check is what tells them apart.  Keys are computed like the rescore's own collect(): sha1 of the b0
prompt text of the same document within one shard directory (tmp/irl/answer_rescore.py collect()).

Verdicts: match (every row agrees and every answer has a row), partial (every row agrees, some answers have no row),
mismatch (a row disagrees with the answer of its (key, arm), or a row has a (key, arm) the run does not have:
"rows from other answers"), no_answers (the run's answers are not here), unknown (pyarrow missing / unreadable files).
A single disagreeing position in a row is tolerated and counted (rank ties at the top-k boundary).
Read only."""
from __future__ import annotations

import glob
import hashlib
import os

TIE_TOLERANCE = 1          # disagreeing positions tolerated per row (rank ties at the top-k boundary)


def _split_task(name: str) -> tuple[str, str]:
    """task name -> (dataset, arm), same rule as AttPatt tmp/irl/arms_census.split_task"""
    base, arm = str(name).split("|")[0].rsplit("__", 1)
    return base, arm


def _read(path: str, columns: list[str]) -> list[dict]:
    import pyarrow.parquet as pq  # type: ignore
    try:
        return pq.read_table(path, columns=columns).to_pylist()
    except Exception:                                   # noqa: BLE001 (nested paths unsupported: read the parents)
        parents = sorted({c.split(".")[0] for c in columns})
        return pq.read_table(path, columns=parents).to_pylist()


def run_answers(answers_dir: str) -> tuple[dict, list[str]]:
    """{(key, arm): [answer token lists]} from the run's LightEval details (every shard directory under gen/), and the
    shard directory names.  More than one list = the same (key, arm) answered twice (two details folders)."""
    out: dict[tuple, list[list[int]]] = {}
    shards = []
    for d in sorted(glob.glob(os.path.join(answers_dir, "gen", "*"))):
        if not os.path.isdir(d):
            continue
        files = sorted(glob.glob(os.path.join(d, "**", "details_*.parquet"), recursive=True))
        if files:
            shards.append(os.path.basename(d.rstrip("/\\")))
        recs, b0 = [], {}
        for f in files:
            for r in _read(f, ["doc.task_name", "doc.id", "model_response.input", "model_response.output_tokens"]):
                # nested column selection gives the leaves (pyarrow >= 13 flattens them); a full read gives structs
                doc_s, resp = r.get("doc") or r, r.get("model_response") or r
                base, arm = _split_task(doc_s["task_name"])
                toks = resp.get("output_tokens") or []
                ans = [int(t) for t in toks[0]] if len(toks) else []
                doc = str(doc_s["id"])
                recs.append((base, doc, arm, ans))
                if arm == "b0":
                    b0[(base, doc)] = resp.get("input") or ""
        for base, doc, arm, ans in recs:
            t = b0.get((base, doc))
            if t is None:
                continue                                # the rescore refuses such a run; nothing to compare with
            key = hashlib.sha1(t.encode()).hexdigest()
            out.setdefault((key, arm), []).append(ans)
    return out, shards


def _row_bad(row: dict, ans: list[int], cut: int) -> int | None:
    """disagreeing positions of one row against one answer; None = the length or the layout disagrees"""
    n = int(row["n_out"])
    if n != min(len(ans), cut):
        return None
    rank, top = row.get("rank") or [], row.get("top_ids") or []
    if n == 0:
        return 0
    if len(rank) != n or len(top) % n:
        return None
    k = len(top) // n
    bad = 0
    for i in range(n):
        inside = ans[i] in top[i * k:(i + 1) * k]
        if inside != (rank[i] <= k):
            bad += 1
    return bad


def check(prefill_dir: str, answers_dir: str, examples: int = 3) -> dict:
    """compare every rescore row under prefill_dir/<job>/rescore_*.parquet with the answers in answers_dir"""
    res = {"verdict": "unknown", "rows": 0, "answers": 0, "matched": 0, "tie_tolerated": 0, "mismatched": 0,
           "extra": 0, "missing": 0, "duplicate_answers": 0, "positions": 0, "cut": None, "runs_in_rows": [],
           "shards": [], "examples": [], "reason": ""}
    try:
        import pyarrow.parquet  # type: ignore  # noqa: F401
    except ImportError:
        res["reason"] = "pyarrow missing"
        return res
    files = sorted(glob.glob(os.path.join(prefill_dir, "*", "rescore_*.parquet")))
    try:
        answers, shards = run_answers(answers_dir) if os.path.isdir(answers_dir) else ({}, [])
    except Exception as e:                              # noqa: BLE001 (unreadable = unknown)
        res["reason"] = f"answers unreadable: {type(e).__name__}: {str(e)[:200]}"
        return res
    res["answers"], res["shards"] = len(answers), shards
    res["duplicate_answers"] = sum(len(v) > 1 for v in answers.values())
    try:
        rows = [r for f in files for r in _read(f, ["key", "arm", "run", "n_out", "rank", "top_ids"])]
    except Exception as e:                              # noqa: BLE001 (unreadable = unknown)
        rows = None
        res["reason"] = f"rows unreadable: {type(e).__name__}: {str(e)[:200]}"
    if not answers:
        res["verdict"] = "no_answers"
        res["rows"] = len(rows) if rows is not None else None
        res["reason"] = "the run's answers are not here: rows cannot belong to them"
        return res
    if rows is None:
        return res
    res["rows"] = len(rows)
    res["runs_in_rows"] = sorted({str(r.get("run")) for r in rows})
    cut = max((int(r["n_out"]) for r in rows), default=0)
    res["cut"] = cut
    seen = set()
    for r in rows:
        ka = (r["key"], r["arm"])
        cands = answers.get(ka)
        if cands is None:
            res["extra"] += 1
            if len(res["examples"]) < examples:
                res["examples"].append(f"{r['key'][:12]} {r['arm']}: not an answer of this run")
            continue
        seen.add(ka)
        best = None
        for ans in cands:
            b = _row_bad(r, ans, cut)
            if b is not None and (best is None or b < best):
                best = b
        res["positions"] += int(r["n_out"])
        if best is not None and best <= TIE_TOLERANCE:
            res["matched"] += 1
            res["tie_tolerated"] += best > 0
        else:
            res["mismatched"] += 1
            if len(res["examples"]) < examples:
                a0 = cands[0]
                why = (f"n_out {r['n_out']} vs answer length {len(a0)} (cut {cut})" if best is None
                       else f"{best} of {r['n_out']} positions disagree")
                res["examples"].append(f"{r['key'][:12]} {r['arm']}: {why}")
    res["missing"] = len(set(answers) - seen)
    if res["mismatched"] or res["extra"]:
        res["verdict"] = "mismatch"
        res["reason"] = (f"rows from other answers: {res['mismatched']} rows disagree with the run's answers, "
                         f"{res['extra']} rows for (key, arm) pairs the run does not have")
    elif res["missing"]:
        res["verdict"] = "partial"
        res["reason"] = f"{res['missing']} of {res['answers']} answers have no row"
    else:
        res["verdict"] = "match"
    return res
