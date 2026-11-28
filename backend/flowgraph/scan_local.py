"""Inventory of the local AttPatt checkout (read only): numbers that live only here.

  tmp/irl/reads_*.json       collected test reads of several machines: one foreign read node per (host, file); a later
                             snapshot replaces an earlier one; reads of this machine are kept so build() can fold them
                             into the node of the same file in the output tree
  reports/artifacts/<dir>/   one report node per artifact directory (numbers only, status foreign)
  reports/*.md               one report node per report
  tmp/<...>/*.json (depth <= 3)  result-like JSON (cells / summary / router_value / decision / arms keys) -> report;
                             a directory with more than BULK JSON files becomes one node
Paths are written relative to the checkout with the prefix "attpatt:"."""
from __future__ import annotations

import json
import os
import re

from . import model as M
from .names import Vocab, seed_in
from .scan_out import _mean, _num, iso, shallow_numbers

BULK = 50
MAX_JSON = 5 * 2 ** 20
RESULT_KEYS = ("cells", "summary", "router_value", "decision", "arms", "results", "reads", "metrics", "verdict")
_READS = re.compile(r"^reads_\d{8}_\d{4}\.json$")


def _load(path: str):
    with open(path, "rb") as f:
        return json.loads(f.read().decode("utf-8", "replace"))


def _resultish(d) -> bool:
    return isinstance(d, dict) and any(k in d for k in RESULT_KEYS)


