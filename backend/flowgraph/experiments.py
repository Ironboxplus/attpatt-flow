"""Experiments: one card = one experiment, across every model x dataset x seed it ran on.

Experiment key of a node (everything except reports and notes): its kind plus its first path with the node's own
partition values replaced by placeholders, read from the partition (filled at inventory time), not guessed:
  {M}     the node's model name or one of its aliases in the config (`models`), longest first, matched as a whole
          name (not followed or preceded by a letter or digit: "mx3" never matches inside "mx35");
  {D}     a suite of the node's dataset (`suites`) or the dataset name itself, longest first, same matching;
  {seed}  each of the node's seeds (partition.seeds), as a whole number (not inside a longer run of digits), the
          rightmost occurrence in each path segment ("p2s2" -> "p2s{seed}", the recipe number stays).
Nodes with the same key are one experiment.  Question sets (no path) are keyed by split and question range; other
nodes without a path are keyed by their label and say so in their issues.  Reports and notes are not experiments:
they are attached to the experiments that share their run root (first path component) or a journal entry.

Experiment edges: the arrows between members, aggregated per (source experiment, target experiment), with a Chinese
verb per arrow type and the number of arrows ("预填充 ×61").  Summaries are per cell (model x dataset), never across
datasets."""
from __future__ import annotations

import collections
import json
import re

from . import labels
from . import signature as SG
from . import steps as ST
from . import model as M

STAGE = {"qset": 0, "answers": 1, "prefill": 2, "ptail": 2, "screen": 3, "router": 3, "probe": 3, "routing": 4,
         "read": 5, "unclassified": 6}
ROUTED_STAGE = 4.5
VERB = {"generate": "生成回答", "prefill": "预填充", "ptail": "prompt 特征", "screen": "筛选", "train_router": "训练 router",
        "route": "路由", "generate_routed": "按路由生成", "read": "读数", "probe": "探针", "copy": "复制", "unknown": "未知"}
KIND_LABEL = {"qset": "题集", "answers": "回答", "prefill": "预填充", "ptail": "prompt 特征", "screen": "筛选",
              "router": "router", "routing": "路由决定", "read": "读数", "probe": "探针", "unclassified": "未归类"}
SPLIT_LABEL = {"train": "训练集", "test": "测试集"}
ATTACH = ("report", "note")
STATUS_RANK = ("running", "failed", "partial", "ok", "legacy", "foreign")
EDGE_WEAK = ("structural", "convention", "journal")
READ_KEYS = ("router_value", "router_minus_fixed", "fixed_value", "insert_share")
MAX_ATTACH = 60



def _name_re(name: str) -> re.Pattern:
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])")


def _names(cfg: dict, n: M.Node) -> tuple[list[str], list[str]]:
    p = n.partition
    model, dataset = p.get("model"), p.get("dataset")
    models = []
    if model:
        models = [model] + [a for a in (cfg.get("models") or {}).get(model, []) or [] if a]
    datasets = []
    if dataset:
        datasets = [s for s, v in (cfg.get("suites") or {}).items() if (v or {}).get("dataset") == dataset]
        datasets.append(dataset)
    by_len = lambda xs: sorted(set(xs), key=lambda x: (-len(x), x))  # noqa: E731
    return by_len(models), by_len(datasets)


def _sub_seed(segment: str, seed: int) -> str:
    hits = list(re.finditer(r"(?<!\d)" + str(int(seed)) + r"(?!\d)", segment))
    if not hits:
        return segment
    m = hits[-1]
    return segment[:m.start()] + "{seed}" + segment[m.end():]


def pattern(path: str, n: M.Node, cfg: dict) -> str:
    models, datasets = _names(cfg, n)
    out = path
    for name in models:
        out = _name_re(name).sub("{M}", out)
    for name in datasets:
        out = _name_re(name).sub("{D}", out)
    seeds = n.partition.get("seeds") or []
    if seeds:
        segs = out.split("/")
        for s in sorted(seeds, reverse=True):
            segs = [_sub_seed(x, s) for x in segs]
        out = "/".join(segs)
    return out


def key_of(n: M.Node, cfg: dict) -> str:
    if n.kind == "qset":
        p = n.partition
        return f"qset:{p.get('split') or '-'}:{p.get('range') or 'all'}"
    if not n.paths:
        return f"{n.kind}:label:{n.label}"
    return f"{n.kind}:{pattern(n.paths[0], n, cfg)}"


