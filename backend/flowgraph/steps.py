"""Steps of the actual flow (plan 7.6): the cards on the canvas.  Read from the data, not from a fixed list:

  step key = kind + role + method family + the set of the upstream steps' keys, bottom-up in topological order
    role     the split (train / test); answers made from a routing decision are "routed"
    family   router / routing / read / probe / screen only: the method (router files), the read rule or the probe /
             screen name, without the parameters in brackets; feature set, learner, rule and parameters are variants
    upstream the steps of the input nodes of the arrows that produced the node (question sets have none)

So one data step feeding two methods draws two branches, a step with two upstream steps draws two incoming edges, and
two method lines keep their own router / routing / read cards.  Insertion arms, models, datasets, seeds, setting
signatures and run roots never split a step (they are dimensions or variants inside it).

Long tail: an upstream combination held by <= TAIL members of one kind + role + family that is not upstream of any
read is merged into the largest step of that kind + role + family, its members marked "上游不同"."""
from __future__ import annotations

import collections
import re

from . import model as M

TAIL = 2
ATTACH = ("report", "note")
FAMILY_KINDS = ("router", "routing", "read", "probe", "screen")
KIND_STAGE = {"qset": 0, "answers": 1, "prefill": 2, "ptail": 2, "screen": 3, "router": 3, "probe": 3, "routing": 4,
              "read": 5, "unclassified": 6}
ROUTED_STAGE = 4.5
SPLIT_LABEL = {"train": "训练集", "test": "测试集"}
KIND_NAME = {"qset": "题集", "answers": "回答", "prefill": "预填充", "ptail": "prompt 特征", "screen": "插法筛选",
             "probe": "探针", "router": "router 训练", "routing": "路由决定", "read": "读数", "unclassified": "未归类"}
# one sentence per kind (+ role): what the step does
WHAT = {
    ("qset", "train"): "每个数据集的训练题",
    ("qset", "test"): "每个数据集的测试题",
    ("answers", "train"): "每道训练题在不插入和各插法下各生成回答",
    ("answers", "test"): "每道测试题在不插入和各插法下各生成回答",
    ("answers", "routed"): "测试题按路由决定的插法生成回答",
    ("prefill", "train"): "把训练集回答在各插法下重新算一遍 token 概率，得到每题每插法的数据",
    ("prefill", "test"): "把测试集回答在各插法下重新算一遍 token 概率，供 router 读特征",
    ("ptail", None): "只对 prompt 做前向，取出 router 用的特征",
    ("screen", None): "在训练集上比较各插法，挑出候选插法",
    ("probe", None): "用上游的数据检验一个假设的小实验",
    ("router", None): "用上游的特征和正确率训练按题选插法的 router",
    ("routing", None): "router 给每道测试题选一个插法（或不插入）",
    ("read", None): "比较按路由的回答和不插入、固定插法的正确率差",
    ("unclassified", None): "收编时认不出布局的目录和文件",
}
_PARAMS = re.compile(r"\s*[\(\[\{].*$")


_VERSION = re.compile(r"[-_]v\d+$")
_DATE_TAIL = re.compile(r"[-_]?20\d{6}.*$")
_NAME_HEAD = re.compile(r"[A-Za-z]+\d*")


def family_of(n: M.Node) -> str | None:
    """the method family: the method / read rule / name without its parameters (brackets), version suffix ("-v2") or
    date; a method that is only a file-name prefix ("v4m", "old_qwen3_router_...") is a variant of the script named
    by its leading word ("v4", "old")"""
    if n.kind not in FAMILY_KINDS:
        return None
    f = {"read": "read_rule", "probe": "name", "screen": "name"}.get(n.kind, "method")
    x = n.setting.get(f) or {}
    v = x.get("value")
    if v is None:
        return "?"
    v = _DATE_TAIL.sub("", _VERSION.sub("", _PARAMS.sub("", str(v)).strip()))
    if n.kind in ("router", "routing", "read") and "(file name" in str(x.get("from") or ""):
        m = _NAME_HEAD.match(v)
        v = m.group(0) if m else v
    return v or "?"


def role_of(n: M.Node, routed: set) -> str | None:
    """the split of data steps (question sets, answers, prefill, prompt features), "routed" for routed answers; the
    method steps take theirs from their upstream steps"""
    if n.kind == "answers" and n.id in routed:
        return "routed"
    if n.kind not in ("qset", "answers", "prefill", "ptail"):
        return None
    return "test" if n.partition.get("split") == "test" else "train"


