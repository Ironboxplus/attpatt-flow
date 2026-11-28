"""Experiment logs: split by "## " headings, match the names in each entry to nodes, attach notes and verdicts.

Matching rule (checked by hand on the latest entries before the full run; see the implementation log):
  - tokens of an entry: path-like words ([A-Za-z0-9_.+/-]), shell braces expanded ({1,2,3}, {1..6}), every "/"
    component and the name without .json / .parquet / .log as extra tokens
  - aliases of a node: its label, label components, the components and base names of its paths, read / route stems
    with their file suffix, and the unit name of the arrow that produced it
  - an alias owned by more than MAX_OWNERS nodes (a run root, a layout directory) is too generic and is dropped; so are
    vocabulary words (model, suite, dataset names, arm names) and short tokens
Verdict lines: lines of the entry with a registration / judgment / result marker, attached to the result-like nodes
(read, probe, screen, router, routing, report) the entry matched, with file:line."""
from __future__ import annotations

import collections
import os
import re
from dataclasses import dataclass, field

from . import model as M

HEAD = re.compile(r"^## +(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}))?(?: *UTC)?\s*(?:[—–-]+\s*)?(.*)$")
TOKEN = re.compile(r"[A-Za-z0-9_.+/\-]+")
BRACE_LIST = re.compile(r"\{([^{}\s]*,[^{}\s]*)\}")
BRACE_RANGE = re.compile(r"\{(\d+)\.\.(\d+)\}")
# words end at white space, ASCII separators and CJK punctuation (fullwidth comma, ideographic full stop, fullwidth
# semicolon / colon, enumeration comma, fullwidth parentheses, corner brackets), written as escapes
PUNCT_SPLIT = "[^" + chr(92) + "s" + "".join(map(chr, (0xFF0C, 0x3002, 0xFF1B, 0xFF1A, 0x3001, 0xFF08, 0xFF09, 0x300C, 0x300D))) + "()" + "`" + "'" + chr(92) + chr(34) + "<>|*;]+"
MAX_OWNERS = 8
VERDICT_WINDOW = 3
MIN_LEN = 5
VERDICT_MARKERS = ("登记", "判定", "结果", "按规则", "判断", "verdict", "registered rule", "result:")
RESULT_KINDS = ("read", "probe", "screen", "router")
SUFFIXES = (".read.json", ".route.json", ".assign.json", ".json", ".parquet", ".log", ".txt", ".md")


@dataclass
class Entry:
    file: str
    line: int
    time: str | None
    title: str
    lines: list = field(default_factory=list)       # (line number, text)

    @property
    def source(self) -> str:
        return f"{os.path.basename(self.file)}:{self.line}"


def split(path: str) -> list[Entry]:
    out: list[Entry] = []
    cur = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, raw in enumerate(f, 1):
            line = raw.rstrip("\n")
            if line.startswith("## "):
                m = HEAD.match(line)
                if m:
                    hm = m.group(2) or "00:00"
                    if len(hm) == 4:
                        hm = "0" + hm
                    t = f"{m.group(1)}T{hm}:00Z"
                    title = m.group(3).strip()
                else:
                    t, title = None, line[3:].strip()
                cur = Entry(path, i, t, title)
                out.append(cur)
            elif cur is not None:
                cur.lines.append((i, line))
    return out


def _expand(word: str) -> list[str]:
    words = [word]
    for _ in range(4):
        nxt = []
        changed = False
        for w in words:
            m = BRACE_RANGE.search(w)
            if m and int(m.group(2)) - int(m.group(1)) < 64:
                changed = True
                for k in range(int(m.group(1)), int(m.group(2)) + 1):
                    nxt.append(w[:m.start()] + str(k) + w[m.end():])
                continue
            m = BRACE_LIST.search(w)
            if m:
                changed = True
                for k in m.group(1).split(","):
                    nxt.append(w[:m.start()] + k + w[m.end():])
                continue
            nxt.append(w)
        words = nxt
        if not changed:
            break
    return words


def _strip_suffix(t: str) -> str:
    for s in SUFFIXES:
        if t.endswith(s):
            return t[: -len(s)]
    return t


