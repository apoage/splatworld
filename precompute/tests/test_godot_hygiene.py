"""T49: godot hygiene - gates must not leak scratch files into the shared user:// dir.

Skips without godot unless REQUIRE_GODOT=1 (require_flags semantics).
"""
import subprocess
from pathlib import Path

import pytest

from require_flags import resolve_godot, skip_godot_unless_required

REPO = Path(__file__).resolve().parents[2]
GODOT = resolve_godot()
USERDATA = Path.home() / ".local/share/godot/app_userdata/splat-relight"
needs_godot = pytest.mark.skipif(
    skip_godot_unless_required(GODOT), reason="godot binary absent (set REQUIRE_GODOT=1 to fail)")


def _run_script(name):
    """Run a headless gate; returns (Popen-pid, CompletedProcess-like). Godot is exec'd directly so pid == process id."""
    p = subprocess.Popen(
        [str(GODOT), "--path", str(REPO / "godot"), "--headless", "--script", f"res://relight/tools/{name}.gd"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out, _ = p.communicate(timeout=900)
    return p.pid, p.returncode, out


@needs_godot
def test_ply_loader_gate_leaves_no_scratch_file():
    for _ in range(2):
        pid, rc, out = _run_script("ply_loader_gate")
        assert rc == 0, out
        assert "OK:" in out, out
        leaked = sorted(p.name for p in USERDATA.glob(f"*{pid}*"))
        assert leaked == [] and not (USERDATA / "t37.vply").exists(), f"ply_loader_gate leaked {leaked}"


@needs_godot
def test_splat_studio_smoke_removes_its_autosave():
    for _ in range(3):
        pid, rc, out = _run_script("splat_studio_smoke")
        assert rc == 0, out
        assert "SPLAT_STUDIO_RESULT PASS" in out, out
        leaked = sorted(p.name for p in USERDATA.glob(f"splat_studio_{pid}_*"))
        assert leaked == [], f"splat_studio_smoke leaked {leaked}"


def test_every_tracked_tool_gd_has_tracked_uid():
    """T50: smoke.sh's `godot --import` writes <x>.gd.uid; each tracked tool script needs a tracked sibling."""
    out = subprocess.run(["git", "ls-files", "godot/relight/tools"], cwd=REPO, capture_output=True,
                         text=True, check=True).stdout.split()
    tracked = set(out)
    missing = sorted(f"{f}.uid" for f in tracked if f.endswith(".gd") and f"{f}.uid" not in tracked)
    assert missing == [], f"tracked .gd without tracked .uid: {missing}"


@needs_godot
def test_gates_concurrent_runs_do_not_interfere():
    """T50/A3-06: user:// is shared machine-wide; two simultaneous runs of each PID-scoped gate must both PASS."""
    for name in ("ply_loader_gate", "string_guard_gate"):
        procs = [subprocess.Popen(
            [str(GODOT), "--path", str(REPO / "godot"), "--headless", "--script", f"res://relight/tools/{name}.gd"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(2)]
        results = []
        for p in procs:
            out, _ = p.communicate(timeout=900)
            results.append((p.pid, p.returncode, out))
        for pid, rc, out in results:
            assert rc == 0 and not any(l.startswith("SCRIPT ERROR") for l in out.splitlines()), f"{name} pid {pid}: {out}"
            leaked = sorted(x.name for x in USERDATA.glob(f"*{pid}*"))
            assert leaked == [], f"{name} leaked {leaked}"
