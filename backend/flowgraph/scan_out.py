"""Inventory of one output tree (read only; the same tree gives the same graph).

Layouts are recognised by their files, not by directory names:
  answers         <root>/<model>_<tag>/<suite>/<model>/ with arms.txt and census.parquet (LightEval runs; no census =
                  in progress or dead); seeds from the gen/<...>__s<seed> shard names
  routed answers  <root>/<model>_<prefix>r<seed>/<suite>/ with assign.json (only the routed (question, arm) pairs)
  prefill         a directory with log_<model>_<k>.txt and <model>/rescore_*.parquet whose name is a run's suite
                  directory with "/" -> "__"; "done" in the log without rescore rows = failed
  ptail           the same files under a cell-named directory (prompt features, no run behind it)
  router/routing  *.route.json (router fields + train_dirs + test_dir), *.route.assign.json, *.route.missing.json
  read            *.read.json, joined to its route file by stem (X_test11.read.json <- X_testb11.route.json) and to
                  the routed / test-side answers by the naming convention (marked "convention")
  probe           JSON whose cells carry the input directories ("dirs"), or a per-model overhead file
  screen          level-0 / level-1 histories (stage1_pick: arms + pick; holdout reads); no input paths ("not linked")
  report          any other JSON result file
  note            a top-level item with only logs
  unclassified    everything else, with the reason
Nothing under the tree is written: files are only listed and opened for reading."""
from __future__ import annotations

import collections
import datetime
import json
import math
import os
import re

from . import model as M
from . import settings as S
from .attpatt import Adapter
from .attpatt import load as load_adapter
from .names import Vocab, seed_in, tag_base

PRUNE = {"gen", "cache", "__pycache__", ".git", "node_modules"}
LOGISH = (".log", ".txt", ".out", ".err", ".csv", ".lock", ".rc", ".pid", ".tsv")
MAX_FILES_PER_DIR = 400
MAX_JSON_BYTES = 20 * 2 ** 20
FOLD = 3
MAX_DEPTH = 7
SHARD_DIR = re.compile(r"^(.+?)__(.+?)__shard(\d+)of(\d+)__s(\d+)$")   # a LightEval shard directory
_LOG = re.compile(r"^log_(.+)_(\d+)\.txt$")
_SHARD_SEED = re.compile(r"__s(\d+)$")
_TEST_STEM = re.compile(r"_test(\d+)$")


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log_iso(s: str | None, offset_hours: float = 0.0) -> str | None:
    """"2026-01-02 03:04:05" of a log line (machine clock, offset hours from UTC) -> UTC ISO"""
    if not s:
        return None
    t = datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S") - datetime.timedelta(hours=offset_hours)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class Tree:
    """files (rel -> (size, mtime)) and directory listings, gen/ cache/ pruned (their children names only)"""

    def __init__(self, root: str, max_depth: int = MAX_DEPTH):
        self.root = root
        self.files: dict[str, tuple[int, float]] = {}
        self.dirs: dict[str, list[str]] = {}
        self.pruned: dict[str, list[str]] = {}
        self.big: dict[str, int] = {}
        self._walk("", 0, max_depth)

    def _walk(self, rel: str, depth: int, max_depth: int) -> None:
        path = os.path.join(self.root, rel) if rel else self.root
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name)
        except OSError:
            return
        self.dirs[rel] = [e.name for e in entries]
        nfiles = 0
        for e in entries:
            r = f"{rel}/{e.name}" if rel else e.name
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.name in PRUNE or SHARD_DIR.match(e.name):
                        try:
                            self.pruned[r] = sorted(os.listdir(e.path))
                        except OSError:
                            self.pruned[r] = []
                    elif depth + 1 < max_depth:
                        self._walk(r, depth + 1, max_depth)
                    else:
                        self.big[r] = -1
                elif e.is_file(follow_symlinks=False):
                    nfiles += 1
                    if nfiles > MAX_FILES_PER_DIR:
                        continue
                    st = e.stat(follow_symlinks=False)
                    self.files[r] = (st.st_size, st.st_mtime)
            except OSError:
                continue
        if nfiles > MAX_FILES_PER_DIR:
            self.big[rel] = nfiles

    def abs(self, rel: str) -> str:
        return os.path.join(self.root, *rel.split("/")) if rel else self.root

    def under(self, rel: str) -> list[str]:
        p = rel + "/"
        return [f for f in self.files if f.startswith(p)]


def _parent(rel: str) -> str:
    return rel.rsplit("/", 1)[0] if "/" in rel else ""


def _base(rel: str) -> str:
    return rel.rsplit("/", 1)[-1]


def _join(parent: str, name: str) -> str:
    return f"{parent}/{name}" if parent else name


# a route / assignment file named in a run's own logs ("... assign /<out>/<dir>/<cell>.assign.json")
_ROUTE_FILE = re.compile(r"[^\s'\"=,;()]+\.(?:assign|route)(?:_[A-Za-z0-9]+)?\.json")
_LOG_SUFFIX = (".log", ".txt", ".sh", ".env")


def _read_text(path: str, limit: int = 1 << 16) -> str:
    try:
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8", "replace")
    except OSError:
        return ""


def _tail_line(path: str) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 256))
            lines = f.read().decode("utf-8", "replace").strip().splitlines()
            return lines[-1].strip() if lines else ""
    except OSError:
        return ""


def _load_json(path: str):
    with open(path, "rb") as f:
        return json.loads(f.read().decode("utf-8", "replace"))


def _num(x) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    return x


def shallow_numbers(d, limit: int = 12) -> dict:
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            if _num(v) is not None:
                out[str(k)] = v
            elif isinstance(v, (str, bool)) and len(str(v)) <= 40 and k in ("verdict", "pick", "rule", "decision"):
                out[str(k)] = v
            if len(out) >= limit:
                break
    return out