def run_root(path: str) -> str:
    segs = path.split("/")
    if ":" in segs[0]:                                  # attpatt:reports/... -> two components
        return "/".join(segs[:2])
    return segs[0]


def _cell(n: M.Node) -> str | None:
    p = n.partition
    if p.get("model") and p.get("dataset"):
        return f"{p['model']}|{p['dataset']}"
    return None


def _bucket(status: str) -> str:
    return {"partial": "seeds_partial", "failed": "seeds_failed", "running": "seeds_running"}.get(status, "seeds_ok")


def _seed_text(seeds: list[int]) -> str:
    if not seeds:
        return ""
    if len(seeds) == 1:
        return f"种子 {seeds[0]}"
    if all(b == a + 1 for a, b in zip(seeds, seeds[1:])):
        return f"种子 {seeds[0]}–{seeds[-1]}"
    head = ", ".join(str(s) for s in seeds[:4])
    return f"种子 {head}{' …' if len(seeds) > 4 else ''}"


def _arms_text(arms: list[str]) -> str:
    base = [a for a in arms if re.fullmatch(r"b\d+", a)]
    other = [a for a in arms if a not in base]
    parts = []
    if base:
        parts.append("不插入")
    if other:
        parts.append(f"{len(other)} 种插法" if len(other) > 1 else f"插法 {other[0]}")
    return " + ".join(parts)


def _clean(seg: str) -> str:
    """a path part for a title: model / dataset placeholders dropped, the seed shown as *"""
    t = re.sub(r"\{M\}|\{D\}", "", seg.replace("{seed}", "*")).strip("_.-")
    return re.sub(r"[_]{2,}", "_", t)


def _informative(t: str) -> bool:
    """at least three letters or digits besides the seed mark ("s*" and "*" say nothing)"""
    return len(re.sub(r"[^A-Za-z0-9]", "", t)) >= 3


def _tag(key: str) -> str:
    """the recipe / run tag of a key: the first path part that carries a placeholder, placeholders dropped; a tag
    that says nothing (only the seed is left) falls back to the run root"""
    body = (key.split(":", 1)[1] if ":" in key else key).split("|", 1)[0]
    segs = body.split("/")
    for seg in segs[1:] + segs[:1]:
        for part in seg.split("__"):
            if "{M}" in part or "{seed}" in part:
                t = _clean(part)
                if t and t != "*":
                    return t if _informative(t) else (_clean(segs[0]) or t)
    for seg in (segs[-1], segs[0]):
        t = re.sub(r"[_]{2,}", "_", re.sub(r"\{M\}|\{D\}|\{seed\}", "", seg).strip("_.-"))
        if t:
            return t
    return segs[-1]


def _key_parts(key: str) -> list[str]:
    body = (key.split(":", 1)[1] if ":" in key else key).split("|", 1)[0]
    return body.split("/")


def _short(v) -> str:
    if isinstance(v, dict):
        v = " ".join(f"{k}={x}" for k, x in v.items() if x is not None) or "默认"
    elif isinstance(v, list):
        v = "/".join(str(x) for x in v)
    s = str(v)
    return s if len(s) <= 40 else s[:39] + "…"


