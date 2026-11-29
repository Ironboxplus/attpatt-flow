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
import re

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


def _tag(key: str) -> str:
    """the recipe / run tag of a key: the first path part that carries a placeholder, placeholders dropped"""
    body = key.split(":", 1)[1] if ":" in key else key
    segs = body.split("/")
    for seg in segs[1:] + segs[:1]:
        for part in seg.split("__"):
            if "{M}" in part or "{seed}" in part:
                t = part.replace("{seed}", "*")
                t = re.sub(r"\{M\}|\{D\}", "", t).strip("_.-")
                t = re.sub(r"[_]{2,}", "_", t)
                if t and t != "*":
                    return t
    for seg in (segs[-1], segs[0]):
        t = re.sub(r"\{M\}|\{D\}|\{seed\}", "", seg).strip("_.-")
        t = re.sub(r"[_]{2,}", "_", t)
        if t:
            return t
    return segs[-1]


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


def _what(kind: str, members: list[M.Node], producers: list[M.Arrow], key: str) -> str:
    types = collections.Counter(a.type for a in producers)
    scripts = collections.Counter(a.script for a in producers if a.script)
    if types:
        verb = VERB.get(types.most_common(1)[0][0], "处理")
        head = verb + (f"（{scripts.most_common(1)[0][0]}）" if scripts else "")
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
    body = key.split(":", 1)[1] if ":" in key else key
    if "/" in body or ":" not in key:
        bits.append("运行根 " + run_root(body))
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

    by_key: dict[str, list[M.Node]] = collections.defaultdict(list)
    for nid in sorted(g.nodes):
        n = g.nodes[nid]
        if n.kind in ATTACH:
            continue
        by_key[key_of(n, cfg)].append(n)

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
    for key in sorted(by_key):
        members = sorted(by_key[key], key=lambda m: ((m.partition.get("model") or ""), (m.partition.get("dataset") or ""),
                                                      (m.partition.get("seeds") or [0])[:1], m.id))
        kind = members[0].kind
        eid = "e_" + M.h(["experiment", key])
        for m in members:
            exp_of[m.id] = eid
        cov: dict[str, dict] = {}
        extra: dict[str, dict] = {}
        done = total = 0
        for m in members:
            c = _cell(m)
            seeds = m.partition.get("seeds") or []
            units = len(seeds) or 1
            b = _bucket(m.status)
            total += units
            done += units if b == "seeds_ok" else 0
            if c is None:
                continue
            tgt = cov if c in cells else extra
            row = tgt.setdefault(c, {"seeds_ok": 0, "seeds_partial": 0, "seeds_failed": 0, "seeds_running": 0,
                                     "seeds": []})
            row[b] += units
            row["seeds"] = sorted(set(row["seeds"]) | set(seeds))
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
        mi = collections.Counter(x for m in members for x in m.issues)
        for text, k in mi.most_common(20):
            issues.append(text + (f"（{k} 个成员）" if k > 1 else ""))
        if key.split(":", 2)[1] == "label":
            issues.append("没有路径：按标签归组")
        metrics: dict = {"cells": {}}
        if kind == "read":
            groups: dict[str, list[M.Node]] = collections.defaultdict(list)
            for m in members:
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
        if kind == "qset":
            rng = members[0].partition.get("range") or "all"
            title_bits = [f"{split_txt}题集", "全部题" if rng == "all" else f"题范围 {rng}"]
        else:
            title_bits = [f"{split_txt}{KIND_LABEL.get(kind, kind)} {_tag(key)}".strip()]
        if _arms_text(arms):
            title_bits.append(_arms_text(arms))
        if seeds_all:
            title_bits.append(_seed_text(seeds_all))
        prods = list({a.id: a for m in members for a in producers.get(m.id, [])}.values())
        stage = ROUTED_STAGE if kind == "answers" and any(m.id in routed for m in members) else STAGE.get(kind, 6)
        notes = list(dict.fromkeys(x.get("source") for m in members for x in m.notes if x.get("source")))
        exps.append({
            "id": eid, "kind": kind, "key": key, "stage": stage, "title": " · ".join(title_bits),
            "what": _what(kind, members, prods, key), "members": [m.id for m in members],
            "coverage": {"cells": cov, "extra": [dict(cell=c, **row) for c, row in sorted(extra.items())],
                         "missing": missing, "per_cell": per_cell},
            "done": done, "total": total, "status": _status(members),
            "time": {"start": times_s[0] if times_s else None, "end": times_e[-1] if times_e else None},
            "machines": sorted({m.machine for m in members if m.machine}),
            "metrics": metrics, "issues": issues, "notes": len(notes),
            "attachments": att[:MAX_ATTACH], "attachments_total": len(att),
        })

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
    return {"experiments": exps, "edges": edges}
