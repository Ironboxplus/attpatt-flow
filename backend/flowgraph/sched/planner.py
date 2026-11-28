"""Planner, kind `generate` (old design 2.3 / 2.5): for every (model, suite, seed) of the request, find the answers
and (if asked) their prefill in the adopted graph, the running units and the hand chains' queues; plan a `generate`
arrow for answers nobody has or is making, a `prefill` arrow for prefills nobody has or is making.

States of one item (answers, prefill):
  done      adopted, checked (census present; same engine and dispatch settings; arms cover the request; prefill log
            ends in done with rows for every census row when both counts are known)
  running   a unit / process is writing it now
  queued    an active hand chain lists it (not planned again: no double submit)
  plan      a new arrow
  conflict  something is at the output path that cannot be reused (other engine / dispatch settings / arms, a stale
            partial directory, a prefill made from answers that are not on this machine): reported, never overwritten;
            needs a decision (move aside, or a request that names it)
  blocked   its input is a conflict

Arrow ids follow the inventory's fingerprints (model.arrow_id over type, inputs, params, partition), so the plan's
id for a run equals the adopted id once that run exists with the same settings."""
from __future__ import annotations

import glob
import os
import re
from collections import Counter

from flowgraph import model as M
from flowgraph.sched import hosts, request as R, settings as S

_ROWS = re.compile(r"(\d+) rows written")


def _arms_text(cfg: dict, spec: dict) -> str:
    root = R.attpatt_root(cfg) or ""
    with open(os.path.join(root, spec["arms_file"]), encoding="utf-8") as f:
        return f.read().strip()


def parse_arms(cfg: dict, text: str) -> dict:
    """the same arms parser the inventory uses (AttPatt's fingerprint.parse_arms, or its fallback)"""
    from flowgraph import attpatt
    ad = attpatt.load(R.attpatt_root(cfg), cfg.get("test_names"))
    return ad.parse_arms(text)


def _suite_info(cfg: dict, suite: str) -> tuple[str | None, str | None]:
    s = (cfg.get("suites") or {}).get(suite) or {}
    return s.get("dataset"), s.get("split")


def generate_arrow_id(g: M.Graph | None, model: str, suite: str, seed: int, req: R.Request, settings_key: str | None,
                      cfg: dict) -> str:
    dataset, split = _suite_info(cfg, suite)
    part = M.partition(model, dataset, split, [seed], "all")
    q = M.qset_id(M.partition(model, dataset, split, [], "all"))
    arms = parse_arms(cfg, _arms_text(cfg, req.spec))
    params = {"arms": arms, "seeds": [seed], "settings": settings_key, "tag": R.tag_of(req.spec, seed)}
    return M.arrow_id("generate", [q], params, part)


def _log_rows(out_root: str, prefill_rel: str) -> tuple[bool, int | None, str | None]:
    """(log ends in done, last 'N rows written', log path) of a prefill directory"""
    d = os.path.join(out_root, prefill_rel)
    logs = sorted(f for f in os.listdir(d) if re.match(r"log_.+_\d+\.txt$", f)) if os.path.isdir(d) else []
    if not logs:
        return False, None, None
    p = os.path.join(d, logs[0])
    with open(p, "rb") as f:
        text = f.read().decode("utf-8", "replace")
    tail = text.strip().splitlines()
    rows = None
    for m in _ROWS.finditer(text):
        rows = int(m.group(1))
    return bool(tail) and tail[-1].strip() == "done", rows, p


def _parts_after(out_root: str, prefill_rel: str, since: float) -> bool:
    """the directory's rescore parts were all written after `since` (none before)"""
    parts = glob.glob(os.path.join(out_root, prefill_rel, "*", "rescore_*.parquet"))
    return bool(parts) and min(os.path.getmtime(p) for p in parts) >= since


def _has_parts(out_root: str, prefill_rel: str) -> bool:
    """any rescore parquet part in the prefill output (what a resumed rescore would keep)"""
    return bool(glob.glob(os.path.join(out_root, prefill_rel, "*", "rescore_*.parquet")))


