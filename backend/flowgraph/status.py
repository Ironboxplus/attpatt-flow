"""What is running now on the machine of the output tree (read only): active units and card use.

  units  systemctl list-units (active, name prefix from the config, default "attpatt-"): name + command line
  cards  nvidia-smi --query-gpu (a read-only query; no GPU work is started)
Paths of the output tree named in a unit's command line are given relative to the tree, so the web view can mark the
nodes they belong to as running."""
from __future__ import annotations

import datetime
import re
import subprocess


def _run(cmd: list[str], timeout: int = 20) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:                                      # noqa: BLE001
        return ""


def units(prefix: str = "attpatt-") -> list[dict]:
    out = []
    text = _run(["systemctl", "list-units", f"{prefix}*", "--no-legend", "--plain", "--state=active"])
    for line in text.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4 and parts[0].startswith(prefix):
            out.append({"unit": parts[0].removesuffix(".service"), "command": parts[4] if len(parts) > 4 else ""})
    return out


def is_task(unit: str, tool_prefix: str = "attpatt-flow-") -> bool:
    """an experiment task: a unit that produces data.  Not a task: any timer, and this tool's own units (web view,
    refresh, status, the scheduler loop) -- except the scheduler's arrow units, <tool prefix><12 hex>"""
    if unit.endswith(".timer"):
        return False
    if tool_prefix and unit.startswith(tool_prefix):
        return re.fullmatch(re.escape(tool_prefix) + r"[0-9a-f]{12}", unit) is not None
    return True


def cards() -> list[dict]:
    text = _run(["nvidia-smi", "--query-gpu=index,memory.used,memory.total,utilization.gpu",
                 "--format=csv,noheader,nounits"])
    out = []
    for line in text.splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) == 4 and p[0].isdigit():
            out.append({"card": int(p[0]), "mem_used_mib": int(float(p[1])), "mem_total_mib": int(float(p[2])),
                        "util": int(float(p[3]))})
    return out


def collect(out_root: str, prefix: str = "attpatt-", tool_prefix: str = "attpatt-flow-") -> dict:
    """running = experiment tasks only; services = this tool's own units and every timer (listed, never counted)"""
    root = out_root.rstrip("/") + "/"
    every = units(prefix)
    us = [u for u in every if is_task(u["unit"], tool_prefix)]
    services = [{"unit": u["unit"], "type": "timer" if u["unit"].endswith(".timer") else "service"}
                for u in every if not is_task(u["unit"], tool_prefix)]
    for u in us:
        rels = sorted({m.group(1).rstrip("/") for m in re.finditer(re.escape(root) + r"([^\s'\";>]+)", u["command"])})
        u["paths"] = rels
        m = re.search(r"card[_-]?(\d+)", u["unit"]) or re.search(r"card_chain\S*\s+-\s+(\d+)", u["command"])
        u["card"] = int(m.group(1)) if m else None
        u["command"] = u["command"].replace(root, "<out>/")[:400]
    return {"time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "running": us, "services": services, "cards": cards()}
