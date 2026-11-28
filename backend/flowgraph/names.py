"""Partition fields read from names: model, dataset / split (suite), seed, seed-free tag (for seed stacks).

All project vocabulary comes from the config (models and their short aliases, suites); nothing is hard-coded here."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


def _bounded(name: str) -> re.Pattern:
    return re.compile(r"(?<![a-z0-9])" + re.escape(name.lower()) + r"(?![a-z0-9])")


_SEED_PATTERNS = [
    re.compile(r"test[br]?(\d+)(?![0-9])"),          # testb11 / testr12 / test13
    re.compile(r"__run_s(\d+)__"),
    re.compile(r"_s(\d+)(?:__|$|/)"),               # router_scaleup ..._s0__suite, model_s1
    re.compile(r"\|(\d+)$"),                         # foreign-read keys frozen|m|suite|11
    re.compile(r"\|s(\d+)$"),
]


@dataclass
class Vocab:
    models: dict = field(default_factory=dict)       # canonical -> [aliases]
    suites: dict = field(default_factory=dict)       # suite -> {dataset, split}
    is_test: object = None                           # callable(name) -> bool

    def __post_init__(self) -> None:
        pairs = []
        for canon, aliases in self.models.items():
            pairs.append((canon, canon))
            for a in aliases or []:
                pairs.append((a, canon))
        self._models = sorted(((_bounded(n), c, len(n)) for n, c in pairs), key=lambda t: -t[2])
        self._suites = sorted(((_bounded(s), s, len(s)) for s in self.suites), key=lambda t: -t[2])
        ds = sorted({v["dataset"] for v in self.suites.values()}, key=len, reverse=True)
        self._datasets = [(_bounded(d), d) for d in ds]

    def model_in(self, text: str) -> str | None:
        t = text.lower()
        for rx, canon, _n in self._models:
            if rx.search(t):
                return canon
        return None

    def suite_in(self, text: str) -> tuple[str | None, str | None, str | None]:
        """(suite, dataset, split) of the first known suite in text, else (None, dataset, split guess)"""
        t = text.lower()
        for rx, s, _n in self._suites:
            if rx.search(t):
                v = self.suites[s]
                return s, v["dataset"], v["split"]
        for rx, d in self._datasets:
            m = rx.search(t)
            if m:
                rest = t[m.end():]
                split = "test" if rest.startswith("_test") else None
                return None, d, split
        return None, None, None

    def suite_info(self, suite: str) -> tuple[str | None, str]:
        if suite in self.suites:
            v = self.suites[suite]
            return v["dataset"], v["split"]
        split = "test" if self.is_test and self.is_test(suite) else "train"
        _s, dataset, _split = self.suite_in(suite)
        return dataset, split


def seed_in(text: str) -> int | None:
    for rx in _SEED_PATTERNS:
        m = rx.search(text)
        if m:
            return int(m.group(1))
    return None


_TAG_SEED = re.compile(r"^(.*?)(?:s(\d+))$")
_TEST_SEED = re.compile(r"^(.*?test[br]?)(\d+)$")
_ROUTED = re.compile(r"^(v\d+[a-z]*r)(\d+)$")


def tag_base(tag: str) -> tuple[str, int | None]:
    """seed-free part of a run tag and the seed it carries: p2s3 -> (p2, 3), testb11 -> (testb, 11),
    v4r11 -> (v4r, 11), r53 -> (r53, None)"""
    for rx in (_TEST_SEED, _ROUTED):
        m = rx.match(tag)
        if m:
            return m.group(1), int(m.group(2))
    m = _TAG_SEED.match(tag)
    if m and m.group(1):
        return m.group(1), int(m.group(2))
    return tag, None