def _parquet_rows(out_root: str, prefill_rel: str) -> int | None:
    """rows in the rescore parquet files (footers only), None when pyarrow is missing or a file is unreadable.
    The log's 'N rows written' is not enough: a resumed prefill logs '0 rows written' with every row present."""
    try:
        import pyarrow.parquet as pq  # type: ignore
    except ImportError:
        return None
    d = os.path.join(out_root, prefill_rel)
    total, seen = 0, False
    for sub in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        sd = os.path.join(d, sub)
        if not os.path.isdir(sd):
            continue
        for f in sorted(os.listdir(sd)):
            if f.startswith("rescore_") and f.endswith(".parquet"):
                try:
                    total += pq.ParquetFile(os.path.join(sd, f)).metadata.num_rows
                    seen = True
                except Exception:                               # noqa: BLE001 (unreadable = unknown)
                    return None
    return total if seen else None


def _engine_of_log(out_root: str, prefill_rel: str, cfg: dict) -> str | None:
    """the machine whose venv / scratch prefix appears in the prefill log (config machines: prefix -> machine);
    another machine's prefix wins over this one's"""
    d = os.path.join(out_root, prefill_rel)
    logs = sorted(f for f in os.listdir(d) if re.match(r"log_.+_\d+\.txt$", f)) if os.path.isdir(d) else []
    if not logs:
        return None
    with open(os.path.join(d, logs[0]), "rb") as f:
        head = f.read(200_000).decode("utf-8", "replace")
    this = (cfg.get("scheduler") or {}).get("machine")
    found = [m for pre, m in sorted((cfg.get("machines") or {}).items(), key=lambda x: -len(x[0])) if pre in head]
    other = [m for m in found if m != this]
    return other[0] if other else (found[0] if found else None)


def _dispatch_sha(out_root: str, run_suite_rel: str) -> str | None:
    p = os.path.join(out_root, run_suite_rel, "dispatch_env.txt")
    return S.env_sha(p) if os.path.isfile(p) else None


def _estimate(g: M.Graph, model: str, suite: str, kind: str, engine: str, out_root: str, cfg: dict | None = None,
              arms: set | None = None, target: str | None = None) -> dict:
    """measured wall time of the latest finished run of the same model and suite on this machine; runs with the same
    arms first (a run with more arms takes longer), any arms only when none has the same"""
    if arms is not None:
        same = _estimate_pass(g, model, suite, kind, engine, out_root, arms)
        if same["seconds"] is not None:
            return same
        other = _estimate_pass(g, model, suite, kind, engine, out_root, None)
        if other["seconds"] is not None:
            other["source"] += " [other arms]"
        return other
    same = _estimate_pass(g, model, suite, kind, engine, out_root, None, cfg)
    if kind == "prefill" and same["seconds"] is None and target:
        return _rate_estimate(g, model, suite, engine, out_root, cfg or {}, target) or same
    return same


_TOKS = re.compile(r"(\d+) tok/s; (\d+) rows written")


def _census_tokens(out_root: str, model_rel: str, cut: int) -> int | None:
    """tokens a prefill of these answers scores: per answer the prompt (census n_in) + the answer up to the cut"""
    try:
        import pyarrow.parquet as pq  # type: ignore
        t = pq.read_table(os.path.join(out_root, model_rel, "census.parquet"), columns=["n_in", "n_out"]).to_pydict()
    except Exception:                                   # noqa: BLE001 (missing / unreadable = unknown)
        return None
    return sum(int(i) + min(int(o), cut) for i, o in zip(t["n_in"], t["n_out"]))


