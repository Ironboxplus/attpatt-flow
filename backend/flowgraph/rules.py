"""Rules the graph enforces (scheduler design 2.4).

Rule 2: selection only on training data.  screen, decide and train_router choose something; their inputs must all be
split = train.  A test-side node as their input is refused (the inventory also flags existing routers trained on
test-side prefill: scan_out.route_file)."""
from __future__ import annotations

SELECTION_ARROWS = ("screen", "decide", "train_router")


class RuleError(ValueError):
    pass


def _split(n) -> str | None:
    p = n.get("partition") if isinstance(n, dict) else getattr(n, "partition", {})
    return (p or {}).get("split")


def _label(n) -> str:
    return n.get("label") if isinstance(n, dict) else getattr(n, "label", "?")


def check_selection_inputs(arrow_type: str, inputs: list) -> None:
    if arrow_type not in SELECTION_ARROWS:
        return
    bad = [_label(n) for n in inputs if _split(n) == "test"]
    if bad:
        raise RuleError(f"{arrow_type} chooses on its inputs: test-side input refused ({', '.join(bad[:4])})")
