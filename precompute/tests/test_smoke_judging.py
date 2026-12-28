"""T62 (A5-02): relight_smoke.gd must refuse non-finite / degenerate geometry, headless.

Real-godot tests: SKIP when the binary is absent unless REQUIRE_GODOT=1 (then FAIL).
Fixtures are tiny .vply files written under tmp_path only; no GPU, no assets/.
"""
import os
import re
import subprocess

import numpy as np
import pytest

from require_flags import resolve_godot, skip_godot_unless_required
from precompute.core import ply_io

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GODOT = resolve_godot()
needs_godot = pytest.mark.skipif(
    skip_godot_unless_required(GODOT), reason="godot binary absent (set REQUIRE_GODOT=1 to fail)")

N = 64


def _write_vply(path, **mut):
    rng = np.random.default_rng(7)
    g = ply_io.AssetGaussians(
        xyz=rng.normal(size=(N, 3)).astype(np.float32),
        scale=np.full((N, 3), -3.0, np.float32),
        rot=np.tile(np.array([1, 0, 0, 0], np.float32), (N, 1)),
        opacity=np.zeros(N, np.float32),
        albedo=np.full((N, 3), 0.5, np.float32),
        normal=np.tile(np.array([0, 0, 1], np.float32), (N, 1)),
        rough=np.full(N, 0.5, np.float32),
        trans=np.zeros(N, np.float32),
        label=np.zeros(N, np.uint8),
        emission=np.zeros((N, 3), np.float32),
    )
    for k, fn in mut.items():
        fn(getattr(g, k))
    ply_io.write_asset_ply(str(path), g)
    return path


def _run_relight_smoke(asset, tmp_path, extra_env=None):
    env = dict(os.environ)
    env.update({"SMOKE_ASSET": str(asset), "SMOKE_MIN_COUNT": "10", "TMPDIR": str(tmp_path)})
    env.update(extra_env or {})
    r = subprocess.run(
        [str(GODOT), "--headless", "--path", str(REPO / "godot"), "--script",
         "res://relight/tools/relight_smoke.gd"],
        capture_output=True, text=True, env=env, timeout=300)
    return r, r.stdout + r.stderr


def _kv(out, key):
    m = re.search(rf"{key}=(\S+)", out)
    return m.group(1) if m else None


@needs_godot
def test_relight_smoke_good_fixture_passes(tmp_path):
    p = _write_vply(tmp_path / "good.vply")
    r, out = _run_relight_smoke(p, tmp_path)
    assert r.returncode == 0, out
    assert "RELIGHT_SMOKE_RESULT PASS" in out
    assert "point_count=64" in out


@needs_godot
@pytest.mark.parametrize("name,mut,needle", [
    ("nan_x", {"xyz": lambda a: a.__setitem__((3, 0), np.nan)}, "non-finite 'x' at vertex 3"),
    ("nan_scale", {"scale": lambda a: a.__setitem__((5, 1), np.nan)}, "non-finite 'scale_1' at vertex 5"),
    ("neg_inf_scale", {"scale": lambda a: a.__setitem__((5, 1), -np.inf)}, "non-finite 'scale_1' at vertex 5"),
    ("nan_opacity", {"opacity": lambda a: a.__setitem__(6, np.nan)}, "non-finite 'opacity' at vertex 6"),
    ("inf_scale", {"scale": lambda a: a.__setitem__((5, 1), np.inf)}, "non-finite 'scale_1' at vertex 5"),
    ("nan_rot", {"rot": lambda a: a.__setitem__((7, 2), np.nan)}, "non-finite 'rot_2' at vertex 7"),
    ("zero_quat", {"rot": lambda a: a.__setitem__((9, slice(None)), 0.0)}, "non-finite derived geometry (scale/rot/pos overflow) at vertex 9 (field 'cov_xx')"),
    ("scale_200", {"scale": lambda a: a.__setitem__((11, 0), 200.0)},
     "non-finite derived geometry (scale/rot/pos overflow) at vertex 11 (field 'cov_xx')"),
    ("absurd_scale_20", {"scale": lambda a: a.__setitem__((11, 0), 20.0)},
     "1 splats with absurd scale (covariance diagonal"),
])
def test_relight_smoke_refuses_bad_geometry(tmp_path, name, mut, needle):
    p = _write_vply(tmp_path / f"{name}.vply", **mut)
    r, out = _run_relight_smoke(p, tmp_path)
    assert r.returncode == 1, out
    assert "RELIGHT_SMOKE_RESULT FAIL" in out
    assert "RELIGHT_SMOKE_RESULT PASS" not in out
    assert needle in out, out