def _rate_estimate(g: M.Graph, model: str, suite: str, engine: str, out_root: str, cfg: dict,
                   target: str) -> dict | None:
    """tokens to score / the measured speed (log 'tok/s') of the model's latest single-pass prefill on this engine
    (any suite), plus that run's start-up time (its wall time minus its own tokens / speed).  Tokens from the target
    run's census, else from the latest finished run of the same model and suite on this engine."""
    cut = int((cfg.get("scheduler") or {}).get("prefix_tokens", 128))
    targets = [target] + [n.paths[0] for n in sorted(g.nodes.values(), key=lambda n: n.updated or "", reverse=True)
                          if n.kind == "answers" and n.status == "ok" and n.machine == engine and n.paths
                          and n.partition.get("model") == model and f"/{suite}/" in f"/{n.paths[0]}/"]
    tokens, t_from = None, None
    for t in targets:
        tokens = _census_tokens(out_root, t, cut)
        if tokens is not None:
            t_from = t
            break
    if tokens is None:
        return None
    best = None
    for n in g.nodes.values():
        if n.kind != "prefill" or n.status != "ok" or not n.paths or n.partition.get("model") != model:
            continue
        p = n.paths[0].replace("\\", "/")
        if not _single_pass(n, out_root, p, engine, cfg):
            continue
        _d, _w, log = _log_rows(out_root, p)
        with open(log, "rb") as f:
            m = list(_TOKS.finditer(f.read().decode("utf-8", "replace")))
        wall, _how = _prefill_seconds(out_root, p)
        src_tokens = _census_tokens(out_root, f"{os.path.basename(p).replace('__', '/')}/{model}", cut)
        if not m or wall is None or src_tokens is None:
            continue
        if best is None or (n.updated or "") > (best[0].updated or ""):
            best = (n, int(m[-1].group(1)), wall, src_tokens)
    if best is None:
        return None
    n, rate, wall, src_tokens = best
    start = max(0.0, wall - src_tokens / rate)
    return {"seconds": round(tokens / rate + start),
            "source": f"{tokens} tokens ({t_from} census, answers cut at {cut}) / {rate} tok/s + {start:.0f} s start-up "
                      f"({n.paths[0]}, single pass)"}


def _single_pass(n: M.Node, out_root: str, p: str, engine: str, cfg: dict | None) -> bool:
    """a prefill whose log names this engine (a log without a known prefix may come from another machine with the
    same layout) and that scored every row it holds in one run (not a resume over older rows)"""
    if _engine_of_log(out_root, p, cfg or {}) != engine:
        return False
    _done, written, _log = _log_rows(out_root, p)
    have = (n.metrics.get("prefill_check") or {}).get("rows")
    if have is None:
        have = _parquet_rows(out_root, p)
    return written is not None and (have is None or written >= have)


def _estimate_pass(g: M.Graph, model: str, suite: str, kind: str, engine: str, out_root: str,
                   arms: set | None, cfg: dict | None = None) -> dict:
    """prefill: only directories whose log names this engine (or none) and that scored every row in one pass (a
    resumed run that kept earlier rows logs fewer rows written than it holds and measures only the engine start)"""
    best = None
    for n in g.nodes.values():
        if n.kind != kind or n.status != "ok" or n.machine != engine or not n.paths:
            continue
        if arms is not None and set(n.arms) != arms:
            continue
        p = n.paths[0].replace("\\", "/")
        in_suite = f"/{suite}/" in f"/{p}/" or p.endswith(f"__{suite}")
        if n.partition.get("model") != model or not in_suite:
            continue
        how = "pilot.log of the run"
        if kind == "answers":
            sec = n.metrics.get("wall_seconds")
        else:
            if not _single_pass(n, out_root, p, engine, cfg):
                continue
            sec, how = _prefill_seconds(out_root, p)
        if sec is None:
            continue
        if best is None or (n.updated or "") > (best[1].updated or ""):
            best = (sec, n, how)
    if best is None:
        return {"seconds": None, "source": "no measurement"}
    return {"seconds": round(best[0]), "source": f"{best[1].paths[0]} ({best[2]})"}


_LOG_T = re.compile(r"\b(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)\b")


