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


def _estimate(g: M.Graph, model: str, suite: str, kind: str, engine: str, out_root: str,
              arms: set | None = None) -> dict:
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
    return _estimate_pass(g, model, suite, kind, engine, out_root, None)


def _estimate_pass(g: M.Graph, model: str, suite: str, kind: str, engine: str, out_root: str,
                   arms: set | None) -> dict:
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
                    est = _estimate(g, mo, su, "answers", engine, out_root, need_arms)
                    arrows.append({"id": gen_id, "type": "generate", "model": mo, "suite": su, "seed": k, "tag": tag,
                                   "gpu": 1, "questions": "all", "arms": parse_arms(cfg, arms_text),
                                   "arms_file": spec["arms_file"], "output": model_rel, "unit": unit,
                                   "launcher": s["generate_launcher"], "after": [], "waits_for": [],
                                   "estimate": est, "answers_expected": None})
                    ans["arrow"] = gen_id
                if spec.get("prefill"):
                    item["prefill"] = _prefill_state(g, by_path.get(pre_rel, []), ans, out_root, pre_rel, suite_rel,
                                                     qpre.get(suite_rel), cfg)
                    item["prefill"]["path"] = pre_rel
                    if item["prefill"]["state"] == "plan":
                        src = ans.get("node")
                        inputs = [src] if src else [M.output_id(gen_id, "answers")] if gen_id else []
                        part = M.partition(mo, dataset, split, [k], "all")
                        pid = M.arrow_id("prefill", inputs, {"dir": os.path.basename(pre_rel)}, part)
                        waits = []
                        if ans["state"] in ("running", "queued"):
                            waits.append(ans.get("unit") or "")
                        arrows.append({"id": pid, "type": "prefill", "model": mo, "suite": su, "seed": k, "tag": tag,
                                       "gpu": 1, "questions": "all", "input": suite_rel, "output": pre_rel,
                                       "launcher": s["prefill_launcher"], "after": [gen_id] if gen_id else [],
                                       "waits_for": waits, "estimate": _estimate(g, mo, su, "prefill", engine, out_root)})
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
            why = []
            if n.machine != engine:
                why.append(f"engine {n.machine} (request: {engine})")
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


def _prefill_state(g: M.Graph, nodes: list[M.Node], ans: dict, out_root: str, pre_rel: str, suite_rel: str,
                   queued: dict | None, cfg: dict) -> dict:
    pre = [n for n in nodes if n.kind == "prefill"]
    if ans["state"] == "conflict":
        return {"state": "blocked", "reason": "its answers are a conflict"}
    if pre:
        n = pre[0]
        done, rows, _log = _log_rows(out_root, pre_rel)
        if ans["state"] != "done":
            eng = _engine_of_log(out_root, pre_rel, cfg)
            made = f"made on {eng}" if eng else "made elsewhere?"
            if queued and not _has_parts(out_root, pre_rel):
                return {"state": "queued", "unit": queued["unit"], "card": queued["card"], "node": n.id,
                        "note": f"an earlier attempt ({made}) left no rows; the chain starts fresh"}
            if queued:
                # the rescore resumes from the parquet parts in its output directory, keyed by question, arm and
                # action (not by the answer text), so the chain would keep rows computed from other answers
                return {"state": "conflict", "unit": queued["unit"], "card": queued["card"], "node": n.id,
                        "reason": f"queued in {queued['unit']}, but a prefill output already exists ({made}) and its "
                                  "answers are not on this machine; the rescore would resume from it and keep rows "
                                  "computed from other answers (move it aside before the chain reaches it)"}
            return {"state": "conflict", "node": n.id,
                    "reason": f"prefill output exists ({made}) but its answers are not on this machine; "
                              "the planned prefill would write into it"}
        if n.status == "running":
            return {"state": "running", "node": n.id}
        if n.status == "ok" and done:
            want = ans.get("census_rows")
            have = _parquet_rows(out_root, pre_rel)
            src = "parquet"
            if have is None:
                have, src = rows, "log"
            if have is not None and want is not None and have < want:
                return {"state": "conflict", "node": n.id, "reason": f"{have} rescore rows ({src}), census has {want}",
                        "rows": have, "census_rows": want}
            return {"state": "done", "node": n.id, "rows": have, "rows_source": src if have is not None else None,
                    "census_rows": want}
        if queued:
            return {"state": "queued", "unit": queued["unit"], "card": queued["card"], "node": n.id}
        return {"state": "conflict", "node": n.id, "reason": f"earlier attempt {n.status}: {'; '.join(n.issues) or '-'} "
                                                            "(retry needs the directory moved aside and a reason)"}
    if queued:
        return {"state": "queued", "unit": queued["unit"], "card": queued["card"]}
    return {"state": "plan"}