# ---------------------------------------------------------------------------
# T62 A5-01 / A5-12: smoke.sh judges each Godot stage like run_gates.sh does.
# Dynamic: the REAL smoke.sh against the stub conda/godot of test_smoke_asset_load.
# ---------------------------------------------------------------------------
import time

from test_smoke_asset_load import _run_smoke



def test_stub_default_passes_with_markers(tmp_path):
    p, calls, _ = _run_smoke(tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "SMOKE OK" in p.stdout


def test_script_error_with_pass_marker_and_exit0_fails_smoke_sh(tmp_path):
    p, calls, _ = _run_smoke(tmp_path, STUB_SCRIPT_ERROR="1")
    assert p.returncode != 0, p.stdout
    assert "SMOKE OK" not in p.stdout
    assert "SMOKE FAILED at stage: godot_gate" in p.stdout
    assert "SCRIPT ERROR" in p.stdout


def test_script_error_in_relight_stage_fails(tmp_path):
    # smoke_test.gd stage clean, relight_smoke stage prints SCRIPT ERROR (+ PASS marker, rc 0)
    p, calls, _ = _run_smoke(tmp_path, STUB_SCRIPT_ERROR_ONLY="relight_smoke.gd")
    assert p.returncode != 0, p.stdout
    assert "SMOKE FAILED at stage: relight_asset_load" in p.stdout


def test_missing_marker_fails_smoke_sh(tmp_path):
    p, calls, _ = _run_smoke(tmp_path, STUB_NO_MARKER="1")
    assert p.returncode != 0, p.stdout
    assert "SMOKE OK" not in p.stdout
    assert "SMOKE FAILED at stage: godot_gate" in p.stdout
    assert "marker" in p.stdout


def test_hung_gate_times_out_and_fails_within_bound(tmp_path):
    t0 = time.time()
    p, calls, _ = _run_smoke(tmp_path, STUB_HANG="1", SMOKE_GATE_TIMEOUT="2")
    assert time.time() - t0 < 60
    assert p.returncode != 0, p.stdout
    assert "SMOKE OK" not in p.stdout
    assert "SMOKE FAILED at stage: godot_gate" in p.stdout
    assert "timed out" in p.stdout


@pytest.mark.parametrize("bad", ["0", "-1", "abc", ""])
def test_non_positive_gate_timeout_is_rejected(tmp_path, bad):
    p, calls, _ = _run_smoke(tmp_path, SMOKE_GATE_TIMEOUT=bad)
    assert p.returncode != 0, p.stdout
    assert "SMOKE_GATE_TIMEOUT" in p.stdout + p.stderr
    assert calls == []


def test_caller_relative_godot_and_conda_paths_work(tmp_path):
    # A5-12: GODOT_BIN/CONDA relative to the CALLER's cwd must be resolved before smoke.sh cds to the repo.
    callerdir = tmp_path / "caller"
    (callerdir / "bin").mkdir(parents=True)
    from test_smoke_asset_load import _CONDA_STUB, _GODOT_STUB
    for name, body in (("conda", _CONDA_STUB), ("godot", _GODOT_STUB)):
        f = callerdir / "bin" / name
        f.write_text(body)
        f.chmod(0o755)
    p, calls, _ = _run_smoke(tmp_path, caller_cwd=callerdir, GODOT_BIN="bin/godot", CONDA="bin/conda")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "SMOKE OK" in p.stdout
    assert len(calls) >= 2