def _prefill_seconds(out_root: str, prefill_rel: str) -> tuple[float | None, str]:
    """first engine-log time stamp (MM-DD hh:mm:ss, year of the log's mtime) to the log's last write"""
    import calendar
    import time as _t
    d = os.path.join(out_root, prefill_rel)
    logs = sorted(f for f in os.listdir(d) if re.match(r"log_.+_\d+\.txt$", f)) if os.path.isdir(d) else []
    if not logs:
        return None, ""
    p = os.path.join(d, logs[0])
    end = os.path.getmtime(p)
    with open(p, "rb") as f:
        head = f.read(200_000).decode("utf-8", "replace")
    m = _LOG_T.search(head)
    if not m:
        return None, ""
    year = _t.gmtime(end).tm_year
    start = calendar.timegm((year, int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)),
                             int(m.group(5)), 0, 0, 0))
    if start > end:                                   # the log began last year
        start = calendar.timegm((year - 1,) + _t.gmtime(start)[1:6] + (0, 0, 0))
    return max(0.0, end - start), "first log time stamp to the log's last write"


def _runs(req: R.Request, cfg: dict):
    s, spec = cfg["scheduler"], req.spec
    for mo in spec["models"]:
        for su in spec["suites"]:
            for k in spec["seeds"]:
                tag = R.tag_of(spec, k)
                yield mo, su, k, tag, f"{s['generate_root']}/{mo}_{tag}/{su}"


def prefill_bases(cfg: dict) -> list[str]:
    """output base first, then the adopted (read-only) old bases"""
    s = cfg["scheduler"]
    return [s["prefill_root"]] + [b for b in (s.get("prefill_roots_adopt") or []) if b != s["prefill_root"]]


def prefill_rels(req: R.Request, cfg: dict) -> set[str]:
    """every prefill directory the request's runs may have (each base): the inventory checks these rows"""
    return {f"{b}/{suite_rel.replace('/', '__')}" for *_, suite_rel in _runs(req, cfg) for b in prefill_bases(cfg)}


def check_request(req: R.Request, cfg: dict, out_root: str) -> list[dict]:
    """the validator on every existing prefill directory of the request's runs, in every base (read only)"""
    from flowgraph import prefill_check
    out = []
    for mo, su, k, tag, suite_rel in _runs(req, cfg):
        for b in prefill_bases(cfg):
            rel = f"{b}/{suite_rel.replace('/', '__')}"
            d = os.path.join(out_root, rel)
            if not os.path.isdir(d):
                continue
            r = prefill_check.check(d, os.path.join(out_root, suite_rel, mo))
            done, written, _log = _log_rows(out_root, rel)
            out.append({"model": mo, "suite": su, "seed": k, "tag": tag, "base": b, "path": rel,
                        "made": _engine_of_log(out_root, rel, cfg), "log_done": done, "rows_written_log": written,
                        **{x: r[x] for x in ("verdict", "rows", "answers", "matched", "tie_tolerated", "mismatched",
                                             "extra", "missing", "duplicate_answers", "cut", "runs_in_rows",
                                             "examples", "reason")}})
    return out


