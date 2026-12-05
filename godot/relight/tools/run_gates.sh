#!/usr/bin/env bash
# One-command Godot gate runner. FAIL if any gate exits nonzero, its log has a line starting
# `SCRIPT ERROR`, a case-insensitive `formatting` engine error (e.g. "String formatting error"), it
# times out, or its log lacks the success marker (`_RESULT PASS` or `] OK:`; an empty log fails).
# Env: GODOT_BIN (default ~/godot/godot, explicit never falls through), GODOT_PROJECT_DIR
#      (default <repo>/godot), GATES="a b" subset (default when UNSET: the six gates below;
#      GATES="" or whitespace-only names no gate = FAIL rc 1, nothing run),
#      GATE_TIMEOUT seconds per gate (default 600; rc 124 = FAIL).
# Log dir is removed on PASS, kept and printed on FAIL.
# Usage: godot/relight/tools/run_gates.sh      (any cwd)
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
GODOT_BIN="${GODOT_BIN:-$HOME/godot/godot}"
PROJ="${GODOT_PROJECT_DIR:-$ROOT/godot}"
GATES="${GATES-smoke_test relight_smoke carpet_smoke splat_studio_smoke string_guard_gate ply_loader_gate}"

if [ ! -d "$PROJ/.godot" ]; then
  echo "run_gates: $PROJ/.godot is missing (project not imported)." >&2
  echo "  hint: 'cp -a <main>/godot/.godot $PROJ/.godot' or run '$GODOT_BIN --path $PROJ --headless --import'." >&2
  echo "RUN_GATES_RESULT FAIL"
  exit 2
fi
if [ ! -x "$GODOT_BIN" ]; then
  echo "run_gates: Godot binary not found/executable: $GODOT_BIN (set GODOT_BIN)" >&2
  echo "RUN_GATES_RESULT FAIL"
  exit 2
fi

LOGDIR="$(mktemp -d "${TMPDIR:-/var/tmp}/run_gates.XXXXXX")"
overall=0
rows=""
ran=0
for g in $GATES; do
  ran=$((ran+1))
  log="$LOGDIR/$g.log"
  timeout "${GATE_TIMEOUT:-600}" "$GODOT_BIN" --path "$PROJ" --headless --script "res://relight/tools/$g.gd" >"$log" 2>&1
  rc=$?
  se=$(grep -c '^SCRIPT ERROR' "$log")
  fm=$(grep -ci 'formatting' "$log")
  mk=$(grep -cE '_RESULT PASS|\] OK:' "$log")
  if [ "$rc" -ne 0 ] || [ "$se" -ne 0 ] || [ "$fm" -ne 0 ] || [ "$mk" -eq 0 ]; then overall=1; fi
  rows+=$(printf '%-22s %5s %14s %11s %7s' "$g" "$rc" "$se" "$fm" "$mk")$'\n'
done
if [ "$ran" -eq 0 ]; then echo "run_gates: no gate named in GATES - nothing ran" >&2; overall=1; fi

printf '%-22s %5s %14s %11s %7s\n' GATE EXIT SCRIPT_ERRORS FORMATTING MARKERS
printf '%s' "$rows"
if [ "$overall" -eq 0 ]; then rm -rf "$LOGDIR"; else echo "logs: $LOGDIR"; fi
if [ "$overall" -eq 0 ]; then echo "RUN_GATES_RESULT PASS"; else echo "RUN_GATES_RESULT FAIL"; fi
exit "$overall"