class Local:
    def __init__(self, root: str, cfg: dict):
        self.root = os.path.abspath(root)
        self.cfg = cfg
        self.vocab = Vocab(cfg.get("models", {}), cfg.get("suites", {}), None)
        self.machine = cfg.get("local_machine", "local")
        self.g = M.Graph()

    def rel(self, p: str) -> str:
        return os.path.relpath(p, self.root).replace(os.sep, "/")

    def reads(self) -> None:
        d = os.path.join(self.root, "tmp", "irl")
        if not os.path.isdir(d):
            return
        latest: dict[tuple, tuple[str, str, dict]] = {}
        for name in sorted(os.listdir(d)):
            if not _READS.match(name):
                continue
            try:
                data = _load(os.path.join(d, name))
            except Exception:                              # noqa: BLE001
                continue
            for key, v in sorted(data.items()):
                if isinstance(v, dict) and "router_value" in v:
                    latest[(v.get("host") or "?", v.get("file") or key)] = (name, key, v)
        for (host, file), (snap, key, v) in sorted(latest.items()):
            stem = file[: -len(".read.json")] if file.endswith(".read.json") else file
            model = self.vocab.model_in(stem) or self.vocab.model_in(key.replace("|", "_"))
            _s, dataset, _split = self.vocab.suite_in(stem)
            if not dataset:
                _s, dataset, _split = self.vocab.suite_in(key.replace("|", "_"))
            seed = seed_in(stem)
            if seed is None:
                seed = seed_in(key)
            views = [v.get(x) for x in ("b0", "b1") if isinstance(v.get(x), dict)]
            rv, fv = _num(v.get("router_value")), _num(v.get("fixed_value"))
            metrics = {"router_value": rv, "fixed_value": fv,
                       "router_minus_fixed": round(rv - fv, 4) if rv is not None and fv is not None else None,
                       "insert_share": _mean([x.get("insert_share") for x in views]),
                       "base_acc": _mean([x.get("base_acc") for x in views]),
                       "questions": views[0].get("questions") if views else None,
                       "missing_routed_answers": v.get("missing_routed_answers")}
            path = os.path.join(d, snap)
            prefix = key.split("|")[0] if "|" in key else ""
            self.g.add_node(M.Node(
                id=M.plain_id("read", "foreign", f"{host}|{file}"), kind="read", label=stem,
                partition=M.partition(model, dataset, "test", [seed] if seed is not None else []),
                machine=host, paths=[f"attpatt:{self.rel(path)}#{key}"], status="foreign",
                created=iso(os.path.getmtime(path)), updated=iso(os.path.getmtime(path)),
                metrics={k: x for k, x in metrics.items() if x is not None}, source="foreign",
                issues=["numbers only: the answers are on another machine"] if host != self.cfg.get("this_machine") else [],
                group=M.h(["read", prefix, model, dataset])))

    def artifacts(self) -> None:
        base = os.path.join(self.root, "reports", "artifacts")
        if not os.path.isdir(base):
            return
        for name in sorted(os.listdir(base)):
            p = os.path.join(base, name)
            rel = self.rel(p)
            model = self.vocab.model_in(name)
            _s, dataset, split = self.vocab.suite_in(name)
            if os.path.isdir(p):
                metrics, n_json, ts, size = {}, 0, [], 0
                for dp, dn, fn in os.walk(p):
                    dn.sort()
                    for f in sorted(fn):
                        fp = os.path.join(dp, f)
                        try:
                            st = os.stat(fp)
                        except OSError:
                            continue
                        ts.append(st.st_mtime)
                        size += st.st_size
                        if f.endswith(".json"):
                            n_json += 1
                            if not metrics and st.st_size <= MAX_JSON:
                                try:
                                    metrics = shallow_numbers(_load(fp))
                                except Exception:          # noqa: BLE001
                                    pass
                metrics["json_files"] = n_json
                kind = "report"
            else:
                st = os.stat(p)
                ts, size = [st.st_mtime], st.st_size
                metrics = {}
                kind = "report" if name.endswith((".json", ".md")) else "note"
            self.g.add_node(M.Node(id=M.plain_id(kind, "local", rel), kind=kind, label=rel,
                                   partition=M.partition(model, dataset, split, []), machine=self.machine,
                                   paths=[f"attpatt:{rel}"], size=size, created=iso(min(ts)) if ts else None,
                                   updated=iso(max(ts)) if ts else None, status="foreign", metrics=metrics,
                                   source="foreign", group=M.h(["artifact"])))

    def reports(self) -> None:
        base = os.path.join(self.root, "reports")
        if not os.path.isdir(base):
            return
        for name in sorted(os.listdir(base)):
            p = os.path.join(base, name)
            if not (name.endswith(".md") and os.path.isfile(p)):
                continue
            rel = self.rel(p)
            model = self.vocab.model_in(name)
            _s, dataset, split = self.vocab.suite_in(name)
            st = os.stat(p)
            self.g.add_node(M.Node(id=M.plain_id("report", "local", rel), kind="report", label=rel,
                                   partition=M.partition(model, dataset, split, []), machine=self.machine,
                                   paths=[f"attpatt:{rel}"], size=st.st_size, created=iso(st.st_mtime),
                                   updated=iso(st.st_mtime), status="foreign", source="foreign",
                                   group=M.h(["report-md"])))

    def tmp(self) -> None:
        base = os.path.join(self.root, "tmp")
        if not os.path.isdir(base):
            return
        for dp, dn, fn in os.walk(base):
            depth = os.path.relpath(dp, base).count(os.sep) + (0 if dp == base else 1)
            dn.sort()
            if depth >= 3:
                dn[:] = []
            jsons = sorted(f for f in fn if f.endswith(".json"))
            if not jsons:
                continue
            rel_dir = self.rel(dp)
            if rel_dir == "tmp/irl":
                jsons = [f for f in jsons if not _READS.match(f)]
            if len(jsons) > BULK:
                sample = []
                for f in jsons[:3]:
                    try:
                        if os.path.getsize(os.path.join(dp, f)) <= MAX_JSON:
                            sample.append(_load(os.path.join(dp, f)))
                    except Exception:                      # noqa: BLE001
                        pass
                if not any(_resultish(s) for s in sample):
                    continue
                ts = [os.path.getmtime(os.path.join(dp, f)) for f in jsons[:: max(1, len(jsons) // 50)]]
                model = self.vocab.model_in(rel_dir)
                _s, dataset, split = self.vocab.suite_in(rel_dir)
                self.g.add_node(M.Node(id=M.plain_id("report", "local", rel_dir), kind="report", label=rel_dir,
                                       partition=M.partition(model, dataset, split, []), machine=self.machine,
                                       paths=[f"attpatt:{rel_dir}"], created=iso(min(ts)), updated=iso(max(ts)),
                                       status="foreign", metrics={"files": len(jsons)}, source="foreign",
                                       group=M.h(["tmp-bulk"])))
                continue
            for f in jsons:
                fp = os.path.join(dp, f)
                try:
                    if os.path.getsize(fp) > MAX_JSON:
                        continue
                    d = _load(fp)
                except Exception:                          # noqa: BLE001
                    continue
                if not _resultish(d):
                    continue
                rel = self.rel(fp)
                model = self.vocab.model_in(f) or self.vocab.model_in(rel_dir)
                _s, dataset, split = self.vocab.suite_in(f)
                st = os.stat(fp)
                self.g.add_node(M.Node(id=M.plain_id("report", "local", rel), kind="report", label=rel,
                                       partition=M.partition(model, dataset, split, []), machine=self.machine,
                                       paths=[f"attpatt:{rel}"], size=st.st_size, created=iso(st.st_mtime),
                                       updated=iso(st.st_mtime), status="foreign", metrics=shallow_numbers(d),
                                       source="foreign", group=M.h(["tmp", rel_dir])))

    def run(self) -> M.Graph:
        self.reads()
        self.artifacts()
        self.reports()
        self.tmp()
        for n in self.g.nodes.values():
            self.g.add_event(n.updated, "node" if n.kind != "read" else "read", n.id, n.label)
        self.g.meta.update({"source": "local"})
        self.g.sort_events()
        return self.g


def inventory(root: str, cfg: dict) -> M.Graph:
    return Local(root, cfg).run()