def plan_generate(req: R.Request, g: M.Graph, host: hosts.HostView, cfg: dict, out_root: str) -> dict:
    s = cfg["scheduler"]
    engine = s["machine"]
    spec = req.spec
    arms_text = _arms_text(cfg, spec)
    need_arms = set(parse_arms(cfg, arms_text))
    want_sha = S.env_sha(os.path.join(R.attpatt_root(cfg) or "", s["dispatch_env"]))
    queue = hosts.hand_queue(host, out_root, cfg)
    qgen = {(j["model"], j["suite"], j["tag"]): j for j in queue["generate"]}
    qpre = {j["run"]: j for j in queue["prefill"]}
    active = hosts.running_units(host)
    by_path: dict[str, list[M.Node]] = {}
    for n in g.nodes.values():
        for p in n.paths:
            by_path.setdefault(p.replace("\\", "/"), []).append(n)

    # reference settings key per model: the one the request's own finished runs carry (else the one most finished
    # runs of this engine and dispatch file carry); differences are reported, the plan never mixes silently
    gen_of = {o: a for a in g.arrows.values() if a.type == "generate" for o in a.outputs}
    mine = {f"{s['generate_root']}/{mo}_{R.tag_of(spec, k)}/{su}/{mo}"
            for mo in spec["models"] for su in spec["suites"] for k in spec["seeds"]}
    keys: dict[str, Counter] = {}
    own: dict[str, Counter] = {}
    for n in g.nodes.values():
        if n.kind == "answers" and n.status == "ok" and n.machine == engine and n.paths:
            mo = n.partition.get("model")
            a = gen_of.get(n.id)
            if a and a.params.get("settings"):
                suite_rel = n.paths[0].rsplit("/", 1)[0]
                if _dispatch_sha(out_root, suite_rel) == want_sha:
                    keys.setdefault(mo, Counter())[a.params["settings"]] += 1
                    if n.paths[0].replace("\\", "/") in mine:
                        own.setdefault(mo, Counter())[a.params["settings"]] += 1
    settings_key = {}
    for mo in spec["models"]:
        c, o = keys.get(mo) or Counter(), own.get(mo) or Counter()
        top = (o or c).most_common()
        settings_key[mo] = {"key": top[0][0] if top else None, "request_runs": dict(o), "all_runs": dict(c),
                            "consistent": len(o) <= 1, "from": "request runs" if o else "all runs",
                            "intended": S.intended(mo, cfg)}

    items, arrows = [], []
    for mo in spec["models"]:
        for su in spec["suites"]:
            dataset, split = _suite_info(cfg, su)
            for k in spec["seeds"]:
                tag = R.tag_of(spec, k)
                suite_rel = f"{s['generate_root']}/{mo}_{tag}/{su}"
                model_rel = f"{suite_rel}/{mo}"
                pre_rel = f"{s['prefill_root']}/{suite_rel.replace('/', '__')}"
                unit = f"attpatt-sample-{mo}-{su}-{tag}"
                ans = _answers_state(g, by_path.get(model_rel, []), need_arms, engine, want_sha, out_root, suite_rel,
                                     active, unit, qgen.get((mo, su, tag)))
                ans["path"] = model_rel
                item = {"model": mo, "suite": su, "dataset": dataset, "split": split, "seed": k, "tag": tag,
                        "answers": ans}
                gen_id = None
                if ans["state"] == "plan":
                    gen_id = generate_arrow_id(g, mo, su, k, req, settings_key[mo]["key"], cfg)
                    est = _estimate(g, mo, su, "answers", engine, out_root, arms=need_arms)
                    arrows.append({"id": gen_id, "type": "generate", "model": mo, "suite": su, "seed": k, "tag": tag,
                                   "gpu": 1, "questions": "all", "arms": parse_arms(cfg, arms_text),
                                   "arms_file": spec["arms_file"], "output": model_rel, "unit": unit,
                                   "launcher": s["generate_launcher"], "after": [], "waits_for": [],
                                   "estimate": est, "answers_expected": None})
                    ans["arrow"] = gen_id
                if spec.get("prefill"):
                    item["prefill"] = _prefill_state(by_path, ans, out_root, os.path.basename(pre_rel),
                                                     s["prefill_root"], list(s.get("prefill_roots_adopt") or []),
                                                     qpre.get(suite_rel), cfg)
                    item["prefill"].setdefault("path", pre_rel)
                    if item["prefill"]["state"] == "plan":
                        src = ans.get("node")
                        inputs = [src] if src else [M.output_id(gen_id, "answers")] if gen_id else []
                        part = M.partition(mo, dataset, split, [k], "all")
                        pid = M.arrow_id("prefill", inputs, {"dir": os.path.basename(pre_rel),
                                                             "base": s["prefill_root"]}, part)
                        waits = []
                        if ans["state"] in ("running", "queued"):
                            waits.append(ans.get("unit") or "")
                        arrows.append({"id": pid, "type": "prefill", "model": mo, "suite": su, "seed": k, "tag": tag,
                                       "gpu": 1, "questions": "all", "input": suite_rel, "output": pre_rel,
                                       "launcher": s["prefill_launcher"], "after": [gen_id] if gen_id else [],
                                       "waits_for": waits, "estimate": _estimate(g, mo, su, "prefill", engine, out_root, cfg=cfg, target=model_rel)})
                        item["prefill"]["arrow"] = pid
                items.append(item)
    cards = hosts.card_status(host, cfg)
    summary = {
        "items": len(items),
        "generate": sum(a["type"] == "generate" for a in arrows),
        "prefill": sum(a["type"] == "prefill" for a in arrows),
        "conflicts": sum(i["answers"]["state"] == "conflict" for i in items)
        + sum(i.get("prefill", {}).get("state") == "conflict" for i in items),
        "states": {
            "answers": dict(Counter(i["answers"]["state"] for i in items)),
            "prefill": dict(Counter(i.get("prefill", {}).get("state", "-") for i in items)),
        },
        "free_cards": [c["card"] for c in cards if c["free"]],
        "gpu_seconds": sum(a["estimate"]["seconds"] or 0 for a in arrows),
        "unmeasured": sum(a["estimate"]["seconds"] is None for a in arrows),
    }
    cards_by_model = {mo: {su: S.card(mo, su, cfg) for su in spec["suites"]} for mo in spec["models"]}
    return {"request": R.as_dict(req), "items": items, "arrows": arrows, "cards": cards,
            "protected": hosts.protected(host, cfg), "queue": queue, "settings_key": settings_key,
            "settings": cards_by_model, "summary": summary, "host_errors": list(host.errors),
            "engine": engine, "dispatch_sha": want_sha}