def _sig_disambiguate(exps: list[dict], bits: dict[str, list[str]], fields_of: dict[str, dict]) -> None:
    """experiments of different settings that got the same title: add the fields where their settings differ"""
    # earlier stages first: an input experiment's title is final before the experiments made from it use it
    enc = lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False, default=str)  # noqa: E731
    for stage in sorted({e["stage"] for e in exps}):
        groups: dict[str, list[dict]] = collections.defaultdict(list)
        for e in exps:
            if e["stage"] == stage:
                groups[" · ".join(bits[e["id"]])].append(e)
        for g in groups.values():
            if len(g) < 2 or not all(e["id"] in fields_of for e in g):
                continue
            names = sorted({f for e in g for f in fields_of[e["id"]]})
            diff = [f for f in names if len({enc(fields_of[e["id"]].get(f)) for e in g}) > 1]
            in_titles = {e["id"]: [" · ".join(bits.get(i, [])) for i in fields_of[e["id"]].get("inputs") or []]
                         for e in g}
            # the parts of the input titles that are not the same in every member of the group
            common = set.intersection(*[{p for t in ts for p in t.split(" · ")} for ts in in_titles.values()]) \
                if all(in_titles.values()) else set()
            for e in g:
                fs = fields_of[e["id"]]
                out = []
                for f in diff[:2]:
                    if f == "inputs":
                        mine = {p for t in in_titles[e["id"]] for p in t.split(" · ") if p}
                        own = [p for t in in_titles[e["id"]] for p in t.split(" · ") if p and p not in common]
                        if own:
                            out.append("输入 " + " · ".join(dict.fromkeys(own)))
                        else:                          # its input title is a part of the others': what it lacks
                            lack = sorted({p for x in g if x is not e for t in in_titles[x["id"]]
                                           for p in t.split(" · ") if p and p not in mine})
                            if lack and all(p.startswith("题范围 ") for p in lack):
                                out.append("输入 全部题")
                            else:
                                out.append("输入不带 " + " · ".join(lack[:2]) if lack else "输入另一组")
                    elif f == "arms" and all(isinstance(x["id"] in fields_of and fields_of[x["id"]].get("arms"), list)
                                             for x in g):
                        # the strategies this arm set has and not every other one in the group has
                        sets = [set(fields_of[x["id"]]["arms"]) for x in g]
                        shared = set.intersection(*sets)
                        count = collections.Counter(a for s_ in sets for a in s_)
                        # the rarest strategies of the group first: they tell this arm set apart
                        mine = [SG.strategy_text(str(a).rpartition(" ×")[0] or str(a))
                                for a in sorted(fs["arms"], key=lambda a: (count[a], str(a))) if a not in shared]
                        out.append("含 " + (" + ".join(mine[:3]) + (" …" if len(mine) > 3 else "") if mine else "子集"))
                    else:
                        out.append(f"{SG.FIELD_LABEL.get(f, f)} {_short(fs.get(f))}")
                if out:
                    bits[e["id"]] = bits[e["id"]] + ["、".join(out)]


def _unique_titles(exps: list[dict], bits: dict[str, list[str]]) -> None:
    """titles unique within a stage: experiments sharing a title get the first path part where their keys differ
    (cleaned; the raw part when the cleaned ones still match; a running number as the last resort)"""
    def title(e, extra):
        b = bits[e["id"]]
        return " · ".join(b[:1] + ([extra] if extra else []) + b[1:])

    extra = {e["id"]: "" for e in exps}
    for _round in range(3):
        groups: dict[tuple, list[dict]] = collections.defaultdict(list)
        for e in exps:
            groups[(e["stage"], title(e, extra[e["id"]]))].append(e)
        dups = [g for g in groups.values() if len(g) > 1]
        if not dups:
            break
        for g in dups:
            # the members' path key (a signature key has no readable parts)
            parts = [_key_parts(e.get("_pathkey") or e["key"]) for e in g]
            width = max(len(p) for p in parts)
            cols = [i for i in range(width) if len({(p[i] if i < len(p) else "") for p in parts}) > 1]
            done = False
            for raw in (False, True):
                for n in range(1, len(cols) + 1):
                    cand = {}
                    for e, p in zip(g, parts):
                        segs = [(p[i] if i < len(p) else "") for i in cols[:n]]
                        segs = [s if raw else (_clean(s) or s) for s in segs]
                        old = extra[e["id"]]
                        cand[e["id"]] = " · ".join(x for x in (old, "/".join(x for x in segs if x)) if x)
                    if len({title(e, cand[e["id"]]) for e in g}) == len(g):
                        extra.update(cand)
                        done = True
                        break
                if done:
                    break
            if not done:
                for k, e in enumerate(sorted(g, key=lambda x: x["key"]), 1):
                    extra[e["id"]] = " · ".join(x for x in (extra[e["id"]], f"#{k}") if x)
    for e in exps:
        e["title"] = title(e, extra[e["id"]])


_RANK = {"ok": 0, "legacy": 1, "foreign": 2, "running": 3, "partial": 4, "failed": 5}


def _best(ms: list[M.Node]) -> M.Node:
    """which of several members of one (cell, seed) stands for it: a finished one first, then the latest"""
    latest_first = sorted(ms, key=lambda m: (m.updated or m.created or "", m.id), reverse=True)
    return sorted(latest_first, key=lambda m: _RANK.get(m.status, 9))[0]


