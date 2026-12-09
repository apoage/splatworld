"""T23: pin that precompute/smoke.sh (the build gate) loads the EXPORTED asset.vply
through the Godot relight importer, after export and before the success banner.
Static, no GPU/Godot needed."""
import re
from pathlib import Path

SMOKE = Path(__file__).resolve().parents[1] / "smoke.sh"


def _lines():
    return SMOKE.read_text().splitlines()


def _code_lines():
    return [(i, l) for i, l in enumerate(_lines()) if not l.lstrip().startswith("#")]


def _idx(pred):
    hits = [i for i, l in _code_lines() if pred(l)]
    return hits


def test_asset_load_runs_relight_smoke_on_scratch_asset():
    # T62: the stage goes through the judging helper godot_gate (which runs "$GODOT_BIN").
    gate = _idx(lambda l: "relight_smoke.gd" in l and l.lstrip().startswith("godot_gate "))
    assert len(gate) == 1, "smoke.sh must run relight_smoke.gd exactly once via godot_gate"
    # not tolerated as a failure-swallowing line
    line = _lines()[gate[0]]
    assert "||" not in line and "|| true" not in line
    assert not line.rstrip().endswith("&")
    # the helper is the only place that execs $GODOT_BIN for a script, and its only `||` records rc
    helper = [l for _, l in _code_lines() if '"$GODOT_BIN"' in l and "--script" in l]
    assert len(helper) == 1 and "|| rc=$?" in helper[0], helper


def test_asset_load_after_export_before_banner():
    gate = _idx(lambda l: "relight_smoke.gd" in l)[0]
    export = _idx(lambda l: "--stages train_base,export" in l)[0]
    banner = _idx(lambda l: "SMOKE OK" in l)[0]
    assert export < gate < banner


def test_asset_path_is_scratch_asset_not_built():
    gate = _idx(lambda l: "relight_smoke.gd" in l)[0]
    code = _code_lines()
    exports = [(i, l) for i, l in code if i < gate and "export SMOKE_ASSET=" in l]
    assert exports, "SMOKE_ASSET must be exported before the relight_smoke run"
    val = exports[-1][1]  # nearest preceding export is the one the gate sees
    # resolve ASSET_VPLY to its definition
    m = re.search(r'ASSET_VPLY="([^"]+)"', "\n".join(l for _, l in code))
    assert m, "ASSET_VPLY definition missing"
    path = m.group(1)
    assert "$ASSET_VPLY" in val or "${ASSET_VPLY}" in val
    assert "$BUILT_ROOT" in path and path.endswith("asset.vply")
    assert "assets/built" not in path and "assets/built" not in val
    # BUILT_ROOT itself must live under the .smoke scratch dir
    text = "\n".join(l for _, l in code)
    assert re.search(r'BUILT_ROOT="\$SCRATCH/built"', text)
    assert re.search(r'SCRATCH="\$REPO/\.smoke"', text)
    # missing scratch asset must trip the failure trap
    assert re.search(r'if \[ ! -f "\$ASSET_VPLY" \]', text)


def test_asset_load_is_fail_fast_and_counts_not_the_pxl_default():
    text = "\n".join(l for _, l in _code_lines())
    assert "set -Eeuo pipefail" in text
    # relight_smoke default min is 1e6 (hero scale); the 400-step smoke must override it
    gate = _idx(lambda l: "relight_smoke.gd" in l)[0]
    window = "\n".join(l for i, l in _code_lines() if gate - 6 <= i <= gate)
    assert "SMOKE_MIN_COUNT" in window


# ---------------------------------------------------------------------------
# Dynamic tests (T23-rework-1, R54 F1/F2/F3): run the REAL smoke.sh in a throwaway
# repo skeleton with stub conda + stub godot. The godot stub records argv and the
# SMOKE_* environment it was started with, so we assert what the gate really sees.
# ---------------------------------------------------------------------------
import os
import subprocess

import pytest

_CONDA_STUB = r"""#!/usr/bin/env bash
# fake conda: pytest stage = no-op; run.py stage = fabricate the scratch artifacts
args="$*"
case "$args" in
  *run.py*)
    out=""; asset=""
    while [ $# -gt 0 ]; do
      case "$1" in --out-root) out="$2";; --asset) asset="$2";; esac
      shift
    done
    mkdir -p "$out/$asset"
    : > "$out/$asset/train_base.ply"
    [ "${STUB_NO_VPLY:-}" = "1" ] || : > "$out/$asset/asset.vply"
    ;;
esac
exit 0
"""

