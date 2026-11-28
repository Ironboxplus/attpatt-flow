#!/usr/bin/env bash
# Read-only proof of the inventory on a real output tree: listing before, inventory twice, listing after.
# usage: readonly_check.sh WORK OUT_ROOT PYTHON ATTPATT_ROOT
# writes WORK/check/{before,after}.txt, inv1.json, inv2.json, diff.json, same.txt, rc; only WORK is written.
set -u
WORK="$1"; OUT="$2"; PY="$3"; AP="$4"
C="$WORK/check"
mkdir -p "$C"
export PYTHONPATH="$WORK/code" PYTHONDONTWRITEBYTECODE=1 ATTPATT_ROOT="$AP" OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 MKL_NUM_THREADS=4
run() { nice -n 19 "$PY" -m flowgraph "$@"; }
{
  echo "start $(date -u +%FT%TZ)"
  run snapshot "$OUT" --out "$C/before.txt"
  echo "before listed $(date -u +%FT%TZ)"
  run inventory --source out --root "$OUT" --config "$WORK/config.json" --count-rows --out "$C/inv1.json"
  echo "inventory 1 $(date -u +%FT%TZ)"
  run inventory --source out --root "$OUT" --config "$WORK/config.json" --count-rows --out "$C/inv2.json"
  echo "inventory 2 $(date -u +%FT%TZ)"
  run snapshot "$OUT" --out "$C/after.txt"
  echo "after listed $(date -u +%FT%TZ)"
  run snapdiff "$C/before.txt" "$C/after.txt" > "$C/diff.json"
  if cmp -s "$C/inv1.json" "$C/inv2.json"; then echo same > "$C/same.txt"; else echo differ > "$C/same.txt"; fi
  sha256sum "$C/inv1.json" "$C/inv2.json"
  echo "done $(date -u +%FT%TZ)"
} > "$C/log.txt" 2>&1
echo $? > "$C/rc"