def tokens_with_parents(text: str) -> tuple[set[str], dict[str, set[str]]]:
    """tokens, and for the last component of a path the directory names it was written under (a bare file name
    from "dir/file.json" may only match a node in dir, or in a copy of dir whose name starts with dir)"""
    out: set[str] = set()
    parents: dict[str, set[str]] = collections.defaultdict(set)
    bare_free: set[str] = set()
    for chunk in re.findall(PUNCT_SPLIT, text):
        for raw in _expand(chunk.strip(",")):
            for t in (x for w in raw.split(",") for x in TOKEN.findall(w)):
                t = t.strip("./-+")
                if len(t) < MIN_LEN:
                    continue
                out.add(t)
                parts = [p for p in t.split("/") if p]
                for p in parts:
                    out.add(p)
                    out.add(_strip_suffix(p))
                if len(parts) > 1:
                    out.add("/".join(parts[-2:]))
                    for x in (parts[-1], _strip_suffix(parts[-1])):
                        parents[x].add(parts[-2])
                else:
                    bare_free.update((t, _strip_suffix(t)))
                out.add(_strip_suffix(t))
    for t in bare_free:                               # also written without a directory somewhere: no constraint
        parents.pop(t, None)
    return {t for t in out if len(t) >= MIN_LEN}, dict(parents)


def tokens(text: str) -> set[str]:
    return tokens_with_parents(text)[0]


def _in_dirs(n: M.Node, dirs: set[str]) -> bool:
    for p in n.paths + [n.label]:
        comps = p.split(":", 1)[-1].split("#", 1)[0].split("/")
        if any(c == d or c.startswith(d + "_") for c in comps for d in dirs):
            return True
    return False


def _aliases(n: M.Node) -> set[str]:
    al = {n.label}
    for p in n.paths:
        q = p.split(":", 1)[1] if p.startswith("attpatt:") else p
        q = q.split("#", 1)[0]
        al.add(q)
        parts = [x for x in q.split("/") if x]
        al.update(parts)
        al.update(_strip_suffix(x) for x in parts)
        if len(parts) > 1:
            al.add("/".join(parts[-2:]))
    al.update(x for x in n.label.split("/") if x)
    if n.kind == "read":
        al.add(n.label + ".read.json")
    if n.kind == "routing":
        al.add(n.label + ".route.json")
    return al


def _vocab_words(cfg_like: dict | None) -> set[str]:
    words = set()
    if cfg_like:
        for m, aliases in (cfg_like.get("models") or {}).items():
            words.add(m.lower())
            words.update(a.lower() for a in aliases or [])
        for s, v in (cfg_like.get("suites") or {}).items():
            words.add(s.lower())
            words.add(str(v.get("dataset", "")).lower())
    return words


def specific(a: str) -> bool:
    """an alias specific enough to name one dataset: a path, or a compound name with a digit"""
    if "/" in a:
        return len(a) >= MIN_LEN
    # without a digit a name needs two underscores (main_table_pilot yes, generation_config no)
    return (len(a) >= 8 and "_" in a and any(c.isdigit() for c in a)) or (len(a) >= 12 and a.count("_") >= 2)


def build_index(g: M.Graph, vocab_words: set[str]) -> tuple[dict[str, set[str]], dict[str, int]]:
    """alias -> node ids (aliases owned by at most MAX_OWNERS nodes); and the generic aliases with their owner count"""
    owners: dict[str, set[str]] = collections.defaultdict(set)
    for n in g.nodes.values():
        if n.kind == "qset":
            continue
        arms = {a.lower() for a in n.arms}
        for a in _aliases(n):
            if not specific(a) or a.lower() in vocab_words or a.lower() in arms:
                continue
            owners[a].add(n.id)
    for a in g.arrows.values():
        if a.unit:
            for o in a.outputs:
                owners[a.unit].add(o)
    idx = {k: v for k, v in owners.items() if len(v) <= MAX_OWNERS}
    generic = {k: len(v) for k, v in owners.items() if len(v) > MAX_OWNERS}
    return idx, generic


def _looks_like_data(t: str) -> bool:
    return ("_" in t or "/" in t) and any(c.isdigit() for c in t) and not t.startswith(("http", "www"))