def _mark(m: M.Node, best: M.Node) -> str:
    """重复 (another copy of the same cell and seed) or 已被替代 (this one failed / did not check out)"""
    where = best.paths[0] if best.paths else best.label
    check = (m.metrics.get("prefill_check") or {}).get("verdict") if isinstance(m.metrics, dict) else None
    if m.status in ("failed", "partial") or check == "mismatch":
        why = check if check == "mismatch" else {"failed": "失败", "partial": "不完整"}.get(m.status, m.status)
        return f"已被替代：{why}，同一格子和种子用 {where}"
    if m.source == "foreign" or m.status == "foreign":
        return f"重复：从别的机器拷来的一份，同一格子和种子用 {where}"
    return f"重复：同一格子和种子已有 {where}"


def _status(members: list[M.Node]) -> str:
    sts = {m.status for m in members}
    for s in ("running", "failed", "partial"):
        if s in sts:
            return s
    if sts == {"foreign"}:
        return "foreign"
    if sts <= {"legacy", "foreign"} and "legacy" in sts:
        return "legacy"
    return "ok"


def _mean(xs: list) -> float | None:
    v = [x for x in xs if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x]
    return round(sum(v) / len(v), 4) if v else None


def scripts_of(members: list[M.Node], producers: dict[str, list[M.Arrow]], cfg: dict) -> list[dict]:
    """the step descriptions of an experiment's producing arrows, each with its own member's model / dataset / seed
    replaced by the placeholders of pattern() (a unit name carries them), then counted per arrow"""
    text: dict[str, str] = {}
    for m in members:
        for a in producers.get(m.id, []):
            if a.script and a.id not in text:
                text[a.id] = pattern(labels.script_label(a.script), m, cfg)
    c = collections.Counter(text.values())
    return [{"text": t, "count": k} for t, k in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))]


def _what(kind: str, members: list[M.Node], producers: list[M.Arrow], key: str, scripts: list[dict]) -> str:
    types = collections.Counter(a.type for a in producers)
    if types:
        verb = VERB.get(types.most_common(1)[0][0], "处理")
        if len(scripts) == 1:
            head = f"{verb} · {scripts[0]['text']}"
        elif scripts:
            head = f"{verb} · {len(scripts)} 种脚本"
        else:
            head = verb
    else:
        head = f"收编的{KIND_LABEL.get(kind, kind)}（没有找到生成它的步骤）"
    models = sorted({m.partition.get("model") for m in members if m.partition.get("model")})
    datasets = sorted({m.partition.get("dataset") for m in members if m.partition.get("dataset")})
    splits = sorted({m.partition.get("split") for m in members if m.partition.get("split")})
    seeds = sorted({s for m in members for s in m.partition.get("seeds") or []})
    arms = []
    for m in members:
        for a in m.arms:
            if a not in arms:
                arms.append(a)
    bits = []
    if models or datasets:
        bits.append(f"{len(models)} 个模型 × {len(datasets)} 个数据集")
    if splits:
        bits.append("、".join(SPLIT_LABEL.get(s, s) for s in splits))
    if seeds:
        bits.append(_seed_text(seeds))
    if arms:
        bits.append("臂 " + ", ".join(arms[:6]) + (" …" if len(arms) > 6 else ""))
    # run roots come from the members' paths (the key is a setting signature since plan 7.4)
    roots = sorted({run_root(m.paths[0]) for m in members if m.paths})
    if len(roots) == 1:
        bits.append("运行根 " + roots[0])
    elif roots:
        bits.append(f"{len(roots)} 个运行根（" + "、".join(roots[:3]) + (" …" if len(roots) > 3 else "") + "）")
    bits.append(f"{len(members)} 个成员")
    return head + "：" + "，".join(bits)


