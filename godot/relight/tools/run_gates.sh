#!/usr/bin/env bash
# One-command Godot gate runner. FAIL if any gate exits nonzero, its log has a line starting
# `SCRIPT ERROR`, a case-insensitive `formatting` engine error (e.g. "String formatting error"), it
# times out, or its log lacks the success marker (`_RESULT PASS` or `] OK:`; an empty log fails).
# Env: GODOT_BIN (default ~/godot/godot, explicit never falls through), GODOT_PROJECT_DIR
#      (default <repo>/godot), GATES="a b" subset (default when UNSET: the six gates below;
#      GATES="" or whitespace-only names no gate = FAIL rc 1, nothing run),
#      GATE_TIMEOUT seconds per gate (positive integer, default 600; rc 124 = FAIL; 0 / negative /
#      non-numeric / empty is REJECTED with rc 2, never a silent "no timeout").
# Gate verdicts do not depend on the caller's env: the gate-override knobs the gates read
# (GATE_KNOBS below) are unset for every godot run. GATES is split without glob expansion.
# smoke_test validates the IMPORTER, not a stale cache: its asset's cached import is deleted and
# re-imported (`--import`) before the gate loads it (A5-16); a fresh import that cannot run FAILS the run.
# This regenerates the smoke_test import cache: a concurrent direct `godot --script
# res://relight/tools/smoke_test.gd` can fail transiently while it runs (R69-F4).
# Log dir is removed on PASS, kept and printed on FAIL.
# Usage: godot/relight/tools/run_gates.sh      (any cwd)
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
GODOT_BIN="${GODOT_BIN:-$HOME/godot/godot}"
PROJ="${GODOT_PROJECT_DIR:-$ROOT/godot}"
GATES="${GATES-smoke_test relight_smoke carpet_smoke splat_studio_smoke string_guard_gate ply_loader_gate}"
GATE_TIMEOUT="${GATE_TIMEOUT-600}"
case "$GATE_TIMEOUT" in
  ''|*[!0-9]*|0*) echo "run_gates: GATE_TIMEOUT must be a positive integer (seconds), got '$GATE_TIMEOUT'" >&2
                  echo "RUN_GATES_RESULT FAIL"; exit 2 ;;
esac
# Every env var the six default gates (and relight_env_sh.gd) read as a test override, plus the
# RELIGHT_* knobs of the wider tools dir. Ambient values must not flip a verdict (A5-15).
GATE_KNOBS=(SMOKE_ASSET SMOKE_MIN_COUNT RELIGHT_NO_ENV_SH CARPET_SMOKE_EMITTED_JSON
            CARPET_SMOKE_EXPECT_GODOT_POS RELIGHT_ASSET RELIGHT_LUMA_FLOOR)
UNSET_ARGS=()
for k in "${GATE_KNOBS[@]}"; do UNSET_ARGS+=(-u "$k"); done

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
notes=""
ran=0

# A5-16: drop the cached import of smoke_test's asset (the one named by DEFAULT_ASSET in the gate;
# SMOKE_ASSET is scrubbed above) and re-import it, so a broken GDGS importer fails the gate instead
# of load() silently reading a stale .godot/imported/*.res. Only that asset's cache entries go.
force_fresh_import() {
  local gd="$PROJ/relight/tools/smoke_test.gd" res src imp_file dest f
  res=$(sed -n 's/^const DEFAULT_ASSET := "\(res:\/\/[^"]*\)"[[:space:]]*\(#.*\)\{0,1\}$/\1/p' "$gd" 2>/dev/null | head -n1)
  [ -n "$res" ] || { notes+="run_gates: fresh import impossible: cannot find a plain-literal DEFAULT_ASSET in $gd"$'\n'; return 1; }
  # R72-1: the parsed path must be a real source file inside the project (a computed-string const would
  # parse as a bare prefix such as res://gs_assets/ and silently disable the fresh import).
  src="$PROJ/${res#res://}"
  [ -f "$src" ] || { notes+="run_gates: fresh import impossible: DEFAULT_ASSET $res is not an existing regular file under $PROJ"$'\n'; return 1; }
  imp_file="$src.import"
  if [ -f "$imp_file" ]; then
    for dest in $(sed -n 's/^dest_files=\[\(.*\)\]$/\1/p' "$imp_file" | tr -d '"' | tr ',' ' '); do
      case "$dest" in
        res://.godot/imported/*) f="$PROJ/${dest#res://}"; rm -f "$f" "${f%.*}.md5" ;;
      esac
    done
    # R69-F1: a FAILED import rewrites the .import as valid=false with no dest_files, and --import then skips
    # the unchanged source forever. Drop the .import itself so no failed import can poison the project
    # (Godot regenerates it; its uid may differ between runs, which is harmless: nothing references it).
    rm -f "$imp_file"
  fi
  env "${UNSET_ARGS[@]}" timeout "$GATE_TIMEOUT" "$GODOT_BIN" --path "$PROJ" --headless --import >"$LOGDIR/reimport.log" 2>&1 \
    || { notes+="run_gates: fresh import of $res failed (rc=$?, see $LOGDIR/reimport.log)"$'\n'; return 1; }
  # R72-1: a zero exit alone proves nothing; the import must have produced a .import with a dest_files entry.
  grep -q '^dest_files=\[".' "$imp_file" 2>/dev/null \
    || { notes+="run_gates: fresh import of $res produced no .import with dest_files (nothing was imported)"$'\n'; return 1; }
}

set -f   # GATES is split on whitespace only: no glob expansion of names like "*"
for g in $GATES; do
  ran=$((ran+1))
  log="$LOGDIR/$g.log"
  if [ "$g" = "smoke_test" ]; then force_fresh_import || overall=1; fi
  env "${UNSET_ARGS[@]}" timeout "$GATE_TIMEOUT" "$GODOT_BIN" --path "$PROJ" --headless --script "res://relight/tools/$g.gd" >"$log" 2>&1
  rc=$?
  se=$(grep -c '^SCRIPT ERROR' "$log")
  fm=$(grep -ci 'formatting' "$log")
  mk=$(grep -cE '_RESULT PASS|\] OK:' "$log")
  if [ "$rc" -ne 0 ] || [ "$se" -ne 0 ] || [ "$fm" -ne 0 ] || [ "$mk" -eq 0 ]; then overall=1; fi
  rows+=$(printf '%-22s %5s %14s %11s %7s' "$g" "$rc" "$se" "$fm" "$mk")$'\n'
done
set +f
if [ "$ran" -eq 0 ]; then echo "run_gates: no gate named in GATES - nothing ran" >&2; overall=1; fi

printf '%-22s %5s %14s %11s %7s\n' GATE EXIT SCRIPT_ERRORS FORMATTING MARKERS
printf '%s' "$rows"
printf '%s' "$notes"
if [ "$overall" -eq 0 ]; then rm -rf "$LOGDIR"; else echo "logs: $LOGDIR"; fi
if [ "$overall" -eq 0 ]; then echo "RUN_GATES_RESULT PASS"; else echo "RUN_GATES_RESULT FAIL"; fi
exit "$overall"