_GODOT_STUB = r"""#!/usr/bin/env bash
# fake godot: log argv + SMOKE_* env; behave on demand for the named script.
# STUB_SCRIPT_ERROR=1 -> print a `SCRIPT ERROR` line but still print the marker and exit 0
# STUB_NO_MARKER=1    -> exit 0 with no success marker; STUB_HANG=1 -> sleep forever
script=""
for a in "$@"; do case "$a" in res://*) script="$a";; esac; done
{
  echo "CALL script=${script:-<none>}"
  echo "  SMOKE_ASSET=${SMOKE_ASSET-<unset>}"
  echo "  SMOKE_MIN_COUNT=${SMOKE_MIN_COUNT-<unset>}"
} >> "$STUB_LOG"
case "$script" in
  *relight_smoke.gd) [ "${STUB_FAIL_RELIGHT:-}" = "1" ] && exit 1; marker="RELIGHT_SMOKE_RESULT PASS" ;;
  *smoke_test.gd) [ "${STUB_FAIL_SMOKE_TEST:-}" = "1" ] && exit 1; marker="SMOKE_RESULT PASS" ;;
  *) marker="" ;;
esac
[ "${STUB_HANG:-}" = "1" ] && [ -n "$marker" ] && exec sleep 600
[ -n "${STUB_SCRIPT_ERROR_ONLY:-}" ] && case "$script" in *"$STUB_SCRIPT_ERROR_ONLY") echo "SCRIPT ERROR: probe";; esac
[ "${STUB_SCRIPT_ERROR:-}" = "1" ] && [ -n "$marker" ] && echo "SCRIPT ERROR: Invalid access to property or key 'missing'"
[ "${STUB_NO_MARKER:-}" = "1" ] && exit 0
[ -n "$marker" ] && echo "$marker"
exit 0
"""


def _run_smoke(tmp_path, caller_cwd=None, **env_extra):
    repo = tmp_path / "repo"
    (repo / "precompute").mkdir(parents=True)
    (repo / "assets" / "raw" / "pxl_144634").mkdir(parents=True)
    (repo / "godot" / "gs_assets").mkdir(parents=True)
    (repo / "precompute" / "smoke.sh").write_text(SMOKE.read_text())
    conda = tmp_path / "conda"
    godot = tmp_path / "godot"
    conda.write_text(_CONDA_STUB)
    godot.write_text(_GODOT_STUB)
    conda.chmod(0o755)
    godot.chmod(0o755)
    log = tmp_path / "stub.log"
    log.write_text("")
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "CONDA": str(conda),
        "GODOT_BIN": str(godot),
        "STUB_LOG": str(log),
    }
    env.update(env_extra)
    p = subprocess.run(
        ["bash", str(repo / "precompute" / "smoke.sh")],
        cwd=caller_cwd or repo, env=env, capture_output=True, text=True, timeout=120,
    )
    calls = []
    for chunk in log.read_text().split("CALL ")[1:]:
        lines = chunk.strip().splitlines()
        d = {"script": lines[0].split("=", 1)[1]}
        for l in lines[1:]:
            k, v = l.strip().split("=", 1)
            d[k] = v
        calls.append(d)
    return p, calls, repo


def _gate_call(calls):
    g = [c for c in calls if c["script"].endswith("relight_smoke.gd")]
    return g


def test_dynamic_gate_receives_scratch_asset_and_numeric_min_count(tmp_path):
    p, calls, repo = _run_smoke(tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "SMOKE OK" in p.stdout
    g = _gate_call(calls)
    assert len(g) == 1
    assert g[0]["SMOKE_ASSET"] == str(repo / ".smoke" / "built" / "pxl_144634" / "asset.vply")
    assert g[0]["SMOKE_MIN_COUNT"] == "10000"  # smoke default, NOT unset (=> 1e6 fallback)
    # stage 3 (smoke_test.gd) also still sees its own values
    st = [c for c in calls if c["script"].endswith("/smoke_test.gd")]
    assert len(st) == 1 and st[0]["SMOKE_MIN_COUNT"] == "10000"
    assert st[0]["SMOKE_ASSET"] == "res://gs_assets/smoke_train_base.ply"
    # order: data gate then importer gate
    scripts = [c["script"].rsplit("/", 1)[1] for c in calls if c["script"] != "<none>"]
    assert scripts == ["smoke_test.gd", "relight_smoke.gd"]


def test_dynamic_min_count_override_reaches_the_gate(tmp_path):
    p, calls, _ = _run_smoke(tmp_path, SMOKE_MIN_COUNT="12345")
    assert p.returncode == 0, p.stdout + p.stderr
    assert _gate_call(calls)[0]["SMOKE_MIN_COUNT"] == "12345"


def test_dynamic_gate_failure_fails_smoke_sh(tmp_path):
    # catches every exit-code swallow (|| true anywhere, if-wrapping, set +e)
    p, calls, _ = _run_smoke(tmp_path, STUB_FAIL_RELIGHT="1")
    assert p.returncode != 0
    assert "SMOKE OK" not in p.stdout
    assert "SMOKE FAILED at stage: relight_asset_load" in p.stdout
    assert len(_gate_call(calls)) == 1


def test_dynamic_missing_exported_asset_fails_without_running_gate(tmp_path):
    p, calls, _ = _run_smoke(tmp_path, STUB_NO_VPLY="1")
    assert p.returncode != 0
    assert "SMOKE OK" not in p.stdout
    assert "SMOKE FAILED at stage: relight_asset_load" in p.stdout
    assert _gate_call(calls) == []


def test_dynamic_stage3_failure_still_fails(tmp_path):
    p, calls, _ = _run_smoke(tmp_path, STUB_FAIL_SMOKE_TEST="1")
    assert p.returncode != 0
    assert _gate_call(calls) == []