def cell_notes(entries: list[Entry], cfg_like: dict | None) -> dict[str, list]:
    """entries whose heading names a cell (a display name of the model and a dataset name of the cell matrix)"""
    if not cfg_like:
        return {}
    disp = cfg_like.get("display_names") or {}
    cells = cfg_like.get("cells") or {}
    models = list(cells.get("models") or []) or list(disp)
    datasets = list(cells.get("datasets") or []) or sorted({v.get("dataset") for v in (cfg_like.get("suites") or {}).values()})
    out: dict[str, list] = collections.defaultdict(list)
    for e in entries:
        t = e.title.lower()
        for m in models:
            names = [x.lower() for x in disp.get(m, [])]
            if not any(re.search(r"(?<![a-z0-9.])" + re.escape(x) + r"(?![a-z0-9])", t) for x in names):
                continue
            for d in datasets:
                if d and re.search(r"(?<![a-z0-9])" + re.escape(d.lower()) + r"(?![a-z0-9])", t):
                    out[f"{m}|{d}"].append({"source": e.source, "time": e.time, "title": e.title[:160]})
    return {k: v for k, v in sorted(out.items())}


def attach(g: M.Graph, paths: list[str], cfg_like: dict | None = None) -> dict:
    words = _vocab_words(cfg_like) | {"done", "train", "test"}
    for n in g.nodes.values():                       # vocabulary seen in the graph itself: models, datasets, suites
        for k in ("model", "dataset"):
            if n.partition.get(k):
                words.add(str(n.partition[k]).lower())
        if n.kind == "answers" and "/" in n.label:
            words.add(n.label.rsplit("/", 1)[1].lower())
    idx, generic = build_index(g, words)
    entries = [e for p in paths if os.path.isfile(p) for e in split(p)]
    matched_entries = matched_any = 0
    unmatched: collections.Counter = collections.Counter()
    nodes_noted: set[str] = set()
    dir_notes: dict[str, list] = collections.defaultdict(list)
    notes = verdicts = 0
    for e in entries:
        text = "\n".join(t for _, t in e.lines)
        toks, parents = tokens_with_parents(e.title + "\n" + text)
        hit: dict[str, set[str]] = collections.defaultdict(set)
        for t in toks:
            for nid in idx.get(t, ()):
                if t in parents and not _in_dirs(g.nodes[nid], parents[t]):
                    continue                          # same file name in another directory
                hit[nid].add(t)
        dirs = sorted(t for t in toks if t in generic)
        for t in dirs:
            dir_notes[t].append({"source": e.source, "time": e.time, "title": e.title[:120]})
        if hit:
            matched_entries += 1
        if hit or dirs:
            matched_any += 1
        matched_tokens = set().union(*hit.values()) if hit else set()
        for t in toks:
            if t not in matched_tokens and t not in generic and _looks_like_data(t) and t not in idx:
                if not any(t in m or m in t for m in matched_tokens):
                    unmatched[t] += 1
        vlines = [(ln, s.strip()) for ln, s in e.lines if any(k in s for k in VERDICT_MARKERS)][:8]
        result_hits = [nid for nid in hit if g.nodes[nid].kind in RESULT_KINDS]
        for nid, ts in sorted(hit.items()):
            n = g.nodes[nid]
            mine = [ln for ln, s in e.lines if any(t in s for t in ts)]
            excerpt = [s.strip()[:300] for ln, s in e.lines if ln in mine][:2]
            n.notes.append({"source": e.source, "file": os.path.basename(e.file), "line": e.line, "time": e.time,
                            "title": e.title, "tokens": sorted(ts)[:4], "excerpt": excerpt})
            nodes_noted.add(nid)
            notes += 1
            if nid not in result_hits:
                continue
            for ln, s in vlines:
                near = any(abs(ln - m) <= VERDICT_WINDOW for m in mine)
                if near or len(result_hits) <= 3:
                    kind = "registered" if "登记" in s else ("judgment" if ("判定" in s or "判断" in s) else "result")
                    n.verdict.append({"kind": kind, "text": s[:400], "source": f"{os.path.basename(e.file)}:{ln}",
                                      "entry": e.source})
                    verdicts += 1
        g.add_event(e.time, "journal", e.source, e.title[:120])
    g.meta["dir_notes"] = {k: v for k, v in sorted(dir_notes.items())}
    g.meta["cell_notes"] = cell_notes(entries, cfg_like)
    g.sort_events()
    n_entries = len(entries)
    return {"entries": n_entries, "matched_entries": matched_entries,
            "match_rate": round(matched_entries / n_entries, 4) if n_entries else 0.0,
            "matched_node_or_dir": matched_any,
            "match_rate_node_or_dir": round(matched_any / n_entries, 4) if n_entries else 0.0,
            "notes": notes, "verdicts": verdicts, "nodes_with_notes": len(nodes_noted), "aliases": len(idx),
            "unmatched_tokens": len(unmatched), "unmatched_tokens_sample": [t for t, _ in unmatched.most_common(40)]}