def _answers_state(g: M.Graph, nodes: list[M.Node], need_arms: set, engine: str, want_sha: str | None,
                   out_root: str, suite_rel: str, active: dict, unit: str, queued: dict | None) -> dict:
    here = [n for n in nodes if n.kind == "answers" and n.status != "foreign"]
    if unit in active:
        return {"state": "running", "unit": unit, "node": here[0].id if here else None}
    if here:
        n = here[0]
        if n.status == "running":
            return {"state": "running", "unit": unit, "node": n.id}
        if n.status in ("ok", "legacy"):
            if n.machine != engine:
                # runs of another engine are reused only when the request names that engine (old design
                # dataflow_scheduler_20261128.md 2.3 "engines"); kept as they are, never planned over automatically
                return {"state": "foreign", "node": n.id,
                        "reason": f"engine {n.machine} (request: {engine}): kept, not reused; a rerun needs a decision"}
            why = []
            sha = _dispatch_sha(out_root, suite_rel)
            if sha != want_sha:
                why.append("dispatch settings differ from the request's dispatch file")
            if not need_arms <= set(n.arms):
                why.append(f"arms {sorted(n.arms)} do not cover {sorted(need_arms)}")
            if n.status == "legacy":
                why.append("legacy run (settings cannot be read back)")
            if why:
                return {"state": "conflict", "node": n.id, "reason": "; ".join(why)}
            return {"state": "done", "node": n.id, "census_rows": n.metrics.get("census_rows")}
        if queued:
            return {"state": "queued", "unit": queued["unit"], "card": queued["card"], "node": n.id}
        return {"state": "conflict", "node": n.id,
                "reason": "partial directory (no census, nothing running): move aside before a new run"}
    if queued:
        return {"state": "queued", "unit": queued["unit"], "card": queued["card"], "node": None}
    return {"state": "plan", "node": None}


