"""What a unit runs: `python -m flowgraph.sched.executor <arrow dir>`.

Reads <arrow dir>/params.json ({argv, env, cwd}; written by the scheduler, so the unit's command line carries no
parameters and no `$`), runs argv with env added to the environment in cwd, output to <arrow dir>/run.log, and writes
the exit code to <arrow dir>/rc (temp file + rename).  A missing rc after the unit ended = it never ran to the end."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time


def _write_rc(d: str, rc: int) -> None:
    tmp = os.path.join(d, ".rc.tmp")
    with open(tmp, "w") as f:
        f.write(f"{rc}\n")
    os.replace(tmp, os.path.join(d, "rc"))


def main(argv: list[str] | None = None) -> int:
    d = (argv if argv is not None else sys.argv[1:])[0]
    with open(os.path.join(d, "params.json"), encoding="utf-8") as f:
        p = json.load(f)
    env = dict(os.environ)
    env.update({k: str(v) for k, v in (p.get("env") or {}).items()})
    with open(os.path.join(d, "run.log"), "ab") as log:
        log.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC] start {p['argv']} in {p.get('cwd')}\n"
                  .encode())
        log.flush()
        try:
            rc = subprocess.call(p["argv"], cwd=p.get("cwd") or None, env=env, stdout=log, stderr=subprocess.STDOUT)
        except OSError as e:
            log.write(f"cannot start: {e}\n".encode())
            rc = 127
        log.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC] end rc {rc}\n".encode())
    _write_rc(d, rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
