#!/usr/bin/env bash
# T67 perf matrix driver (real display, one GPU job at a time via orch-res). Appends raw lines to $OUT.
# usage: OUT=file T67_DIR=dir perf_matrix.sh   (needs DISPLAY; scaling carpets under $T67_DIR)
# Every run records its exit code (`## rc=N`) and keeps `[carpet-perf]`, `CARPET_PERF*`, `ERROR`,
# `SCRIPT ERROR` and `*RESULT` lines. A run FAILS (recorded as `## RUN_FAIL ...`) on a nonzero rc,
# a missing (end-anchored) `CARPET_PERF_RESULT PASS`, any `SCRIPT ERROR` line even with rc 0, or a per-run timeout (rc 124/137); the matrix keeps going
# but the script exits 1 and ends the file with `MATRIX_RESULT FAIL n=<failed runs>` (else PASS).
# Knobs: GODOT_BIN (default ~/godot/godot), DISPLAY (default :0), RUN_TIMEOUT seconds per run
# (default 300; applied INSIDE the lease so queueing does not count), RUNS (default 3),
# ONLY=<regex on the cell label> to run a subset, GPU_WRAP (default `orch-res run gpu --`; tests stub it).
set -u
OUT=${OUT:?}; T=${T67_DIR:-/nonexistent}; PROJ="$(cd "$(dirname "$0")/../.." && pwd)"
GODOT_BIN=${GODOT_BIN:-$HOME/godot/godot}; export DISPLAY=${DISPLAY:-:0}
RUN_TIMEOUT=${RUN_TIMEOUT:-300}; RUNS=${RUNS:-3}; ONLY=${ONLY:-.}; GPU_WRAP=${GPU_WRAP:-orch-res run gpu --}
FAILS=0
# NIT-6: no /tmp fallback - the per-run scratch lives under $TMPDIR, which must be set to a directory.
if [ -z "${TMPDIR:-}" ]; then echo "perf_matrix: TMPDIR must be set (no /tmp fallback)" >&2; exit 2; fi
TMPD=$TMPDIR
[ -d "$TMPD" ] || { echo "perf_matrix: TMPDIR=$TMPD is not a directory" >&2; exit 2; }
run() { # label json config radius_mul
  local label=$1 json=$2 cfg=$3 rm=${4:-1}
  [[ $label =~ $ONLY ]] || return 0
  local r tmp rc
  for r in $(seq 1 "$RUNS"); do
    echo "## $label config=$cfg radius_mul=$rm run=$r" >> "$OUT"
    tmp=$(mktemp "$TMPD/perf_matrix_run.XXXXXX") || { echo "perf_matrix: mktemp failed" >&2; exit 2; }
    PERF_FPS_MIN=1 PERF_GPU_TIMING=1 PERF_CONFIG=$cfg PERF_RADIUS_MUL=$rm CARPET_PERF_REQUIRE_ASSET=1 CARPET_JSON=$json \
      $GPU_WRAP timeout -k 10 "$RUN_TIMEOUT" "$GODOT_BIN" --path "$PROJ" --script res://relight/tools/carpet_perf.gd > "$tmp" 2>&1
    rc=$?
    grep -E '^\[carpet-perf\]|^CARPET_PERF|ERROR|RESULT' "$tmp" >> "$OUT"
    echo "## rc=$rc" >> "$OUT"
    if [ "$rc" -ne 0 ] || ! grep -q '^CARPET_PERF_RESULT PASS$' "$tmp" || grep -q '^SCRIPT ERROR' "$tmp"; then
      FAILS=$((FAILS + 1))
      echo "## RUN_FAIL $label config=$cfg radius_mul=$rm run=$r rc=$rc$([ "$rc" -eq 124 ] || [ "$rc" -eq 137 ] && echo ' (timeout)')" >> "$OUT"
    fi
    rm -f "$tmp"
  done
}
for cfg in raw flat envsh trans flash all; do
  run hero res://gs_assets/perf_carpet_baseline.instances.json $cfg
  run budget res://gs_assets/perf_carpet_budget.instances.json $cfg
done
for n in 4 9 18 36; do for cfg in flat all; do run scale$n $T/carpet_$n.json $cfg; done; done
for rm in 2 4; do run budget-far res://gs_assets/perf_carpet_budget.instances.json flat $rm; done
if [ "$FAILS" -ne 0 ]; then echo "MATRIX_RESULT FAIL n=$FAILS" >> "$OUT"; exit 1; fi
echo "MATRIX_RESULT PASS" >> "$OUT"