def assign(g: M.Graph) -> dict:
    """node id -> {"id", "kind", "role", "family", "up": [step ids], "tail": bool}; plus "_steps": step id -> info"""
    producers: dict[str, list[M.Arrow]] = collections.defaultdict(list)
    consumers: dict[str, list[str]] = collections.defaultdict(list)
    for a in g.arrows.values():
        for o in a.outputs:
            producers[o].append(a)
            for i in a.inputs:
                consumers[i].append(o)
    routed = {o for a in g.arrows.values() if a.type == "generate_routed" for o in a.outputs}
    nodes = {k: n for k, n in g.nodes.items() if n.kind not in ATTACH}
    # nodes upstream of a read (a long-tail step there is kept: it feeds a result)
    feeds_read: set[str] = set()
    todo = [k for k, n in nodes.items() if n.kind == "read"]
    while todo:
        k = todo.pop()
        for a in producers.get(k, []):
            for i in a.inputs:
                if i in nodes and i not in feeds_read:
                    feeds_read.add(i)
                    todo.append(i)

    canon: dict[str, str] = {}                        # merged step id -> the step it was merged into

    def resolve(s: str) -> str:
        while s in canon:
            s = canon[s]
        return s

    info: dict[str, dict] = {}
    for _round in range(8):
        memo: dict[str, tuple] = {}
        busy: set[str] = set()

        def key(nid: str) -> tuple:
            if nid in memo:
                return memo[nid]
            if nid in busy:                           # a cycle: no upstream through it
                return ("cycle",)
            busy.add(nid)
            n = nodes[nid]
            ins = [i for a in producers.get(nid, []) for i in a.inputs if i in nodes and i != nid]
            ups = sorted({resolve(step_id(key(i))) for i in ins})
            # a routing decision belongs to its router's method line, a read to its routing decision's
            fam = family_of(n)
            line = {"routing": "router", "read": "routing"}.get(n.kind)
            if line:
                fams = sorted({key(i)[2] for i in ins if nodes[i].kind == line and len(key(i)) > 2 and key(i)[2]})
                fam = "+".join(fams) if fams else fam
            busy.discard(nid)
            memo[nid] = (n.kind, role_of(n, routed), fam, tuple(ups))
            return memo[nid]

        raw = {nid: step_id(key(nid)) for nid in sorted(nodes)}
        members: dict[str, list[str]] = collections.defaultdict(list)
        for nid, s in raw.items():
            members[resolve(s)].append(nid)
        keys: dict[str, tuple] = {}
        for nid in raw:
            if resolve(raw[nid]) == raw[nid]:
                keys[raw[nid]] = memo[nid]
        by_family: dict[tuple, list[str]] = collections.defaultdict(list)
        by_kind: dict[tuple, list[str]] = collections.defaultdict(list)
        for s, k in keys.items():
            by_family[k[:3]].append(s)
            by_kind[k[:2]].append(s)
        size = lambda s: (len(members[s]), s)  # noqa: E731
        changed = False
        for s, k in sorted(keys.items()):
            if s in canon:
                continue
            fam = [x for x in by_family[k[:3]] if x not in canon]
            big_fam = max(fam, key=size)
            if not k[3] and k[0] != "qset" and big_fam != s and keys[big_fam][3]:
                # no upstream recorded: the step of its family that has one (the upstream is unknown, not other)
                canon[s] = big_fam
                changed = True
                continue
            if len(members[s]) <= TAIL and not any(m in feeds_read for m in members[s]):
                # a method line (router / routing / read) only into its own family; named probes and screens into the
                # largest card of their kind
                pool = by_family[k[:3]] if k[0] in ("router", "routing", "read") else by_kind[k[:2]]
                same = [x for x in pool if x != s and x not in canon]
                if same:
                    canon[s] = max(same, key=size)
                    changed = True
        if not changed:
            break
    for nid in sorted(nodes):
        s0 = raw[nid]
        k = memo[nid]
        info[nid] = {"id": resolve(s0), "kind": k[0], "role": k[1], "family": k[2], "up": list(k[3]),
                     "tail": resolve(s0) != s0}
    steps: dict[str, dict] = {}
    for nid, x in info.items():
        if x["tail"]:
            continue
        steps.setdefault(x["id"], {"id": x["id"], "kind": x["kind"], "role": x["role"], "family": x["family"],
                                   "up": x["up"]})
    for nid, x in info.items():                       # a step made only of merged members keeps its target's info
        steps.setdefault(x["id"], {"id": x["id"], "kind": x["kind"], "role": x["role"], "family": x["family"],
                                   "up": x["up"]})
    for s in steps.values():                          # the other families merged into a step (long tail)
        fams = collections.Counter(x["family"] for x in info.values() if x["id"] == s["id"] and x["family"])
        s["families"] = len(fams)
    titles(steps)
    for s in steps.values():
        s["stage"] = ROUTED_STAGE if s["role"] == "routed" else KIND_STAGE.get(s["kind"], 6)
        s["what"] = WHAT.get((s["kind"], s["role"])) or WHAT.get((s["kind"], None)) or ""
    return {"nodes": info, "steps": steps}


def step_id(k: tuple) -> str:
    return "s_" + M.h(["step", list(k[:3]), list(k[3]) if len(k) > 3 else []])


def _base_title(s: dict) -> str:
    name = KIND_NAME.get(s["kind"], s["kind"])
    if s["kind"] == "answers" and s["role"] == "routed":
        t = "按路由生成的回答"
    elif s["kind"] in ("qset", "answers", "prefill", "ptail"):
        split = SPLIT_LABEL.get(s["role"] or "", "")
        t = split + (" " if split and name[:1].isascii() else "") + name
    else:
        t = name
    if s.get("family") and s["family"] != "?":
        t += f" · {s['family']}" + (f" 等 {s['families']} 种" if s.get("families", 1) > 1 else "")
    elif s.get("family") == "?":
        t += " · 方法未读到"
    return t


def titles(steps: dict) -> None:
    """step name; steps with the same name are told apart by their upstream steps' names"""
    base = {s["id"]: _base_title(s) for s in steps.values()}
    for s in steps.values():
        s["title"] = base[s["id"]]
    by: dict[str, list[dict]] = collections.defaultdict(list)
    for s in steps.values():
        by[s["title"]].append(s)
    for t, ss in by.items():
        if len(ss) < 2:
            continue
        for s in ss:
            # the upstream steps' own names (not their disambiguated titles: no nesting)
            ups = sorted({base[u].split(" 等 ")[0] for u in s["up"] if u in steps})
            s["title"] = f"{t}（输入：{' + '.join(ups)}）" if ups else f"{t}（没有上游）"
    seen: dict[str, int] = collections.Counter()
    for s in sorted(steps.values(), key=lambda s: s["id"]):
        seen[s["title"]] += 1
        if seen[s["title"]] > 1:
            s["title"] += f"（第 {seen[s['title']]} 组）"
