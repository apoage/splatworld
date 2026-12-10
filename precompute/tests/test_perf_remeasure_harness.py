"""T67: display-free smoke for the perf re-measure harness + findings doc (no Godot window needed)."""
import importlib.util
import sys
import json
import re
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "godot" / "relight" / "tools"
_spec = importlib.util.spec_from_file_location("make_perf_carpet", TOOLS / "make_perf_carpet.py")
VAR = [{"id": "a", "path": "res://x_a"}, {"id": "b", "path": "res://x_b"}]
mpc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mpc)


@pytest.mark.parametrize("n", [1, 4, 9, 18, 36])
def test_generator_instance_count_and_variants(n):
    doc = mpc.build(n, VAR)
    assert len(doc["instances"]) == n
    ids = {v["id"] for v in doc["variants"]}
    assert ids == {"a", "b"}
    assert {i["variant"] for i in doc["instances"]} <= ids
    assert len({tuple(i["pos"]) for i in doc["instances"]}) == n  # no stacked instances


def test_generator_rejects_zero_and_writes_json(tmp_path):
    src = tmp_path / "v.json"
    src.write_text(json.dumps({"variants": VAR}))
    with pytest.raises(ValueError, match="count must be >= 1"):
        mpc.build(0, VAR)
    out = tmp_path / "c.json"
    assert mpc.main(["--count", "9", "--out", str(out), "--variants-from", str(src)]) == 0
    assert json.loads(out.read_text())["schema"] == "splat_carpet 1"
    assert mpc.main(["--count", "0", "--out", str(out), "--variants-from", str(src)]) == 2


def test_harness_declares_all_configs_and_default_is_july_flat():
    src = (TOOLS / "carpet_perf.gd").read_text()
    m = re.search(r"const CONFIGS := \[(.*?)\]", src)
    assert m, "CONFIGS const missing"
    cfgs = re.findall(r'"(\w+)"', m.group(1))
    assert cfgs == ["raw", "flat", "envsh", "trans", "flash", "all"]
    assert 'var _config := "flat"' in src
    for env in ("PERF_CONFIG", "PERF_GPU_TIMING", "PERF_RADIUS_MUL"):
        assert env in src


def test_findings_doc_has_required_sections():
    doc = ROOT / "docs" / "2026-12-06-perf-remeasure.md"
    assert doc.exists(), "findings doc missing"
    txt = doc.read_text()
    for h in ("## Environment", "## Commands", "## Results", "## Scaling", "## Conclusions"):
        assert h in txt, h
    assert "CARPET_PERF" in txt


# ---- T67-rework-1 (R75): the harness must not be able to lie ---------------------------------
import os
import subprocess

MATRIX = TOOLS / "perf_matrix.sh"
GD = (TOOLS / "carpet_perf.gd").read_text()


def _run_matrix(tmp_path, stub_body, timeout="30"):
    """Run perf_matrix.sh on ONE cell (ONLY=^hero$ ... config loop yields 6 hero cells) with a stub godot."""
    stub = tmp_path / "godot"
    stub.write_text("#!/usr/bin/env bash\n" + stub_body + "\n")
    stub.chmod(0o755)
    out = tmp_path / "matrix.txt"
    env = dict(os.environ, OUT=str(out), GODOT_BIN=str(stub), GPU_WRAP="env", ONLY="^hero$",
               RUNS="1", RUN_TIMEOUT=timeout, TMPDIR=str(tmp_path))
    p = subprocess.run(["bash", str(MATRIX)], env=env, capture_output=True, text=True, timeout=120)
    return p.returncode, out.read_text()


PASS_STUB = 'echo "CARPET_PERF count=1 frame-ms=3.0 fps=333"; echo "CARPET_PERF_RESULT PASS"'


def test_matrix_all_pass_exits_zero_and_records_rc(tmp_path):
    rc, txt = _run_matrix(tmp_path, PASS_STUB)
    assert rc == 0
    assert txt.count("## rc=0") == 6 and "MATRIX_RESULT PASS" in txt and "RUN_FAIL" not in txt


