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


# Code-inspection pins for the call sites (the DECISION itself is behaviour-tested by the headless
# perf_liveness_gate.gd below; the real-display repros are in the T67 / T67b hand-backs).
def test_harness_liveness_gate_pins():
    m = re.search(r"func _verify_render_path\(\).*?\n\n\n", GD, re.S)
    assert m, "_verify_render_path missing"
    body = m.group(0)
    assert "_comp_effect.shader.is_valid()" in body and "_comp_effect.pipeline.is_valid()" in body
    assert "RelightPass.dispatch_counts()" in body and "_dispatch_start" in body and "judge_liveness(" in body
    assert "ORBIT_FRAMES" in body and "PERF_MAX_FRAME_MS" in body
    # MIN-1: no reading of RelightPass/Bundle private state anywhere in the harness
    assert "RelightPass._states" not in GD and ".pipeline.is_valid()" not in body.split("judge_liveness(")[0].split("var end")[1]
    # the window-start sample exists, and the gate is actually CALLED, before any CARPET_PERF number
    assert "_dispatch_start = RelightPass.dispatch_counts()" in GD
    assert "\tif _authoritative:\n\t\tvar dead := _verify_render_path()" in GD
    proc = GD[GD.index("func _process"):GD.index("func _verify_render_path")]
    assert proc.index("_verify_render_path()") < proc.index('print("CARPET_PERF count')
    assert "_problems.append" in proc and "CARPET_PERF_INVALID" in proc
    assert "GaussianCompositorEffect.new()" in GD and "_comp_effect = " in GD
    fl = float(re.search(r"GPU_MS_PER_MSPLAT_FLOOR := ([\d.]+)", GD).group(1))
    assert 0.1 <= fl <= 0.65
    # NIT-6: an INVALID line must not carry a parsable frame time
    inv = [ln for ln in GD.splitlines() if "CARPET_PERF_INVALID" in ln and "print(" in ln]
    assert inv and all("frame-ms=" not in ln for ln in inv)
    # NIT-7: the detached-effect caveat is written down
    assert "cannot see an effect that is not attached" in GD


def test_relight_pass_exposes_read_only_dispatch_counter():
    rp = (ROOT / "godot" / "relight" / "relight_pass.gd").read_text()
    assert "static func dispatch_counts() -> Dictionary:" in rp
    run = rp[rp.index("static func run("):rp.index("static func _build(")]
    # incremented AFTER the pipeline call, i.e. only where run() really dispatches
    assert run.index("bundle.pipeline.call(") < run.index("_dispatch_counts[key] = ")


from require_flags import resolve_godot, skip_godot_unless_required

GODOT = resolve_godot()
needs_godot = pytest.mark.skipif(
    skip_godot_unless_required(GODOT), reason="godot binary absent (set REQUIRE_GODOT=1 to fail)")


@needs_godot
def test_liveness_decision_gate_headless():
    assert GODOT.exists(), "REQUIRE_GODOT=1 but godot binary missing"
    p = subprocess.run([str(GODOT), "--path", str(ROOT / "godot"), "--headless", "--script",
                        "res://relight/tools/perf_liveness_gate.gd"], capture_output=True, text=True, timeout=300)
    out = p.stdout + p.stderr
    assert p.returncode == 0, out
    assert "PERF_LIVENESS_RESULT PASS" in out and "SCRIPT ERROR" not in out, out


def test_matrix_script_error_with_rc0_and_pass_sentinel_fails(tmp_path):
    rc, txt = _run_matrix(tmp_path, 'echo "SCRIPT ERROR: boom"; ' + PASS_STUB)
    assert rc == 1 and "## rc=0" in txt and "SCRIPT ERROR: boom" in txt
    assert "MATRIX_RESULT FAIL n=6" in txt and "RUN_FAIL hero config=raw" in txt


def test_matrix_pass_sentinel_is_end_anchored(tmp_path):
    rc, txt = _run_matrix(tmp_path, 'echo "CARPET_PERF_RESULT PASSING_NOT"')
    assert rc == 1 and "MATRIX_RESULT FAIL n=6" in txt


@pytest.mark.parametrize("how", ["unset", "empty"])
def test_matrix_requires_tmpdir_no_tmp_fallback(tmp_path, how):
    """R88 MIN-1: TMPDIR unset OR empty exits 2 (like the other setup failures; bash's ${V:?} gives 1),
    names the cause, and writes nothing - not to $OUT, not to /tmp."""
    stub = tmp_path / "godot"
    stub.write_text("#!/usr/bin/env bash\n" + PASS_STUB + "\n")
    stub.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "TMPDIR"}
    if how == "empty":
        env["TMPDIR"] = ""
    out = tmp_path / "m.txt"
    env.update(OUT=str(out), GODOT_BIN=str(stub), GPU_WRAP="env", ONLY="^hero$", RUNS="1")
    before = set(Path("/tmp").glob("perf_matrix_run*"))
    p = subprocess.run(["bash", str(MATRIX)], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert "TMPDIR must be set" in p.stderr
    assert not out.exists() and not list(tmp_path.glob("perf_matrix_run*"))
    assert set(Path("/tmp").glob("perf_matrix_run*")) == before
    assert "/tmp" not in MATRIX.read_text().replace("no /tmp fallback", "")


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


def test_findings_doc_r84_minor_fixes():
    txt = (ROOT / "docs" / "2026-12-06-perf-remeasure.md").read_text()
    assert "whole matrix (66 runs)" in txt and "69 runs" not in txt
    assert "interpolated" in txt and "measured ≈ 7 ms" not in txt
    assert "x2 = T67 raw" in txt and "R75" in txt
    assert "1.0–1.6 ms/Mpt" not in txt and "1.3–2.4× beyond" not in txt


def test_findings_doc_harness_integrity_cites_dispatch_counts_not_private_state():
    """R88 MIN-2: the gate reads the public RelightPass.dispatch_counts() (T67b), not RelightPass._states."""
    txt = (ROOT / "docs" / "2026-12-06-perf-remeasure.md").read_text()
    sec = txt[txt.index("## Harness integrity"):txt.index("## Caveats")]
    assert "RelightPass._states" not in txt and "bundle built" not in sec
    assert "RelightPass.dispatch_counts()" in sec and "ORBIT_FRAMES" in sec
    assert "T67b" in sec.splitlines()[0]


def test_liveness_gate_missing_godot_under_require_fails_with_a_message_not_a_traceback():
    """R88 NIT: REQUIRE_GODOT=1 + missing binary -> an explicit assertion message (like test_run_gates.py),
    not a FileNotFoundError traceback out of subprocess.run."""
    env = {k: v for k, v in os.environ.items() if k not in ("REQUIRE_BLENDER", "REQUIRE_GODOT", "REQUIRE_CUDA")}
    env.update(REQUIRE_GODOT="1", GODOT_BIN="/nonexistent/godot_t74", PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", str(Path(__file__).parent),
         f"{__file__}::test_liveness_decision_gate_headless"],
        cwd=Path(__file__).parent, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
    out = p.stdout + p.stderr
    assert p.returncode == 1, out
    assert "REQUIRE_GODOT=1 but godot binary missing" in out, out
    assert "FileNotFoundError" not in out, out
