"""Dry-run output: a text report for people (what would be planned, what is reused / running / queued / in conflict,
settings card with sources, cards, estimates) and the same as JSON.  Prints only; writes nothing."""
from __future__ import annotations

import json


def _hms(sec) -> str:
    if sec is None:
        return "no measurement"
    sec = int(sec)
    return f"{sec // 3600}h{sec % 3600 // 60:02d}m" if sec >= 3600 else f"{sec // 60}m{sec % 60:02d}s"


def dry_run_text(p: dict) -> str:
    r = p["request"]
    s = p["summary"]
    L: list[str] = []
    L.append(f"DRY RUN  request {r['path']}  sha256 {r['sha256'][:16]}  kind {r['kind']}  written {r['written']}")
    if r["problems"]:
        L.append("REQUEST PROBLEMS (would be refused):")
        L += [f"  - {x}" for x in r["problems"]]
    L.append(f"engine {p['engine']}  dispatch settings sha {str(p['dispatch_sha'])[:12]}")
    L.append(f"items {s['items']}  answers {s['states']['answers']}  prefill {s['states']['prefill']}")
    L.append(f"new arrows: generate {s['generate']}, prefill {s['prefill']}  conflicts {s['conflicts']}  "
             f"GPU time (sum of measured) {_hms(s['gpu_seconds'])}  unmeasured {s['unmeasured']}")
    L.append("")
    L.append("ITEMS  (model suite seed | answers | prefill)")
    for it in p["items"]:
        a, f = it["answers"], it.get("prefill", {})
        def one(x: dict) -> str:
            st = x.get("state", "-")
            extra = (x.get("reason") if st == "conflict" else None) or x.get("unit") or x.get("reason") \
                or (x.get("arrow") or "")[:14]
            if st == "done" and x.get("answers") is not None:            # prefill: rows checked against answers
                extra = f"rows {x['rows']} = answers {x['answers']}, {x.get('how')} [{x['path'].split('/')[0]}]"
            if x.get("note"):
                extra += f" ({x['note']})"
            if x.get("old"):
                extra += " (old: " + "; ".join(f"{o['path'].split('/')[0]} {o['verdict']} {o['made']}"
                                               for o in x["old"]) + ")"
            return f"{st}{' ' + extra if extra else ''}"
        L.append(f"  {it['model']:<12} {it['suite']:<12} {it['tag']:<8} | {one(a):<52} | {one(f)}")
    L.append("")
    L.append("ARROWS TO CREATE")
    for a in p["arrows"]:
        dep = ""
        if a.get("after"):
            dep += f" after {','.join(x[:14] for x in a['after'])}"
        if a.get("waits_for"):
            dep += f" waits for {','.join(a['waits_for'])}"
        arms = f" arms {','.join(sorted(a['arms']))} ({a['arms_file']})" if a["type"] == "generate" else ""
        L.append(f"  {a['id']}  {a['type']:<8} {a['model']} {a['suite']} seed {a['seed']} GPU x{a['gpu']} "
                 f"questions {a['questions']}{arms}")
        L.append(f"      -> {a['output']}   launcher {a['launcher']}"
                 + (f"   unit {a['unit']}" if a.get("unit") else "") + dep)
        L.append(f"      estimate {_hms(a['estimate']['seconds'])}  (source {a['estimate']['source']})")
    L.append("")
    L.append("SETTINGS KEY PER MODEL (LightEval settings hash of finished runs, this engine and dispatch file)")
    for mo, k in p["settings_key"].items():
        it = k["intended"]
        L.append(f"  {mo}: key {k['key']} (from {k['from']})  request runs {k['request_runs']}  "
                 f"consistent within the request {k['consistent']}")
        L.append(f"      all runs {k['all_runs']}  intended: dispatch sha {str(it['dispatch_sha'])[:12]}, "
                 f"max_new_tokens {it['max_new_tokens']}, decode {it['decode']}")
    L.append("")
    L.append("SETTINGS CARD (value  <-  source)")
    for mo, by_suite in p["settings"].items():
        for su, items in by_suite.items():
            L.append(f"  {mo} / {su}")
            for c in items:
                L.append(f"    {c['item']:<15} {c['value']}  <-  {c['source']}")
    L.append("")
    L.append("CARDS (pool)")
    for c in p["cards"]:
        L.append(f"  card {c['card']}: {'free' if c['free'] else 'busy'}  mem {c['mem_mib']}  {'; '.join(c['reasons'])}")
    L.append(f"protected units (never stopped, their cards are busy): {', '.join(p['protected']) or '-'}")
    if p["host_errors"]:
        L.append("host read errors: " + "; ".join(p["host_errors"]))
    L.append("")
    L.append("Nothing was written, submitted or started.")
    return "\n".join(L) + "\n"


def prefill_check_text(rows: list[dict]) -> str:
    """one line per prefill directory: verdict and counts (rows of the prefill, answers of the run)"""
    L = ["PREFILL ROWS vs ANSWERS  (model suite seed | base | verdict | rows answers matched mismatched extra missing "
         "tie | made | example)"]
    for r in rows:
        ex = (r["examples"] or [""])[0]
        L.append(f"  {r['model']:<12} {r['suite']:<12} {r['tag']:<8} | {r['base']} | {r['verdict']:<10} | "
                 f"{r['rows']} {r['answers']} {r['matched']} {r['mismatched']} {r['extra']} {r['missing']} "
                 f"{r['tie_tolerated']} | {r['made'] or '?'} | {ex}")
    from collections import Counter
    c = Counter(r["verdict"] for r in rows)
    L.append(f"directories {len(rows)}: " + ", ".join(f"{k} {v}" for k, v in sorted(c.items())))
    L.append("Read only: nothing was written, moved or started.")
    return "\n".join(L) + "\n"


def dry_run_json(p: dict) -> str:
    return json.dumps(p, ensure_ascii=False, indent=1, sort_keys=True, default=str)