def _prefill_state(by_path: dict, ans: dict, out_root: str, name: str, new_base: str, old_bases: list[str],
                   queued: dict | None, cfg: dict) -> dict:
    """the prefill of one run.  "done" only when an existing prefill's rows match the run's answers (inventory
    check_prefill, flowgraph.prefill_check).  Order: a hand chain that names the run (it writes into its own base);
    the output base (scheduler.prefill_root: never written over, an earlier attempt there needs a decision); the
    adopted old bases (scheduler.prefill_roots_adopt: read only, a matching prefill there is reused); else a new
    prefill into the output base."""
    if ans["state"] == "foreign":
        return {"state": "blocked", "reason": "its answers are foreign (another engine): not reused, no prefill planned"}
    if ans["state"] == "conflict":
        return {"state": "blocked", "reason": "its answers are a conflict"}

    def node(rel):
        return next((n for n in by_path.get(rel, []) if n.kind == "prefill"), None)

    def made(rel):
        eng = _engine_of_log(out_root, rel, cfg)
        return f"made on {eng}" if eng else "made elsewhere?"

    def done(rel, n, how):
        c = n.metrics["prefill_check"]
        return {"state": "done", "node": n.id, "path": rel, "rows": c["rows"], "answers": c["answers"],
                "check": c, "how": how}

    def unchecked(n):
        return n.status in ("ok", "partial") and "prefill_check" not in n.metrics

    def written_by(rel, since):
        """every rescore part of the directory is newer than the chain's start: the chain's own work in progress"""
        return since is not None and _parts_after(out_root, rel, since)

    def matches(n):
        c = n.metrics.get("prefill_check") or {}
        return ans["state"] == "done" and n.status == "ok" and c.get("verdict") == "match"

    def info(rel, n):
        c = n.metrics.get("prefill_check") or {}
        return {"path": rel, "status": n.status, "verdict": c.get("verdict", "unchecked"),
                "reason": c.get("reason") or "; ".join(n.issues), "made": made(rel),
                "counts": {k: c.get(k) for k in ("rows", "answers", "matched", "mismatched", "extra", "missing")}}

    new_rel = f"{new_base}/{name}"
    olds = [(f"{b}/{name}", node(f"{b}/{name}")) for b in old_bases if b != new_base]
    olds = [(r, n) for r, n in olds if n is not None]
    old_info = [info(r, n) for r, n in olds]
    if queued:
        t_rel = f"{queued.get('base') or new_base}/{name}"
        tn = node(t_rel)
        q = {"unit": queued["unit"], "card": queued["card"], "path": t_rel}
        if tn is None:
            return {"state": "queued", **q, "old": old_info}
        if tn.status == "running":
            return {"state": "running", "node": tn.id, **q}
        if not _has_parts(out_root, t_rel):
            return {"state": "queued", **q, "node": tn.id,
                    "note": f"an earlier attempt ({made(t_rel)}) left no rows; the chain starts fresh"}
        if unchecked(tn):
            return {"state": "unchecked", "node": tn.id, **q, "reason": "rows not checked against the answers"}
        if matches(tn):
            return done(t_rel, tn, "rows match the answers")
        if written_by(t_rel, queued.get("since")):
            return {"state": "running", "node": tn.id, **q,
                    "note": "half-written by the chain (its rows are newer than the chain's start)"}
        # the rescore resumes from the parquet parts in its output directory, keyed by question, arm and action (not
        # by the answer text), so the chain would keep rows computed from other answers
        why = info(t_rel, tn)
        return {"state": "conflict", **q, "node": tn.id,
                "reason": f"queued in {queued['unit']}, but its output already holds rows ({made(t_rel)}; "
                          f"{why['verdict']}: {why['reason']}); the rescore would resume from it and keep rows "
                          "computed from other answers"}
    nn = node(new_rel)
    if nn is not None:
        if nn.status == "running":
            return {"state": "running", "node": nn.id, "path": new_rel}
        if unchecked(nn):
            return {"state": "unchecked", "node": nn.id, "path": new_rel, "reason": "rows not checked against the answers"}
        if matches(nn):
            return done(new_rel, nn, "rows match the answers")
        why = info(new_rel, nn)
        if ans["state"] != "done":
            return {"state": "conflict", "node": nn.id, "path": new_rel,
                    "reason": f"prefill output exists in the output base ({made(new_rel)}) but its answers are not on "
                              "this machine; the planned prefill would write into it"}
        return {"state": "conflict", "node": nn.id, "path": new_rel,
                "reason": f"earlier attempt in the output base: {nn.status}, {why['verdict']}: {why['reason']} "
                          "(retry needs the directory moved aside and a reason)"}
    for rel, n in olds:
        if n.status == "running":
            return {"state": "running", "node": n.id, "path": rel}
    if ans["state"] == "done":
        for rel, n in olds:
            if unchecked(n):
                return {"state": "unchecked", "node": n.id, "path": rel, "reason": "rows not checked against the answers"}
            if matches(n):
                return done(rel, n, "adopted: rows match the answers")
    return {"state": "plan", "path": new_rel, "old": old_info}
