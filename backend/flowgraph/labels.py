"""Chinese labels of the step descriptions the scanners write (one place).  The scanners keep writing their English
text; build.build moves it to Arrow.script_raw and puts the Chinese label into Arrow.script.  Unknown text is kept
as it is.  script_label is idempotent (a Chinese label maps to itself)."""
from __future__ import annotations

import re

# (pattern of the English text, Chinese label; {0} = the captured part)
SCRIPT_LABELS: list[tuple[str, str]] = [
    (r"launcher run \(unit (.+)\)", "启动器运行（unit {0}）"),
    (r"launcher run", "启动器运行"),
    (r"prefix rescore \(answer prefill\)", "前缀重打分（回答预填充）"),
    (r"prompt features \(prefill of the prompt\)", "prompt 特征（prompt 预填充）"),
    (r"prefix router \(fit on training prefill\)", "前缀 router（在训练集预填充上拟合）"),
    (r"prefix router \(route test questions\)", "前缀 router（给测试题分配插法）"),
    (r"prefix router read", "前缀 router 读数"),
    (r"routed test run", "按路由的测试运行"),
    (r"LightEval run \(old layout\)", "LightEval 运行（旧目录布局）"),
    (r"probe \((.+)\)", "探针（{0}）"),
]
_COMPILED = [(re.compile(p + r"\Z"), zh) for p, zh in SCRIPT_LABELS]


def script_label(text: str | None) -> str | None:
    if not text:
        return text
    for rx, zh in _COMPILED:
        m = rx.match(text)
        if m:
            return zh.format(*m.groups())
    return text


def label_arrows(g) -> None:
    """every arrow of a graph: script_raw = the scanner's text (kept once set), script = its Chinese label"""
    for a in g.arrows.values():
        if a.script and not a.script_raw:
            a.script_raw = a.script
        if a.script_raw:
            a.script = script_label(a.script_raw)