def group(g: M.Graph, cfg: dict) -> dict:
    spec = cfg.get("cells") or {}
    cells = [f"{m}|{d}" for m in spec.get("models") or [] for d in spec.get("datasets") or []]
    producers: dict[str, list[M.Arrow]] = collections.defaultdict(list)
    for a in g.arrows.values():
        for o in a.outputs:
            producers[o].append(a)
    routed = {o for a in g.arrows.values() if a.type == "generate_routed" for o in a.outputs}

    signer = SG.Signer(g)
    flow = ST.assign(g)                                    # plan 7.6: the step of every node, from the data flow
    step_of = {nid: x["id"] for nid, x in flow["nodes"].items()}
    by_key: dict[str, list[M.Node]] = collections.defaultdict(list)
    key_of_node: dict[str, str] = {}
    for nid in sorted(g.nodes):
        n = g.nodes[nid]
        if n.kind in ATTACH:
            continue
        sig = signer.of(n)
        # a variant = one setting signature inside one step; an unread setting is never merged into a signed
        # variant: the unread members of one step are one variant "设置未读到" (plan 7.6); kinds without a setting
        # keep the path key
        if sig:
            k = f"sig:{n.kind}:{sig['hash']}:{step_of[nid]}"
        elif n.kind in SG.SIGNED_KINDS:
            k = f"unread:{n.kind}:{step_of[nid]}"
        else:
            k = key_of(n, cfg)
        key_of_node[nid] = k
        by_key[k].append(n)

    titles: dict[str, str] = {}

    def sig_title(key: str) -> str:
        """the title of a signature key (inputs first, memoised)"""
        if key in titles:
            return titles[key]
        titles[key] = ""                                   # guards a cycle
        rep = by_key[key][0]
        sig = signer.memo.get(rep.id)
        ins = [key_of_node[i] for i in (sig or {}).get("input_nodes", []) if i in key_of_node]
        in_titles = [sig_title(k) for k in dict.fromkeys(ins) if k.startswith("sig:")]
        titles[key] = SG.title(rep.kind, sig or {}, in_titles, routed=rep.id in routed)
        return titles[key]

    attach_nodes = [g.nodes[k] for k in sorted(g.nodes) if g.nodes[k].kind in ATTACH]
    by_root: dict[str, list[str]] = collections.defaultdict(list)
    by_note: dict[str, list[str]] = collections.defaultdict(list)
    for r in attach_nodes:
        for p in r.paths[:1]:
            by_root[run_root(p)].append(r.id)
        for x in r.notes:
            if x.get("source"):
                by_note[x["source"]].append(r.id)

    exps, exp_of = [], {}
    bits_of: dict[str, list[str]] = {}
    fields_of: dict[str, dict] = {}
    for key in sorted(by_key):
        members = sorted(by_key[key], key=lambda m: ((m.partition.get("model") or ""), (m.partition.get("dataset") or ""),
                                                      (m.partition.get("seeds") or [0])[:1], m.id))
        kind = members[0].kind
        eid = "e_" + M.h(["experiment", key])
        for m in members:
            exp_of[m.id] = eid
        cov: dict[str, dict] = {}
        extra: dict[str, dict] = {}
        # coverage counts each (cell, seed) once: the best member stands for it, the others are marked
        units: dict[tuple, list[M.Node]] = collections.defaultdict(list)
        for m in members:
            c = _cell(m)
            for s in m.partition.get("seeds") or [None]:
                # a member without a cell is a unit of its own (nothing to compare it with)
                units[(c, s) if c is not None else (None, m.id)].append(m)
        bests: set[str] = set()
        beaten: dict[str, tuple[M.Node, M.Node]] = {}
        done = total = 0
        for (c, s), ms in sorted(units.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
            best = _best(ms)
            bests.add(best.id)
            for m in ms:
                if m is not best:
                    beaten.setdefault(m.id, (m, best))
            b = _bucket(best.status)
            total += 1
            done += 1 if b == "seeds_ok" else 0
            if c is None:
                continue
            tgt = cov if c in cells else extra
            row = tgt.setdefault(c, {"seeds_ok": 0, "seeds_partial": 0, "seeds_failed": 0, "seeds_running": 0,
                                     "seeds": []})
            row[b] += 1
            if s is not None:
                row["seeds"] = sorted(set(row["seeds"]) | {s})
        # the unread variant mixes settings: the same cell and seed there is not a repeat of one experiment
        marks = {} if key.startswith("unread:") else {
            mid: _mark(m, best) for mid, (m, best) in sorted(beaten.items()) if mid not in bests}
        per_cell = bool(cov or extra)
        missing = [c for c in cells if c not in cov] if per_cell else []
        issues = []
        for c in missing:
            m_, d_ = c.split("|")
            issues.append(f"未跑：{m_} × {d_}")
        for c, row in sorted(cov.items()) + sorted(extra.items()):
            m_, d_ = c.split("|")
            if row["seeds_failed"]:
                issues.append(f"失败：{m_} × {d_}（{row['seeds_failed']} 份）")
            if row["seeds_partial"]:
                issues.append(f"不完整：{m_} × {d_}（{row['seeds_partial']} 份）")
        dup = sum(1 for v in marks.values() if v.startswith("重复"))
        repl = sum(1 for v in marks.values() if v.startswith("已被替代"))
        if dup:
            issues.append(f"重复：{dup} 个成员和别的成员是同一格子同一种子（覆盖只算一次）")
        if repl:
            issues.append(f"已被替代：{repl} 个成员失败或校验不符，同一格子同一种子有别的成员")
        signed = key.startswith("sig:")
        if not signed and kind in SG.SIGNED_KINDS:
            miss = sorted({f for m in members for f in signer.missing.get(m.id, [])})
            text = "设置未读到：缺 " + "、".join(SG.FIELD_LABEL.get(f, f) + f"（{f}）" for f in miss)
            why = collections.Counter(w for m in members for w in dict.fromkeys(
                (m.setting.get(f) or {}).get("why") for f in signer.missing.get(m.id, [])) if w)
            if why:
                text += "；原因：" + "；".join(w + (f"（{k} 个成员）" if k > 1 else "") for w, k in why.most_common(4))
            issues.append(text)
        live = [m for m in members if m.id not in marks]
        mi = collections.Counter(x for m in members for x in m.issues)
        for text, k in mi.most_common(20):
            issues.append(text + (f"（{k} 个成员）" if k > 1 else ""))
        if key.split(":", 2)[1] == "label":
            issues.append("没有路径：按标签归组")
        elif any(not m.paths for m in members):
            issues.append(f"没有路径：{sum(1 for m in members if not m.paths)} 个成员")
        metrics: dict = {"cells": {}}
        if kind == "read":
            groups: dict[str, list[M.Node]] = collections.defaultdict(list)
            for m in live:
                groups[_cell(m) or "-"].append(m)
            for c, ms in sorted(groups.items()):
                row = {k: _mean([m.metrics.get(k) for m in ms]) for k in READ_KEYS}
                row["seeds"] = sorted({s for m in ms for s in m.partition.get("seeds") or []})
                row["n"] = len(ms)
                metrics["cells"][c] = row
        att: list[str] = []
        roots = {run_root(m.paths[0]) for m in members if m.paths}
        for rt in sorted(roots):
            att.extend(by_root.get(rt, []))
        for m in members:
            for x in m.notes:
                att.extend(by_note.get(x.get("source") or "", []))
        att = list(dict.fromkeys(att))
        times_s = sorted(t for m in members for t in (m.created or m.updated,) if t)
        times_e = sorted(t for m in members for t in (m.updated or m.created,) if t)
        seeds_all = sorted({s for m in members for s in m.partition.get("seeds") or []})
        arms = []
        for m in members:
            for a in m.arms:
                if a not in arms:
                    arms.append(a)
        splits = sorted({m.partition.get("split") for m in members if m.partition.get("split")})
        split_txt = SPLIT_LABEL.get(splits[0], "") if len(splits) == 1 else ""
        rep = _best(members)
        rep_sig = signer.memo.get(rep.id) if signed else None
        if signed:
            title_bits = sig_title(key).split(" · ")
            in_keys = [key_of_node[i] for i in (rep_sig or {}).get("input_nodes", []) if i in key_of_node]
            setting = SG.setting_rows(rep, rep_sig, [sig_title(k) for k in dict.fromkeys(in_keys)
                                                     if k.startswith("sig:")])
        else:
            if kind == "qset":
                rng = members[0].partition.get("range") or "all"
                title_bits = [f"{split_txt}题集", "全部题" if rng == "all" else f"题范围 {rng}"]
            elif key.startswith("unread:"):
                title_bits = [flow["steps"][key.split(":", 2)[2]]["title"]]
            else:
                title_bits = [f"{split_txt}{KIND_LABEL.get(kind, kind)} {_tag(key)}".strip()]
            if _arms_text(arms):
                title_bits.append(_arms_text(arms))
            if seeds_all:
                title_bits.append(_seed_text(seeds_all))
            if kind in SG.SIGNED_KINDS:
                title_bits.append("设置未读到")
            setting = SG.setting_rows(rep, None, [])
        prods = list({a.id: a for m in members for a in producers.get(m.id, [])}.values())
        stage = ROUTED_STAGE if kind == "answers" and any(m.id in routed for m in members) else STAGE.get(kind, 6)
        notes = list(dict.fromkeys(x.get("source") for m in members for x in m.notes if x.get("source")))
        scripts = scripts_of(members, producers, cfg)
        bits_of[eid] = title_bits
        if rep_sig:
            in_eids = ["e_" + M.h(["experiment", key_of_node[i]]) for i in rep_sig.get("input_nodes", [])
                       if i in key_of_node]
            fields_of[eid] = dict(rep_sig.get("fields") or {}, inputs=sorted(set(in_eids)) or None)
        # unclassified items are not steps of the flow (plan 7.7): no step
        sid = collections.Counter(step_of.get(m.id) for m in members).most_common(1)[0][0]
        exps.append({
            "id": eid, "kind": kind, "key": key, "_pathkey": key_of(rep, cfg), "stage": stage, "title": " · ".join(title_bits),
            "step": sid,
            "what": _what(kind, members, prods, key, scripts), "scripts": scripts, "members": [m.id for m in members],
            "coverage": {"cells": cov, "extra": [dict(cell=c, **row) for c, row in sorted(extra.items())],
                         "missing": missing, "per_cell": per_cell},
            "done": done, "total": total, "status": _status(live or members),
            "setting": setting, "setting_complete": signed if kind in SG.SIGNED_KINDS else None, "member_marks": marks,
            "time": {"start": times_s[0] if times_s else None, "end": times_e[-1] if times_e else None},
            "machines": sorted({m.machine for m in members if m.machine}),
            "metrics": metrics, "issues": issues, "notes": len(notes),
            "attachments": att[:MAX_ATTACH], "attachments_total": len(att),
        })
    # stage by stage, so that the experiments made from an input see its final (unique) title
    for stage in sorted({e["stage"] for e in exps}):
        part = [e for e in exps if e["stage"] == stage]
        _sig_disambiguate(part, bits_of, fields_of)
        _unique_titles(part, bits_of)
        for e in part:
            bits_of[e["id"]] = e["title"].split(" · ")
    for e in exps:
        e.pop("_pathkey", None)

    acc: dict[tuple, dict] = {}
    for aid in sorted(g.arrows):
        a = g.arrows[aid]
        srcs = a.params.get("edge_sources") or {} if isinstance(a.params, dict) else {}
        for i in a.inputs:
            s = exp_of.get(i)
            if not s:
                continue
            for o in a.outputs:
                t = exp_of.get(o)
                if not t or t == s:
                    continue
                e = acc.setdefault((s, t), {"source": s, "target": t, "types": collections.Counter(), "arrows": [],
                                            "edge_source": "structural"})
                if a.id not in e["arrows"]:
                    e["arrows"].append(a.id)
                    e["types"][a.type] += 1
                es = srcs.get(i, a.edge_source)
                if es in EDGE_WEAK and EDGE_WEAK.index(es) > EDGE_WEAK.index(e["edge_source"]):
                    e["edge_source"] = es
    edges = []
    for (s, t), e in sorted(acc.items()):
        types = e["types"]
        label = " · ".join(f"{VERB.get(k, k)} ×{v}" for k, v in sorted(types.items(), key=lambda kv: (-kv[1], kv[0])))
        edges.append({"id": f"{s}->{t}", "source": s, "target": t, "types": sorted(types),
                      "count": len(e["arrows"]), "arrows": e["arrows"], "edge_source": e["edge_source"],
                      "label": label})
    return {"experiments": exps, "edges": edges, "steps": steps_of(exps, g, cells, flow)}


def _strategies(n: M.Node) -> set[str]:
    """the insertion strategies of an answers node (by content; no insertion left out)"""
    out = set()
    for item in (n.setting.get("arms") or {}).get("value") or []:
        spec = str(item).rpartition(" ×")[0] or str(item)
        if not spec.startswith("BaselineStrategy"):
            out.add(spec)
    return out


def steps_of(exps: list[dict], g: M.Graph, cells: list[str], flow: dict) -> list[dict]:
    """plan 7.6: the steps of the flow (steps.assign), their variants = the experiments (setting signatures) in them;
    coverage, counts and issues summed over the variants"""
    by_step: dict[str, list[dict]] = collections.defaultdict(list)
    for e in exps:
        if e["step"]:                                      # unclassified items: no step, not on the canvas
            by_step[e["step"]].append(e)
    out = []
    order = sorted(by_step, key=lambda s: (flow["steps"][s]["stage"], flow["steps"][s]["title"]))
    for sid in order:
        info = flow["steps"][sid]
        vs = by_step[sid]
        kind, stage, title, what = info["kind"], info["stage"], info["title"], info["what"]
        vs = sorted(vs, key=lambda e: (-len(e["members"]), e["title"]))
        members = [m for e in vs for m in e["members"]]
        nodes = [g.nodes[m] for m in members if m in g.nodes]
        cov: dict[str, dict] = {}
        for e in vs:
            for c, row in list(e["coverage"]["cells"].items()) + [(r["cell"], r) for r in e["coverage"]["extra"]]:
                t = cov.setdefault(c, {"seeds_ok": 0, "seeds_partial": 0, "seeds_failed": 0, "seeds_running": 0,
                                       "seeds": []})
                for b in ("seeds_ok", "seeds_partial", "seeds_failed", "seeds_running"):
                    t[b] += row[b]
                t["seeds"] = sorted(set(t["seeds"]) | set(row["seeds"]))
        in_cells = {c: r for c, r in cov.items() if c in cells}
        extra = [dict(cell=c, **r) for c, r in sorted(cov.items()) if c not in cells]
        per_cell = bool(cov)
        missing = [c for c in cells if c not in in_cells] if per_cell else []
        counts = {"ok": sum(r["seeds_ok"] for r in cov.values()), "running": sum(r["seeds_running"] for r in cov.values()),
                  "failed": sum(r["seeds_failed"] for r in cov.values()),
                  "partial": sum(r["seeds_partial"] for r in cov.values())}
        unread = [e for e in vs if e.get("setting_complete") is False]
        marks = {k: v for e in vs for k, v in (e.get("member_marks") or {}).items()}
        issues = []
        if missing:
            issues.append("未跑：" + "，".join(c.replace("|", " × ") for c in missing))
        if counts["failed"]:
            issues.append(f"失败：{counts['failed']} 份（格子 × 种子）")
        if counts["partial"]:
            issues.append(f"不完整：{counts['partial']} 份（格子 × 种子）")
        if unread:
            issues.append(f"设置未读到：{sum(len(e['members']) for e in unread)} 个成员（在变体“设置未读到”里）")
        dup = sum(1 for v in marks.values() if v.startswith("重复"))
        repl = sum(1 for v in marks.values() if v.startswith("已被替代"))
        if dup:
            issues.append(f"重复：{dup} 个成员")
        if repl:
            issues.append(f"已被替代：{repl} 个成员")
        tail = [m for m in members if (flow["nodes"].get(m) or {}).get("tail")]
        unrec = [m for m in tail if flow["nodes"][m].get("unrecorded")]
        if unrec:
            issues.append(f"上游未记录：{len(unrec)} 个成员找不到生成它的上游（名字和日志里都没有），并在这张卡里")
        if len(tail) > len(unrec):
            issues.append(f"上游不同：{len(tail) - len(unrec)} 个成员的上游组合只出现 ≤ {ST.TAIL} 次或是本卡上游的子集，"
                          "并在这张卡里")
        statuses = [e["status"] for e in vs]
        status = next((s for s in STATUS_RANK if s in statuses), "ok")
        starts = sorted(e["time"]["start"] for e in vs if e["time"]["start"])
        ends = sorted(e["time"]["end"] for e in vs if e["time"]["end"])
        out.append({
            "id": sid, "role": info["role"], "family": info["family"], "up": [u for u in info["up"] if u in by_step],
            "kind": kind, "stage": stage, "title": title, "what": what,
            "variants": [e["id"] for e in vs], "members": members, "tail_members": tail, "unrecorded_members": unrec,
            "coverage": {"cells": in_cells, "extra": extra, "missing": missing, "per_cell": per_cell},
            "done": sum(e["done"] for e in vs), "total": sum(e["total"] for e in vs), "counts": counts,
            "status": status,
            "strategies": len(set().union(*[_strategies(n) for n in nodes])) if kind == "answers" else None,
            "seeds": sorted({s for n in nodes for s in n.partition.get("seeds") or []}),
            "time": {"start": starts[0] if starts else None, "end": ends[-1] if ends else None},
            "machines": sorted({m for e in vs for m in e["machines"]}),
            "metrics": {"cells": {}}, "issues": issues, "notes": sum(e["notes"] for e in vs),
            "attachments": [], "attachments_total": 0,
        })
    return out
