"""Configuration: config.local.yaml (machine-specific, git-ignored) over config.example.yaml (placeholders).

YAML when PyYAML is importable, JSON otherwise (the remote copy is written as JSON by sync)."""
from __future__ import annotations

import json
import os

DEFAULTS = {
    "models": {}, "suites": {}, "cells": {"models": [], "datasets": []}, "machines": {}, "copied_from": {},
    "this_machine": "remote", "local_machine": "local", "test_names": [], "log_utc_offset_hours": 0,
    "remote": {}, "local": {},
}


def load(path: str | None) -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    if not path:
        return cfg
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if path.endswith(".json"):
        data = json.loads(text)
    else:
        import yaml  # type: ignore
        data = yaml.safe_load(text) or {}
    for k, v in data.items():
        cfg[k] = v
    return cfg


def find(start: str | None = None) -> str | None:
    """config.local.yaml in the repository root (two levels above this package), else None"""
    here = start or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for name in ("config.local.yaml", "config.local.json"):
        p = os.path.join(here, name)
        if os.path.isfile(p):
            return p
    return None
