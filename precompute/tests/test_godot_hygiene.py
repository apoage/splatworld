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
        _, rc, out = _run_script("ply_loader_gate")
        assert rc == 0, out
        assert "OK:" in out, out
        assert not (USERDATA / "t37.vply").exists(), "ply_loader_gate leaked user://t37.vply"


@needs_godot
def test_splat_studio_smoke_removes_its_autosave():
    for _ in range(3):
        pid, rc, out = _run_script("splat_studio_smoke")
        assert rc == 0, out
        assert "SPLAT_STUDIO_RESULT PASS" in out, out
        leaked = sorted(p.name for p in USERDATA.glob(f"splat_studio_{pid}_*"))
        assert leaked == [], f"splat_studio_smoke leaked {leaked}"