def _mean(xs):
    xs = [x for x in xs if _num(x) is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def census_rows(path: str) -> int | None:
    try:
        import pyarrow.parquet as pq  # type: ignore
        return int(pq.ParquetFile(path).metadata.num_rows)
    except Exception:                                      # noqa: BLE001 (optional count)
        return None


def proc_cmdlines() -> list[str]:
    out = []
    if not os.path.isdir("/proc"):
        return out
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    out.append(f.read().replace(b"\0", b" ").decode("utf-8", "replace"))
            except OSError:
                pass
    return out


class Scanner:
    def __init__(self, out_root: str, cfg: dict, adapter: Adapter | None, cmdlines: list[str] | None,
                 count_rows: bool, source: str, check_prefill=False):
        self.root = os.path.abspath(out_root)
        self.check_prefill = check_prefill      # True = every prefill directory, a set = these rels only
        self.cfg = cfg
        self.ad = adapter or load_adapter(None, cfg.get("test_names"))
        self.vocab = Vocab(cfg.get("models", {}), cfg.get("suites", {}), self.ad.is_test_name)
        self.cmd = [c.replace("\\", "/") for c in (proc_cmdlines() if cmdlines is None else cmdlines)]
        self.count_rows = count_rows
        self.source = source
        self.machine = cfg.get("this_machine")
        self.copied = cfg.get("copied_from", {})
        self.tz = float(cfg.get("log_utc_offset_hours", 0))
        self.g = M.Graph()
        self.tree = Tree(self.root)
        self.claimed: set[str] = set()          # claimed directories (rel) and files
        self.answers_by_suite: dict[str, list[str]] = collections.defaultdict(list)
        self.answers_by_key: dict[tuple, str] = {}
        self.routed: list[dict] = []
        self.prefill_by_rel: dict[str, str] = {}
        self.prefill_by_name: dict[str, str] = {}
        self.ptail_by_root: dict[str, list[str]] = collections.defaultdict(list)
        self.routing_index: dict[tuple, str] = {}
        self.routing_by_stem: dict[str, str] = {}
        self.routing_by_path: dict[str, str] = {}      # every file of a routing (route / assign / missing) -> routing
        self.probe_by_dir: dict[str, list[str]] = collections.defaultdict(list)
        sch = cfg.get("scheduler") or {}
        aroot = os.environ.get("ATTPATT_ROOT") or sch.get("attpatt_root")
        launcher = sch.get("model_table") or sch.get("generate_launcher")     # the per-model sampling table
        self.model_table = S.launcher_sampling(os.path.join(aroot, launcher) if aroot and launcher else None, launcher)

    # ------------------------------------------------------------------ helpers
    def running(self, abs_path: str) -> bool:
        p = abs_path.replace("\\", "/").rstrip("/")
        for c in self.cmd:
            i = c.find(p)
            while i >= 0:
                j = i + len(p)
                if j == len(c) or c[j] in " /\"':":
                    return True
                i = c.find(p, i + 1)
        return False

    def machine_of(self, venv: str | None) -> str | None:
        if not venv:
            return self.machine
        for prefix, label in sorted(self.cfg.get("machines", {}).items(), key=lambda kv: -len(kv[0])):
            if venv.startswith(prefix) or prefix in venv:
                return label
        return "unknown"

    def claim(self, rel: str) -> None:
        self.claimed.add(rel)

    def is_claimed(self, rel: str) -> bool:
        r = rel
        while True:
            if r in self.claimed:
                return True
            if "/" not in r:
                return False
            r = _parent(r)

    def mtime(self, rel: str) -> float | None:
        v = self.tree.files.get(rel)
        return v[1] if v else None

    def span(self, rel_dir: str) -> tuple[float | None, float | None, int]:
        fs = self.tree.under(rel_dir) if rel_dir in self.tree.dirs else ([rel_dir] if rel_dir in self.tree.files else [])
        ts = [self.tree.files[f][1] for f in fs]
        return (min(ts) if ts else None, max(ts) if ts else None, sum(self.tree.files[f][0] for f in fs))

    def qset(self, model: str | None, dataset: str | None, split: str | None, qrange: str = "all") -> str:
        part = M.partition(model, dataset, split, [], qrange)
        nid = M.qset_id(part)
        if nid not in self.g.nodes:
            self.g.add_node(M.Node(id=nid, kind="qset", label=f"{model or '?'} · {dataset or '?'} {split or ''} {qrange}".strip(),
                                   partition=part))
        return nid

    def cell_of(self, text: str) -> tuple[str | None, str | None, str | None, str | None]:
        model = self.vocab.model_in(text)
        suite, dataset, split = self.vocab.suite_in(text)
        return model, suite, dataset, split

    def placeholder_prefill(self, rel_or_abs: str, why: str) -> str:
        rel = self._rel(rel_or_abs)
        nid = M.plain_id("prefill", "missing", rel)
        if nid not in self.g.nodes:
            name = _base(rel)
            model, _suite, dataset, split = self.cell_of(name.replace("__", "/"))
            split = split or ("test" if self.ad.is_test_name(name) else "train")
            self.g.add_node(M.Node(id=nid, kind="prefill", label=name, status="foreign", machine=None, paths=[rel],
                                   partition=M.partition(model, dataset, split, [s for s in [seed_in(name)] if s is not None]),
                                   issues=[why], source="adopted"))
        return nid

    def _rel(self, p: str) -> str:
        q = p.replace("\\", "/")
        root = self.root.replace("\\", "/").rstrip("/") + "/"
        return q[len(root):] if q.startswith(root) else q.lstrip("/")

    def resolve_prefill(self, path: str) -> str:
        rel = self._rel(path)
        if rel in self.prefill_by_rel:
            return self.prefill_by_rel[rel]
        name = _base(rel)
        if name in self.prefill_by_name:
            return self.prefill_by_name[name]
        return self.placeholder_prefill(rel, "prefill directory not on this machine")

    # ------------------------------------------------------------------ answers
    def scan_answers(self) -> None:
        for rel in sorted(self.tree.dirs):
            kids = set(self.tree.dirs[rel])
            if "assign.json" in kids and ("arms.txt" in kids or "routed.log" in kids):
                self.routed.append({"rel": rel})
                self.claim(rel)                 # its shard directories are this routed run, not an old-layout run
                continue
            if not ({"arms.txt", "census.parquet"} & kids) or rel.count("/") < 2:
                continue
            model, run = _base(rel), _base(_parent(_parent(rel)))
            if model not in self.vocab.models and not (run == model or run.startswith(model + "_")):
                continue                        # not the run layout: left to scan_parquet (census outside the layout)
            self.answer_dir(rel, kids)

    def answer_dir(self, rel: str, kids: set) -> None:
        model = _base(rel)
        suite_rel = _parent(rel)
        suite = _base(suite_rel)
        run_rel = _parent(suite_rel)
        run = _base(run_rel)
        issues = []
        if run == model:
            tag = "plain"
        elif run.startswith(model + "_"):
            tag = run[len(model) + 1:]
        else:
            tag = run                           # <root>/<suite>/<model>: the root is the run
        base, tag_seed = tag_base(tag)
        gen = self.tree.pruned.get(f"{rel}/gen", [])
        seeds = sorted({int(m.group(1)) for n in gen for m in [_SHARD_SEED.search(n)] if m})
        if not seeds and tag_seed is not None:
            seeds = [tag_seed]
        dataset, split = self.vocab.suite_info(suite)
        abs_dir = self.tree.abs(rel)
        first = self.ad.launch_first_n(os.path.join(self.tree.abs(suite_rel), "pilot.log"))
        qrange = f"first{first}" if first else "all"
        st = self.ad.settings(abs_dir)
        arms_txt = _read_text(os.path.join(abs_dir, "arms.txt")) if "arms.txt" in kids else ""
        arms = self.ad.parse_arms(arms_txt) if arms_txt else {}
        part = M.partition(model, dataset, split, seeds, qrange)
        q = self.qset(model, dataset, split, qrange)
        params = {"arms": arms, "seeds": seeds, "settings": st.get("key"), "tag": tag}
        aid = M.arrow_id("generate", [q], params, part)
        nid = M.output_id(aid, "answers")
        census = f"{rel}/census.parquet"
        timing = self.ad.timing(abs_dir) or {}
        if "census.parquet" in kids:
            status = "legacy" if st.get("legacy") else "ok"
            if st.get("legacy"):
                issues.append("no LightEval results json: settings cannot be read back")
        elif self.running(self.tree.abs(run_rel)) or self.running(abs_dir):
            status = "running"
        else:
            status = "partial"
            issues.append("no census.parquet (in progress elsewhere or stopped)")
        if st.get("error"):
            issues.append(f"settings: {st['error']}")
        first_t, last_t, size = self.span(suite_rel)
        metrics = {"arms": len(arms), "seeds": seeds}
        if self.count_rows and "census.parquet" in kids:
            metrics["census_rows"] = census_rows(self.tree.abs(census))
        if timing.get("seconds") is not None:
            metrics["wall_seconds"] = timing["seconds"]
        if st.get("max_new_tokens"):
            metrics["max_new_tokens"] = st["max_new_tokens"]
        if st.get("decode"):
            metrics["decode"] = st["decode"]
        machine = self.machine_of(st.get("venv"))
        node = M.Node(id=nid, kind="answers", label=f"{run}/{suite}", partition=part, arms=sorted(arms),
                      machine=machine, paths=[rel] + ([census] if census in self.tree.files else []), size=size,
                      created=log_iso(timing.get("start"), self.tz) or iso(first_t),
                      updated=iso(self.mtime(census)) or iso(last_t), status=status, metrics=metrics, issues=issues,
                      group=M.h(["answers", _base(_parent(run_rel)), model, dataset, split, base]),
                      setting=S.answers_fields(abs_dir, self.tree.root, arms, f"{rel}/arms.txt", self.model_table,
                                                parse_arms=self.ad.parse_arms))
        self.g.add_node(node)
        unit = f"attpatt-{st.get('decode') or 'sample'}-{model}-{suite}" + ("" if tag == "plain" else f"-{tag}")
        self.g.add_arrow(M.Arrow(id=aid, type="generate", inputs=[q], outputs=[nid], params=params,
                                 script=f"launcher run (unit {unit})", unit=unit,
                                 start=log_iso(timing.get("start"), self.tz), end=log_iso(timing.get("end"), self.tz),
                                 status="running" if status == "running" else ("partial" if status == "partial" else "ok")))
        self.g.add_event(node.updated if status in ("ok", "legacy") else node.created, "node", nid, node.label)
        self.g.add_event(log_iso(timing.get("start"), self.tz), "arrow_start", aid, node.label)
        self.g.add_event(log_iso(timing.get("end"), self.tz), "arrow_end", aid, node.label)
        self.claim(suite_rel)
        self.answers_by_suite[suite_rel].append(nid)
        self.answers_by_key[(model, suite, tag)] = nid

    # ------------------------------------------------------------------ prefill / ptail
    def scan_prefill(self) -> None:
        for rel in sorted(self.tree.dirs):
            if self.is_claimed(rel):
                continue
            kids = self.tree.dirs[rel]
            logs = [k for k in kids if _LOG.match(k)]
            sub = [k for k in kids if f"{rel}/{k}" in self.tree.dirs
                   and any(x.startswith("rescore_") and x.endswith(".parquet") for x in self.tree.dirs[f"{rel}/{k}"])]
            if not logs and not sub:
                continue
            if rel == "":
                continue
            self.prefill_dir(rel, logs, sub)

    def prefill_dir(self, rel: str, logs: list[str], sub: list[str]) -> None:
        name = _base(rel)
        model = _LOG.match(logs[0]).group(1) if logs else sub[0]
        rows = [f for k in sub for f in self.tree.dirs[f"{rel}/{k}"] if f.startswith("rescore_") and f.endswith(".parquet")]
        tails = [_tail_line(os.path.join(self.tree.abs(rel), lg)) for lg in logs]
        done = bool(tails) and all(t == "done" for t in tails)
        issues = []
        hist = any(p.startswith("failed") or p.startswith("old_failed") for p in rel.split("/")[:-1])
        if done and rows:
            status = "ok"
        elif done:
            status = "failed"
            issues.append("log ends in done but no rescore rows were written")
        elif self.running(self.tree.abs(rel)) or any(name in c for c in self.cmd):
            status = "running"
        else:
            status = "partial"
            issues.append("log does not end in done")
        if hist:
            status = "failed"
            issues.append("kept in a failed-history directory")
        first_t, last_t, size = self.span(rel)
        self.claim(rel)
        pset = S.prefill_fields(self.tree.abs(rel), self.tree.root, logs)
        if "__" in name:
            suite_rel = name.replace("__", "/")
            inputs = self.answers_by_suite.get(suite_rel)
            if not inputs:
                inputs = [self.placeholder_answers(suite_rel, model)]
            src = self.g.nodes[inputs[0]]
            part = dict(src.partition)
            metrics = {"rescore_files": len(rows)}
            if self._want_check(rel) and status in ("ok", "partial"):
                status = self._check_prefill(rel, src, status, metrics, issues)
            params = {"dir": name, "base": _parent(rel)}      # the same run prefilled under two bases = two nodes
            aid = M.arrow_id("prefill", inputs, params, part)
            nid = M.output_id(aid, "prefill")
            self.g.add_node(M.Node(id=nid, kind="prefill", label=name, partition=part, arms=list(src.arms),
                                   machine=self.machine, paths=[rel], size=size, created=iso(first_t), updated=iso(last_t),
                                   status=status, metrics=metrics, issues=issues,
                                   group=M.h(["prefill", src.group]), setting=pset))
            self.g.add_arrow(M.Arrow(id=aid, type="prefill", inputs=list(inputs), outputs=[nid], params=params,
                                     script="prefix rescore (answer prefill)", status="ok" if status == "ok" else status))
            self.prefill_by_rel[rel] = nid
            if self._prefer(rel, self.prefill_by_name.get(name)):
                self.prefill_by_name[name] = nid
        else:
            m, _suite, dataset, split = self.cell_of(name)
            m = m or model
            part = M.partition(m, dataset, split or "train", [], "all")
            q = self.qset(m, dataset, split or "train")
            aid = M.arrow_id("ptail", [q], {"dir": rel}, part)
            nid = M.output_id(aid, "ptail")
            if not split:
                issues.append("split not in the name: train assumed")
            top = rel.split("/")[0]
            self.g.add_node(M.Node(id=nid, kind="ptail", label=rel, partition=part, machine=self.machine, paths=[rel],
                                   size=size, created=iso(first_t), updated=iso(last_t), status=status,
                                   metrics={"rescore_files": len(rows)}, issues=issues,
                                   group=M.h(["ptail", top]), setting=pset))
            self.g.add_arrow(M.Arrow(id=aid, type="ptail", inputs=[q], outputs=[nid], params={"dir": rel},
                                     script="prompt features (prefill of the prompt)", edge_source="convention",
                                     status="ok" if status == "ok" else status))
            self.ptail_by_root[_parent(rel)].append(nid)
            self.prefill_by_rel[rel] = nid
        self.g.add_event(iso(last_t), "node", nid, name)

    def _want_check(self, rel: str) -> bool:
        c = self.check_prefill
        return bool(c) and (c is True or rel in c)

    def _check_prefill(self, rel: str, src: M.Node, status: str, metrics: dict, issues: list) -> str:
        """rows vs the answers they describe (flowgraph.prefill_check); returns the node status"""
        from . import prefill_check
        ans_dir = self.tree.abs(src.paths[0]) if src.status != "foreign" and src.paths else ""
        r = prefill_check.check(self.tree.abs(rel), ans_dir)
        metrics["prefill_check"] = {k: r[k] for k in ("verdict", "rows", "answers", "matched", "tie_tolerated",
                                                      "mismatched", "extra", "missing", "cut", "examples", "reason")}
        v = r["verdict"]
        if v == "mismatch":
            issues.append(r["reason"])
            return "failed"
        if v == "partial":
            issues.append(f"rows match, but {r['reason']}")
            return "partial"
        if v in ("no_answers", "unknown"):
            issues.append(f"rows not checked against answers: {r['reason']}")
        return status

    def _prefer(self, rel: str, old_nid: str | None) -> bool:
        """for lookups by directory name: the configured prefill base (scheduler.prefill_root) wins, else the later
        base (date-stamped base names sort in time)"""
        if old_nid is None:
            return True
        pref = (self.cfg.get("scheduler") or {}).get("prefill_root")
        old_parent = _parent(self.g.nodes[old_nid].paths[0])
        new_parent = _parent(rel)
        if pref and (new_parent == pref) != (old_parent == pref):
            return new_parent == pref
        return new_parent > old_parent

    def placeholder_answers(self, suite_rel: str, model: str) -> str:
        nid = M.plain_id("answers", "missing", suite_rel)
        if nid not in self.g.nodes:
            parts = suite_rel.split("/")
            suite = parts[-1]
            run = parts[-2] if len(parts) > 1 else ""
            dataset, split = self.vocab.suite_info(suite)
            tag = run[len(model) + 1:] if run.startswith(model + "_") else run
            base, seed = tag_base(tag)
            q = self.qset(model, dataset, split)
            part = M.partition(model, dataset, split, [seed] if seed is not None else [])
            self.g.add_node(M.Node(id=nid, kind="answers", label=f"{run}/{suite}", partition=part, status="foreign",
                                   paths=[suite_rel], issues=["answers directory not on this machine"],
                                   group=M.h(["answers", parts[0] if parts else "", model, dataset, split, base])))
            aid = M.arrow_id("generate", [q], {"missing": suite_rel}, part)
            self.g.add_arrow(M.Arrow(id=aid, type="generate", inputs=[q], outputs=[nid], params={"dir": suite_rel},
                                     status="foreign"))
        return nid

    # ------------------------------------------------------------------ router / routing / read
    def route_prefix(self, stem: str, model: str | None) -> str:
        if not model:
            return ""
        for alias in [model] + list(self.cfg.get("models", {}).get(model, []) or []):
            m = re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", stem)
            if m:
                return stem[:m.start()].rstrip("_")
        return ""

    def route_file(self, rel: str) -> None:
        stem = _base(rel)[: -len(".route.json")]
        self.claim(rel)
        try:
            d = _load_json(self.tree.abs(rel))
        except Exception as e:                              # noqa: BLE001
            self.unclassified(rel, f"route JSON does not parse: {type(e).__name__}")
            return
        model, suite, dataset, _split = self.cell_of(stem)
        seed = seed_in(stem)
        train = []
        for item in d.get("train_dirs") or []:
            for part_path in str(item).split("+"):
                if part_path:
                    train.append(self.resolve_prefill(part_path))
        train = sorted(set(train))
        rparams = {k: d.get(k) for k in ("candidates", "feature_set", "learner", "rule", "tau", "tau_grid", "fixed",
                                         "train_means", "train_seeds", "train_questions", "value_lower")}
        rparams["tau"] = "inf" if isinstance(d.get("tau"), float) and math.isinf(d["tau"]) else d.get("tau")
        rpart = M.partition(model, dataset, "train", [], "all")
        ra = M.arrow_id("train_router", train, rparams, rpart)
        rid = M.output_id(ra, "router")
        issues = []
        test_inputs = [self.g.nodes[i].label for i in train if self.g.nodes[i].partition.get("split") == "test"]
        if test_inputs:
            issues.append("trained on test-side data: " + ", ".join(test_inputs[:4]))
        if rparams["tau"] == "inf":
            issues.append("tau = inf: never inserts")
        prefix = self.route_prefix(stem, model)
        rset = S.route_fields(d, prefix, rel)
        router_label = f"router {prefix or 'frozen'} · {model or '?'} · {dataset or '?'}"
        mt = self.mtime(rel)
        if rid not in self.g.nodes:
            metrics = {k: v for k, v in rparams.items() if v is not None and k != "tau_grid"}
            self.g.add_node(M.Node(id=rid, kind="router", label=router_label, partition=rpart,
                                   arms=list(d.get("candidates") or []), machine=self.copied.get(rel.split("/")[0], self.machine),
                                   paths=[rel], created=iso(mt), updated=iso(mt), metrics=metrics, issues=issues,
                                   group=M.h(["router", model, dataset, prefix]), setting=rset))
            self.g.add_arrow(M.Arrow(id=ra, type="train_router", inputs=train, outputs=[rid], params=rparams,
                                     script="prefix router (fit on training prefill)"))
            self.g.add_event(iso(mt), "node", rid, router_label)
        else:
            r = self.g.nodes[rid]
            r.paths.append(rel)
            if mt and (r.created is None or iso(mt) < r.created):
                r.created = iso(mt)
        test_in = self.resolve_prefill(d["test_dir"]) if d.get("test_dir") else None
        inputs = [rid] + ([test_in] if test_in else [])
        tpart = M.partition(model, dataset, "test", [seed] if seed is not None else [], "all")
        ta = M.arrow_id("route", inputs, {"stem": stem}, tpart)
        tid = M.output_id(ta, "routing")
        choices = d.get("choices") or {}
        ins = [1 if any(v is not None for v in (c.values() if isinstance(c, dict) else [c])) else 0 for c in choices.values()]
        # the assignments written next to the route file: <stem>.route.assign.json, or <stem>.assign.json and per-seed
        # <stem>.assign_s11.json (method routers); <stem>[.route].missing.json
        side = [rel[:-5] + ".assign.json", rel[:-5] + ".missing.json"]
        side += sorted(_join(_parent(rel), k) for k in self.tree.dirs.get(_parent(rel), [])
                       if k.endswith(".json") and k.startswith((stem + ".assign", stem + ".missing")))
        paths = [rel] + [p for p in dict.fromkeys(side) if p in self.tree.files]
        for p in paths:
            self.claim(p)
            self.routing_by_path[p] = tid
        self.g.add_node(M.Node(id=tid, kind="routing", label=stem, partition=tpart, arms=list(d.get("candidates") or []),
                               machine=self.copied.get(rel.split("/")[0], self.machine), paths=paths, created=iso(mt),
                               updated=iso(mt), metrics={"questions": len(choices), "insert_share": _mean(ins)},
                               group=M.h(["routing", rid]),
                               issues=[], setting=rset))
        self.g.add_arrow(M.Arrow(id=ta, type="route", inputs=inputs, outputs=[tid], params={"stem": stem},
                                 script="prefix router (route test questions)"))
        self.g.add_event(iso(mt), "node", tid, stem)
        self.routing_by_stem[stem] = tid
        if seed is not None:
            self.routing_index[(model, dataset, prefix, seed)] = tid

    def read_file(self, rel: str) -> None:
        stem = _base(rel)[: -len(".read.json")]
        self.claim(rel)
        try:
            d = _load_json(self.tree.abs(rel))
        except Exception as e:                              # noqa: BLE001
            self.unclassified(rel, f"read JSON does not parse: {type(e).__name__}")
            return
        model, suite, dataset, _split = self.cell_of(stem)
        seed = seed_in(stem)
        prefix = self.route_prefix(stem, model)
        inputs, sources, issues = [], {}, []
        routing = self.routing_by_stem.get(stem)
        if routing:
            sources[routing] = "structural"
        else:
            alt = _TEST_STEM.sub(lambda m: f"_testb{m.group(1)}", stem)
            routing = self.routing_by_stem.get(alt)
            if routing:
                sources[routing] = "convention"
        if routing:
            inputs.append(routing)
        else:
            issues.append("no route file found for this read")
        for r in self.routed:
            if not r.get("id") or r["id"] in sources:
                continue
            if routing and r.get("routing") == routing and r.get("routing_source") == "structural":
                inputs.append(r["id"])                  # the run's own log names this routing's assignment
                sources[r["id"]] = "structural"
            elif r.get("model") == model and r.get("dataset") == dataset and r.get("seed") == seed and \
                    r.get("prefix") == prefix:
                inputs.append(r["id"])
                sources[r["id"]] = "convention"
        if suite and seed is not None:
            tb = self.answers_by_key.get((model, suite, f"testb{seed}"))
            if tb:
                inputs.append(tb)
                sources[tb] = "convention"
        views = [d.get(v) for v in ("b0", "b1") if isinstance(d.get(v), dict)]
        rv, fv = _num(d.get("router_value")), _num(d.get("fixed_value"))
        metrics = {"router_value": rv, "fixed_value": fv,
                   "router_minus_fixed": round(rv - fv, 4) if rv is not None and fv is not None else None,
                   "insert_share": _mean([v.get("insert_share") for v in views]),
                   "base_acc": _mean([v.get("base_acc") for v in views]),
                   "router_acc": _mean([v.get("router_acc") for v in views]),
                   "questions": views[0].get("questions") if views else None,
                   "missing_routed_answers": d.get("missing_routed_answers")}
        metrics = {k: v for k, v in metrics.items() if v is not None}
        status = "ok"
        if (d.get("missing_routed_answers") or 0) > 0:
            status = "partial"
            issues.append(f"{d['missing_routed_answers']} routed answers missing")
        mt = self.mtime(rel)
        part = M.partition(model, dataset, "test", [seed] if seed is not None else [], "all")
        if inputs:
            aid = M.arrow_id("read", sorted(inputs), {"stem": stem}, part)
            nid = M.output_id(aid, "read")
        else:
            aid, nid = None, M.plain_id("read", self.source, rel)
        router = None
        if routing:
            ra = next((a for a in self.g.arrows.values() if routing in a.outputs), None)
            router = next((i for i in ra.inputs if self.g.nodes[i].kind == "router"), None) if ra else None
        self.g.add_node(M.Node(id=nid, kind="read", label=stem, partition=part, machine=self.copied.get(rel.split("/")[0], self.machine),
                               paths=[rel], size=self.tree.files[rel][0], created=iso(mt), updated=iso(mt), status=status,
                               metrics=metrics, issues=issues, arms=list(self.g.nodes[router].arms) if router else [],
                               group=M.h(["read", router or prefix, model, dataset]),
                               setting=S.read_fields(d, prefix, rel)))
        if aid:
            weakest = "convention" if "convention" in sources.values() else "structural"
            a = M.Arrow(id=aid, type="read", inputs=sorted(inputs), outputs=[nid], params={"stem": stem},
                        script="prefix router read", edge_source=weakest)
            a.params["edge_sources"] = sources
            self.g.add_arrow(a)
        self.g.add_event(iso(mt), "read", nid, stem)

    def recorded_routing(self, *dirs: str) -> str | None:
        """the routing whose route / assignment file a run's own logs name (launch log, environment, scripts directly in
        the run's directories), when the run's name does not follow the routing's name"""
        for d in dirs:
            for name in sorted(self.tree.dirs.get(d, [])):
                p = _join(d, name)
                if p not in self.tree.files or not name.endswith(_LOG_SUFFIX):
                    continue
                for m in _ROUTE_FILE.finditer(_read_text(self.tree.abs(p))):
                    ref = m.group(0)
                    for cand in (self._rel(ref), _join(d, ref)):
                        if cand in self.routing_by_path:
                            return self.routing_by_path[cand]
        return None

    def scan_routed(self) -> None:
        for r in self.routed:
            rel = r["rel"]
            run_rel = _parent(rel)
            run = _base(run_rel)
            suite = _base(rel)
            model = self.vocab.model_in(run)
            tag = run[len(model) + 1:] if model and run.startswith(model + "_") else run
            base, seed = tag_base(tag)
            prefix = base[:-1] if base.endswith("r") else base
            if prefix == "test":
                prefix = ""
            dataset, split = self.vocab.suite_info(suite)
            r.update(model=model, dataset=dataset, seed=seed, prefix=prefix, suite=suite)
            routing = self.routing_index.get((model, dataset, prefix, seed))
            source = "convention"
            if not routing:
                routing = self.recorded_routing(rel, run_rel)
                source = "structural"
            r.update(routing=routing, routing_source=source if routing else None)
            part = M.partition(model, dataset, split, [seed] if seed is not None else [])
            inputs = [routing] if routing else []
            aid = M.arrow_id("generate_routed", inputs, {"dir": rel}, part)
            nid = M.output_id(aid, "answers")
            first_t, last_t, size = self.span(rel)
            issues = [] if routing else ["routing for this run not found by name or in its logs (upstream not recorded)"]
            arms_txt = _read_text(os.path.join(self.tree.abs(rel), "arms.txt"))
            arms = self.ad.parse_arms(arms_txt) if arms_txt else {}
            status = "running" if self.running(self.tree.abs(run_rel)) else "ok"
            try:
                assign = _load_json(os.path.join(self.tree.abs(rel), "assign.json"))
                pairs = sum(len(v) for v in assign.values()) if isinstance(assign, dict) else None
            except Exception:                              # noqa: BLE001
                pairs = None
                issues.append("assign.json does not parse")
            self.g.add_node(M.Node(id=nid, kind="answers", label=f"{run}/{suite}", partition=part, arms=sorted(arms),
                                   machine=self.machine, paths=[rel], size=size, created=iso(first_t), updated=iso(last_t),
                                   status=status, metrics={"routed_pairs": pairs} if pairs is not None else {},
                                   issues=issues, group=M.h(["routed", model, dataset, prefix]),
                                   setting=S.answers_fields(self.tree.abs(rel), self.tree.root, arms, f"{rel}/arms.txt",
                                                            self.model_table, (self.tree.abs(run_rel),),
                                                            parse_arms=self.ad.parse_arms)))
            self.g.add_arrow(M.Arrow(id=aid, type="generate_routed", inputs=inputs, outputs=[nid], params={"dir": rel},
                                     script="routed test run", edge_source=source if routing else "convention",
                                     status="running" if status == "running" else "ok"))
            self.g.add_event(iso(last_t), "node", nid, f"{run}/{suite}")
            r["id"] = nid
            self.claim(rel)

    # ------------------------------------------------------------------ other JSON, parquet, leftovers
    def unclassified(self, rel: str, why: str) -> str:
        nid = M.plain_id("unclassified", self.source, rel)
        first_t, last_t, size = self.span(rel)
        self.g.add_node(M.Node(id=nid, kind="unclassified", label=rel, paths=[rel], size=size, created=iso(first_t),
                               updated=iso(last_t), status="partial", issues=[why], machine=self.machine))
        self.claim(rel)
        return nid

    def scan_json(self) -> None:
        """probe / screen JSON files become their own nodes; other result JSON files deeper than a top-level
        directory's direct children are folded into one report node per directory when there are FOLD or more"""
        by_dir = collections.defaultdict(list)
        for rel in sorted(self.tree.files):
            if not rel.endswith(".json") or self.is_claimed(rel) or rel.count("/") > 4:
                continue
            by_dir[_parent(rel)].append(rel)
        for parent, rels in sorted(by_dir.items()):
            folded = []
            for rel in rels:
                size, mt = self.tree.files[rel]
                if size > MAX_JSON_BYTES:
                    folded.append(rel)
                    continue
                try:
                    d = _load_json(self.tree.abs(rel))
                except Exception as e:                      # noqa: BLE001
                    self.unclassified(rel, f"JSON does not parse: {type(e).__name__}")
                    continue
                if self.is_probe(d) or self.is_screen(d, _base(rel)) or rel.count("/") < 2:
                    self.json_node(rel, d, mt, size)
                else:
                    folded.append(rel)
            if len(folded) >= FOLD:
                self.report_dir(parent, folded)
            else:
                for rel in folded:
                    size, mt = self.tree.files[rel]
                    try:
                        d = _load_json(self.tree.abs(rel)) if size <= MAX_JSON_BYTES else {}
                    except Exception:                       # noqa: BLE001
                        d = {}
                    self.json_node(rel, d, mt, size)

    @staticmethod
    def is_probe(d) -> bool:
        return isinstance(d, dict) and isinstance(d.get("cells"), dict) and (
            any(isinstance(v, dict) and "dirs" in v for v in d["cells"].values()) or "probes" in d
            or "ptail_root" in d or "overhead_dir" in d)

    @staticmethod
    def is_screen(d, name: str) -> bool:
        return isinstance(d, dict) and (("pick" in d and "arms" in d) or "holdout_questions" in d or
                                        (name.endswith("_read.json") and isinstance(d.get("arms"), dict)))

    def report_dir(self, rel_dir: str, rels: list[str]) -> None:
        model, _suite, dataset, split = self.cell_of(rel_dir)
        ts = [self.tree.files[r][1] for r in rels]
        nid = M.plain_id("report", self.source, rel_dir)
        self.g.add_node(M.Node(id=nid, kind="report", label=rel_dir, partition=M.partition(model, dataset, split, []),
                               machine=self.machine, paths=[rel_dir] + rels[:20],
                               size=sum(self.tree.files[r][0] for r in rels), created=iso(min(ts)),
                               updated=iso(max(ts)), metrics={"files": len(rels)},
                               group=M.h(["report", rel_dir.split("/")[0]])))
        for r in rels:
            self.claim(r)
        self.g.add_event(iso(max(ts)), "node", nid, rel_dir)

    def scan_shards(self) -> None:
        """old layout: <experiment>/<model>__<suite>__shard<k>of<n>__s<seed>/ (details only, no census): one answers
        node per (directory, model, suite, seed)"""
        groups = collections.defaultdict(list)
        for rel in sorted(self.tree.pruned):
            m = SHARD_DIR.match(_base(rel))
            parent = _parent(rel)
            if not m or _base(parent) == "gen" or self.is_claimed(rel):
                continue
            groups[(parent, m.group(1), m.group(2), int(m.group(5)))].append(rel)
        for (parent, model_raw, suite, seed), rels in sorted(groups.items()):
            model = self.vocab.model_in(model_raw) or model_raw
            if suite in self.vocab.suites:
                dataset, split = self.vocab.suite_info(suite)
            else:
                _s, dataset, split = self.vocab.suite_in(suite)
                dataset = dataset or suite
                split = split or ("test" if self.ad.is_test_name(f"{parent}_{suite}") else "train")
            part = M.partition(model, dataset, split, [seed])
            q = self.qset(model, dataset, split)
            key = f"{parent}/{model_raw}__{suite}__s{seed}"
            aid = M.arrow_id("generate", [q], {"dir": key}, part)
            nid = M.output_id(aid, "answers")
            first_t, last_t, size = self.span(parent)
            # arms: the arms file up the tree (arms_shard<k>.txt / arms.txt), kept to the arms each shard ran
            setting = S.answers_fields(self.tree.abs(rels[0]), self.tree.root, {}, None, self.model_table,
                                       parse_arms=self.ad.parse_arms, shard_dirs=tuple(self.tree.abs(r) for r in rels))
            self.g.add_node(M.Node(id=nid, kind="answers", label=key, partition=part, machine=self.machine,
                                   paths=list(rels), created=iso(first_t), updated=iso(last_t), status="legacy",
                                   metrics={"shards": len(rels)}, issues=["LightEval shard layout: details only, no census"],
                                   group=M.h(["answers", parent.split("/")[0], model, dataset, split]), setting=setting))
            self.g.add_arrow(M.Arrow(id=aid, type="generate", inputs=[q], outputs=[nid], params={"dir": key},
                                     script="LightEval run (old layout)"))
            self.g.add_event(iso(last_t), "node", nid, key)
            for r in rels:
                self.claim(r)

    def cells_metrics(self, cells: dict) -> dict:
        out = {}
        for key, v in sorted(cells.items()):
            model, _suite, dataset, _split = self.cell_of(str(key))
            cid = f"{model or key}|{dataset or '?'}"
            if isinstance(v, dict):
                nums = shallow_numbers(v, 8)
                runs = v.get("runs")
                if isinstance(runs, dict):
                    for rk, rv in list(runs.items())[:24]:
                        if isinstance(rv, dict):
                            for mk in ("router_minus_fixed", "router_value", "value", "mean"):
                                if _num(rv.get(mk)) is not None:
                                    nums[f"{rk}.{mk}"] = rv[mk]
                                    break
                out[cid] = nums
        return out

    def json_node(self, rel: str, d, mt: float, size: int) -> None:
        name = _base(rel)
        model, _suite, dataset, split = self.cell_of(name)
        self.claim(rel)
        names = [model, dataset, _suite] + list((self.cfg.get("models") or {}).get(model, []) or [])
        names += [s for s, v in (self.cfg.get("suites") or {}).items() if (v or {}).get("dataset") == dataset]
        jset = S.json_fields(d, S.name_without_cell(name[:-5] if name.endswith(".json") else name,
                                                    [x for x in names if x], _base(_parent(rel))), rel)
        if self.is_probe(d):
            inputs = []
            for v in d["cells"].values():
                if isinstance(v, dict) and v.get("dirs"):
                    dirs = v["dirs"] if isinstance(v["dirs"], list) else str(v["dirs"]).split(",")
                    for p in dirs:
                        for pp in str(p).split("+"):
                            if pp.strip():
                                inputs.append(self.resolve_prefill(pp.strip()))
            for key in ("ptail_root", "overhead_dir"):
                if d.get(key):
                    r = self._rel(str(d[key]))
                    inputs.extend(self.ptail_by_root.get(r, []))
                    inputs.extend(self.probe_by_dir.get(r, []))
            inputs = sorted(set(inputs))
            if "probes" in d and model is None and isinstance(d.get("model"), str):
                model = self.vocab.model_in(d["model"]) or self.vocab.model_in(name)
            part = M.partition(model, dataset, split or "train", [], "all")
            metrics = shallow_numbers(d, 8)
            metrics["cells"] = self.cells_metrics(d["cells"])
            if isinstance(d.get("decision"), dict):
                metrics["decision"] = {k: v for k, v in d["decision"].items() if isinstance(v, (bool, int, float, str))}
            aid = M.arrow_id("probe", inputs, {"file": rel}, part)
            nid = M.output_id(aid, "probe")
            self.g.add_node(M.Node(id=nid, kind="probe", label=rel, partition=part, machine=self.machine,
                                   paths=[rel], size=size, created=iso(mt), updated=iso(mt), metrics=metrics,
                                   group=M.h(["probe", _parent(rel)]), setting=jset))
            if inputs:
                self.g.add_arrow(M.Arrow(id=aid, type="probe", inputs=inputs, outputs=[nid], params={"file": rel},
                                         script=f"probe ({name})"))
            self.probe_by_dir[_parent(rel)].append(nid)
            self.g.add_event(iso(mt), "node", nid, rel)
            return
        kind = "report"
        metrics = shallow_numbers(d)
        issues = []
        if self.is_screen(d, name):
            kind = "screen"
            arms = d.get("arms") if isinstance(d.get("arms"), dict) else {}
            for a, v in list(arms.items())[:24]:
                if isinstance(v, list) and v and _num(v[0]) is not None:
                    metrics[f"arm.{a}"] = v[0]
                elif isinstance(v, dict):
                    for mk in ("minus_no_insertion_pp", "mean", "gain"):
                        if _num(v.get(mk)) is not None:
                            metrics[f"arm.{a}"] = v[mk]
                            break
            issues.append("history without input paths: not linked")
        nid = M.plain_id(kind, self.source, rel)
        self.g.add_node(M.Node(id=nid, kind=kind, label=rel, partition=M.partition(model, dataset, split or (
            "train" if kind == "screen" else None), [], "all"), machine=self.machine, paths=[rel], size=size,
            created=iso(mt), updated=iso(mt), metrics=metrics, issues=issues,
            group=M.h([kind, _parent(rel), model, dataset]), setting=jset if kind == "screen" else {}))
        self.g.add_event(iso(mt), "node", nid, rel)

    def scan_parquet(self) -> None:
        dirs = collections.defaultdict(list)
        for rel in sorted(self.tree.files):
            if rel.endswith(".parquet") and not self.is_claimed(rel):
                dirs[_parent(rel)].append(_base(rel))
        for d, names in sorted(dirs.items()):
            if not d:
                continue
            if any(n.startswith("rescore_") for n in names):
                kind, why = "prefill", "rescore files outside a recognised prefill directory"
            elif any(n.startswith("census") or n.startswith("details") for n in names):
                kind, why = "answers", "census / details outside the run layout"
            else:
                continue
            model, _suite, dataset, split = self.cell_of(d)
            seed = seed_in(d)
            first_t, last_t, size = self.span(d)
            nid = M.plain_id(kind, self.source, d)
            self.g.add_node(M.Node(id=nid, kind=kind, label=d, partition=M.partition(model, dataset, split or (
                "test" if self.ad.is_test_name(d) else "train"), [seed] if seed is not None else []),
                machine=self.machine, paths=[d], size=size, created=iso(first_t), updated=iso(last_t), status="legacy",
                metrics={"files": len(names)}, issues=[why], group=M.h([kind, d.split("/")[0], model, dataset]),
                setting=S.answers_fields(self.tree.abs(d), self.tree.root, {}, None, self.model_table,
                                         parse_arms=self.ad.parse_arms) if kind == "answers" else {}))
            self.g.add_event(iso(last_t), "node", nid, d)
            self.claim(d)

    def scan_leftovers(self) -> None:
        residue = {}
        for top in self.tree.dirs.get("", []):
            if top in self.tree.files:
                if self.is_claimed(top):
                    continue
                if top.endswith(LOGISH):
                    self.note(top, ["log file"])
                else:
                    ext = os.path.splitext(top)[1] or "no extension"
                    self.unclassified(top, f"top-level file of an unrecognised type ({ext})")
                continue
            files = self.tree.under(top)
            claimed = [f for f in files if self.is_claimed(f)]
            left = [f for f in files if not self.is_claimed(f)]
            sub_claimed = any(c == top or c.startswith(top + "/") for c in self.claimed)
            if claimed or sub_claimed:
                if left:
                    residue[top] = len(left)
                continue
            exts = collections.Counter(os.path.splitext(f)[1] or "(none)" for f in left)
            big = {k: v for k, v in self.tree.big.items() if k == top or k.startswith(top + "/")}
            if left and all(f.endswith(LOGISH) for f in left) and not big:
                self.note(top, [f"only logs ({len(left)} files)"])
            elif not left and not big:
                self.unclassified(top, "empty directory (or only pruned gen / cache)")
            else:
                desc = ", ".join(f"{n} {e}" for e, n in exts.most_common(6))
                if big:
                    desc += f"; {len(big)} directories over the listing cap"
                self.unclassified(top, "no census / details / rescore / route / read / result JSON; contents: " + desc)
        self.g.meta["residue"] = residue
        self.g.meta["big_dirs"] = dict(sorted(self.tree.big.items()))

    def note(self, rel: str, issues: list[str]) -> None:
        nid = M.plain_id("note", self.source, rel)
        first_t, last_t, size = self.span(rel)
        self.g.add_node(M.Node(id=nid, kind="note", label=rel, paths=[rel], size=size, created=iso(first_t),
                               updated=iso(last_t), status="legacy", issues=issues, machine=self.machine,
                               group=M.h(["note"])))
        self.g.add_event(iso(last_t), "node", nid, rel)
        self.claim(rel)

    def run(self) -> M.Graph:
        self.scan_answers()
        self.scan_shards()
        self.scan_prefill()
        self.scan_routes_pre()
        self.scan_json()
        self.scan_parquet()
        self.scan_leftovers()
        self.g.meta.update({"source": self.source, "adapter": self.ad.source, "files_listed": len(self.tree.files)})
        self.g.sort_events()
        return self.g

    def scan_routes_pre(self) -> None:
        # routes first (routing index), then routed answers (need the index), then reads (need both)
        for rel in sorted(self.tree.files):
            if rel.endswith(".route.json"):
                self.route_file(rel)
        self.scan_routed()
        for rel in sorted(self.tree.files):
            if rel.endswith(".read.json"):
                self.read_file(rel)


def inventory(out_root: str, cfg: dict, adapter: Adapter | None = None, proc_cmdlines: list[str] | None = None,
              count_rows: bool = False, source: str = "out", check_prefill=False) -> M.Graph:
    """check_prefill: compare prefill rows with the answers they describe (flowgraph.prefill_check) for every
    prefill directory (True) or for the given directory rels (a set); a mismatch marks the node failed"""
    return Scanner(out_root, cfg, adapter, proc_cmdlines, count_rows, source, check_prefill).run()