def test_matrix_nonzero_rc_with_error_lines_fails_and_keeps_them(tmp_path):
    body = ('echo "ERROR: No loader found for resource: res://x/gaussian_composite.glsl"; '
            'echo "CARPET_PERF_RESULT FAIL"; exit 1')
    rc, txt = _run_matrix(tmp_path, body)
    assert rc == 1
    assert "ERROR: No loader found" in txt and "CARPET_PERF_RESULT FAIL" in txt
    assert "## rc=1" in txt and "RUN_FAIL hero config=raw" in txt and "MATRIX_RESULT FAIL n=6" in txt


def test_matrix_keeps_script_error_lines(tmp_path):
    rc, txt = _run_matrix(tmp_path, 'echo "SCRIPT ERROR: Parse Error x"; ' + PASS_STUB)
    assert "SCRIPT ERROR: Parse Error x" in txt


def test_matrix_rc0_without_pass_sentinel_still_fails(tmp_path):
    rc, txt = _run_matrix(tmp_path, 'echo "CARPET_PERF count=1 frame-ms=1.7 fps=584"')
    assert rc == 1 and "MATRIX_RESULT FAIL" in txt


def test_matrix_hang_ends_as_recorded_timeout_fail(tmp_path):
    rc, txt = _run_matrix(tmp_path, "sleep 60", timeout="1")
    assert rc == 1
    assert "rc=124 (timeout)" in txt and "MATRIX_RESULT FAIL n=6" in txt


# Code-inspection pins for the render-path liveness gate (behaviour needs a real display; the
# real-display repro is in the T67-rework-1 hand-back).
def test_harness_liveness_gate_pins():
    m = re.search(r"func _verify_render_path\(\).*?\n\treturn bad\n", GD, re.S)
    assert m, "_verify_render_path missing"
    body = m.group(0)
    assert "_comp_effect.shader.is_valid()" in body and "_comp_effect.pipeline.is_valid()" in body
    assert "RelightPass._states" in body and "point_count > 0" in body
    assert "GPU_MS_PER_MSPLAT_FLOOR" in body and "PERF_MAX_FRAME_MS" in body
    # the gate runs before any CARPET_PERF number is printed and drives FAIL/exit via _problems
    proc = GD[GD.index("func _process"):GD.index("func _verify_render_path")]
    assert proc.index("_verify_render_path()") < proc.index('print("CARPET_PERF count')
    assert "_problems.append" in proc and "CARPET_PERF_INVALID" in proc
    assert "GaussianCompositorEffect.new()" in GD and "_comp_effect = " in GD
    # floor sits well below the cheapest measured real cell (~1.3 ms/Mpt) and above the broken run (0.05)
    fl = float(re.search(r"GPU_MS_PER_MSPLAT_FLOOR := ([\d.]+)", GD).group(1))
    assert 0.1 <= fl <= 0.65


def test_floor_logic_distinguishes_broken_run_from_real_cells():
    fl = float(re.search(r"GPU_MS_PER_MSPLAT_FLOOR := ([\d.]+)", GD).group(1))
    assert 0.069 / 1.452203 < fl                                      # R75 broken run: 0.069 ms @ 1.45M -> FAIL
    for gpu_ms, mpts in [(5.376, 2.405519), (3.527, 1.452203), (8.174, 5.76171), (1.895, 1.452203)]:
        assert gpu_ms / mpts >= fl                                    # real cells (incl. cheapest far-x4) pass


def test_findings_doc_range_and_no_unsupported_split():
    txt = (ROOT / "docs" / "2026-12-06-perf-remeasure.md").read_text()
    assert "7–14M" in txt and "13M is the far-camera upper end" in txt
    assert "9× headroom\" figure" in txt and "withdrawn" in txt
    assert "≈ 60% (≥ 2.1 ms) is count-bound" not in txt and "≈ 40% is raster" not in txt
    assert "single unexplained observation" in txt
    assert "2.152" not in txt and "1706" in txt
