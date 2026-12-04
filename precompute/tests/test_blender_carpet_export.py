"""End-to-end gates for the Blender carpet producer (M4 task 6) — the two-runner ones.

`bpy` is not importable from the conda env, so the addon itself can only be gated by
actually driving Blender: `blender --background --python blender/splat_carpet_export.py`.
These tests SKIP cleanly when Blender (or Godot) is absent; the in-process core gates in
test_carpet_export_core.py still run and still gate.

What each one proves:

  * gate 1 (contract validity): a headless parametric scatter over 2 variants emits a doc
    that passes the loader-mirroring validator AND — via the last test — loads in Godot's
    `carpet_smoke.gd` for real.
  * gate 2 (frame round-trip / ONE conversion): the emitted TRS must equal the pure-core
    scatter, i.e. raw BLENDER-frame values with NO conversion applied by the producer. The
    Godot half then asserts the loader lands instance 0 at an EXTERNALLY computed
    Godot-frame position (`CARPET_SMOKE_EXPECT_GODOT_POS`) derived here from the same
    core scatter. A producer that pre-converted would fail the first check and land at
    M·M·p == p instead of M·p in the second — the double-conversion catcher.
  * gate 3 (no heavy load): the export succeeds against a `.vply` whose BODY DOES NOT
    EXIST (header declares 1e6 vertices, file ends at end_header). Any attempt to read
    vertex data in Blender would raise on that file, so this is structural, not a comment.
  * fail-closed: an unresolvable variant exits NONZERO and writes nothing.
"""
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pytest

import require_flags
from precompute.core import ply_io, schema
from precompute.tools import carpet_export_core as core

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "blender" / "splat_carpet_export.py"
SNAP_BLENDER = Path("/snap/bin/blender")


def resolve_blender(env=None, which=shutil.which, fallback=SNAP_BLENDER):
    """Blender lookup: SPLAT_BLENDER (explicit, NEVER falls through if set) -> PATH -> snap.

    Returns a Path (may not exist: the caller decides skip vs fail)."""
    env = os.environ if env is None else env
    explicit = env.get("SPLAT_BLENDER")
    if explicit:
        return Path(explicit)
    found = which("blender")
    return Path(found) if found else fallback


def blender_required(env=None):
    """REQUIRE_BLENDER=1 turns 'Blender absent' from a silent skip into a FAILURE."""
    return (os.environ if env is None else env).get("REQUIRE_BLENDER") == "1"


BLENDER = resolve_blender()
GODOT = require_flags.resolve_godot()  # GODOT_BIN -> ~/godot/godot
GODOT_PROJECT = REPO / "godot"
GS_ASSETS = GODOT_PROJECT / "gs_assets"

# Under REQUIRE_BLENDER=1 nothing skips: every Blender test runs and dies on the missing binary,
# and test_blender_available_when_required names the cause.
needs_blender = pytest.mark.skipif(
    not BLENDER.exists() and not blender_required(),
    reason=f"Blender not installed at {BLENDER} (set REQUIRE_BLENDER=1 to fail instead)")
needs_godot = pytest.mark.skipif(
    require_flags.skip_godot_unless_required(GODOT),
    reason=f"Godot not installed at {GODOT} (set REQUIRE_GODOT=1 to fail instead)")

# The scatter arguments every test below shares, so the expected values can be recomputed
# from the pure core with no reference to the emitted file.
REGION_MIN, REGION_MAX, GROUND = (-8.0, -8.0), (8.0, 8.0), 0.0
COUNT, SEED = 8, 7
SCALE_RANGE = (0.9, 1.2)


def _write_tiny_asset(path, n):
    g = ply_io.AssetGaussians(
        xyz=np.zeros((n, 3), np.float32),
        scale=np.full((n, 3), -3.0, np.float32),
        rot=np.tile(np.array([1, 0, 0, 0], np.float32), (n, 1)),
        opacity=np.zeros(n, np.float32),
        albedo=np.full((n, 3), 0.5, np.float32),
        normal=np.tile(np.array([0, 0, 1], np.float32), (n, 1)),
        rough=np.full(n, 0.5, np.float32),
        trans=np.zeros(n, np.float32),
        label=np.ones(n, np.uint8),
    )
    ply_io.write_asset_ply(str(path), g)
    return str(path)


def _side(out_path) -> Path:
    """The sidecar the export writes beside the carpet `out_path` — `<stem>.metrics.json`,
    via the SAME derivation the code uses (`carpet_export_core.metrics_path_for`, pinned by
    test_carpet_export_core::test_sidecar_is_named_after_the_carpet)."""
    return Path(core.metrics_path_for(str(out_path)))


def _write_header_only_vply(path, n_declared=1_000_000):
    """Valid header, ZERO body bytes — see test_carpet_export_core for the rationale."""
    lines = ["ply", "format binary_little_endian 1.0", f"comment {schema.HEADER_COMMENT}",
             f"element vertex {n_declared}"]
    for name, t in schema.field_layout(0):
        lines.append(f"property {'float' if t == 'f4' else 'uchar'} {name}")
    lines.append("end_header\n")
    Path(path).write_bytes("\n".join(lines).encode("ascii"))
    return str(path)


def test_blender_available_when_required():
    if blender_required():
        assert BLENDER.exists(), (
            f"REQUIRE_BLENDER=1 but Blender not found at {BLENDER} "
            "(SPLAT_BLENDER -> PATH -> /snap/bin/blender)")


def test_resolve_blender_order():
    fb = Path("/nonexistent/snap")
    assert resolve_blender({"SPLAT_BLENDER": "/x/b"}, which=lambda n: "/p/blender", fallback=fb) == Path("/x/b")
    assert resolve_blender({}, which=lambda n: "/p/blender", fallback=fb) == Path("/p/blender")
    assert resolve_blender({}, which=lambda n: None, fallback=fb) == fb


def test_require_blender_flag():
    assert blender_required({"REQUIRE_BLENDER": "1"})
    assert not blender_required({"REQUIRE_BLENDER": "0"})
    assert not blender_required({})


def _run_blender_raw(script_args):
    argv = [str(BLENDER), "--background", "--python", str(SCRIPT), "--"] + list(script_args)
    return subprocess.run(argv, capture_output=True, text=True, timeout=300)


def _run_blender(variants, out, extra=(), godot_project=None):
    argv = ["--variants", ",".join(variants),
            f"--region={REGION_MIN[0]},{REGION_MIN[1]},{REGION_MAX[0]},{REGION_MAX[1]}",
            "--count", str(COUNT), "--seed", str(SEED), "--out", str(out),
            "--ground", str(GROUND),
            "--scale-range", f"{SCALE_RANGE[0]},{SCALE_RANGE[1]}"]
    if godot_project:
        argv += ["--godot-project", str(godot_project)]
    argv += list(extra)
    return _run_blender_raw(argv)


def _cleanup_targets(paths):
    """The subset of `paths` that DOES NOT EXIST YET, i.e. the only ones a test may unlink
    afterwards. Call BEFORE the test creates anything: unconditional cleanup of a shared,
    gitignored directory DELETES a pre-existing file that this suite never created.

    Every path this suite touches inside `godot/gs_assets/` is now PID-suffixed — including
    the metrics sidecar, which follows its carpet's name (`metrics_path_for`) instead of
    being one fixed name the owner's real exports also use. So the snapshot no longer has to
    carry a shared name, and the TOCTOU window it used to leave (the owner exporting into
    gs_assets/ between this snapshot and the `finally`) can no longer reach any file of
    ours."""
    return [p for p in paths if not p.exists()]


def test_cleanup_targets_spares_preexisting_files(tmp_path):
    """Gate for the above: a file that already existed must NOT be a cleanup target."""
    pre = tmp_path / "already_there.json"
    pre.write_text("{}")
    absent = tmp_path / "we_will_make_this.json"
    assert _cleanup_targets([pre, absent]) == [absent]


def _expected_scatter(variant_ids):
    """The BLENDER-frame instances the emitter must produce, from the pure core."""
    region = core.make_region(REGION_MIN, REGION_MAX, GROUND)
    return core.scatter_region(region, variant_ids, COUNT, SEED, scale_range=SCALE_RANGE)


@needs_blender
def test_headless_export_emits_the_contract_in_blender_frame(tmp_path):
    """GATE 1 + the producer half of GATE 2."""
    disk = [_write_tiny_asset(tmp_path / "leafy.vply", 5),
            _write_tiny_asset(tmp_path / "grassy.vply", 7)]
    out = tmp_path / "meadow.instances.json"
    proc = _run_blender(disk, out)
    assert proc.returncode == 0, proc.stderr
    assert "CARPET_EXPORT_RESULT PASS" in proc.stdout

    doc = json.loads(out.read_text())
    assert doc["schema"] == "splat_carpet 1"
    assert doc["frame"] == "blender_zup"
    assert [v["id"] for v in doc["variants"]] == ["leafy", "grassy"]   # first-seen order
    assert [v["path"] for v in doc["variants"]] == [os.path.realpath(p) for p in disk]
    assert core.validate_doc(doc, {"leafy": disk[0], "grassy": disk[1]}) == []

    # The ONE-CONVERSION invariant, producer side: emitted TRS == the pure-core scatter,
    # i.e. raw Blender-frame values. A pre-converting producer fails here.
    want = _expected_scatter(["leafy", "grassy"])
    got = doc["instances"]
    assert len(got) == len(want) == COUNT
    for w, g in zip(want, got):
        assert g["variant"] == w["variant"]
        assert g["pos"] == pytest.approx(w["pos"], abs=1e-5)
        assert g["yaw"] == pytest.approx(w["yaw"], abs=1e-5)
        assert g["scale"] == pytest.approx(w["scale"], abs=1e-5)
        assert g["seed"] == w["seed"]
        assert g["pos"][2] == pytest.approx(GROUND, abs=1e-6)   # Blender UP is Z

    side = json.loads(_side(out).read_text())
    assert side["ok"] and side["instance_count"] == COUNT
    assert side["variant_point_counts"] == {"leafy": 5, "grassy": 7}
    assert side["requested_count"] == COUNT and side["placed_count"] == COUNT

    # The export must REPORT the object counts it walked: only real tagged OBJECTS are
    # exported (no depsgraph / geometry-nodes / particle instances), so a scatter that
    # silently exports n=1 is only visible if the counts are printed.
    assert "scanned=%d tagged=%d hidden=0" % (COUNT, COUNT) in proc.stdout, proc.stdout


@needs_blender
def test_headless_export_never_reads_the_vply_body(tmp_path):
    """GATE 3, structurally: both variants' vertex bodies DO NOT EXIST on disk. The export
    must still succeed — proof Blender never loads splats (millions of them would choke it,
    and here there is nothing to load at all)."""
    disk = [_write_header_only_vply(tmp_path / "huge_a.vply"),
            _write_header_only_vply(tmp_path / "huge_b.vply", 2_000_000)]
    for p in disk:
        assert core.read_ply_header(p).data_offset == os.path.getsize(p)  # header IS the file
    out = tmp_path / "huge.instances.json"
    proc = _run_blender(disk, out)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    doc = json.loads(out.read_text())
    assert len(doc["instances"]) == COUNT
    side = json.loads(_side(out).read_text())
    assert side["over_budget"] is True          # 8 instances x >=1e6 declared splats
    assert side["variant_point_counts"] == {"huge_a": 1_000_000, "huge_b": 2_000_000}


@needs_blender
def test_headless_export_fails_closed_on_a_bad_variant(tmp_path):
    out = tmp_path / "nope.instances.json"
    proc = _run_blender([str(tmp_path / "absent.vply")], out)
    assert proc.returncode != 0
    assert "CARPET_EXPORT_RESULT FAIL" in proc.stdout
    assert not out.exists()
    assert not _side(out).exists()
    # `_side(out)` derives its expected sidecar name from the SAME code under test, so on its
    # own it would still pass if the derivation regressed AND a stray sidecar landed under a
    # DIFFERENT name. A directory-level sweep catches that: on this fail-closed path nothing
    # should have been written under tmp_path at all.
    assert not any(tmp_path.glob("*metrics*.json"))


# Every failure mode of the CLI, and the ONE invariant that must hold across all of them:
# non-zero exit <=> a `CARPET_EXPORT_RESULT FAIL` line. Both halves matter — an escaping
# exception makes Blender print a traceback and STILL EXIT 0 (a caller checking the exit
# code records success), while a bare `return 1` with no sentinel defeats a caller that
# greps stdout. Either way a re-export can silently leave the PREVIOUS carpet in place.
# Each case also pins the DIAGNOSTIC: the catch-all in main() is what guarantees the
# invariant, but a bad `--yaw-range` must still be reported AS a bad --yaw-range, not as an
# "unexpected ValueError" traceback.
_CLI_FAILURES = [
    (["--yaw-range=xx,1"], "--yaw-range wants 2 comma-separated NUMBERS", "yaw-range non-numeric"),
    (["--scale-range=abc,1"], "--scale-range wants 2 comma-separated NUMBERS", "scale-range non-numeric"),
    (["--yaw-range=1"], "--yaw-range wants 2 comma-separated numbers", "yaw-range wrong arity"),
    (["--region=nope"], "--region wants min_x,min_y,max_x,max_y", "region non-numeric"),
    (["--region=0,0,1"], "--region wants min_x,min_y,max_x,max_y", "region wrong arity"),
    # `--proxy-size` was the one numeric option nothing validated: argparse's bare
    # `type=float` accepts nan/inf, and since the value never reaches the scatter it flowed
    # straight into the metrics sidecar as a literal `NaN` — invalid JSON (Godot's
    # JSON.parse_string / jq / strict JS all reject it) — with rc=0 and PASS. Every other
    # non-finite value is already caught downstream; these three were not.
    (["--proxy-size", "nan"], "--proxy-size wants a finite POSITIVE", "proxy-size nan"),
    (["--proxy-size", "inf"], "--proxy-size wants a finite POSITIVE", "proxy-size inf"),
    (["--proxy-size", "0"], "--proxy-size wants a finite POSITIVE", "proxy-size zero"),
    # `--min-dist` was the OTHER unvalidated `type=float`, and it failed OPEN rather than
    # loudly: `scatter_region` builds its spacing grid only `if min_dist > 0.0`, and both
    # `nan > 0.0` and `-5 > 0.0` are False, so the spacing request was silently DROPPED.
    # See test_min_dist_nan_no_longer_silently_disables_spacing for the reproduction.
    (["--min-dist", "nan"], "--min-dist wants a finite NON-NEGATIVE", "min-dist nan"),
    (["--min-dist", "-5"], "--min-dist wants a finite NON-NEGATIVE", "min-dist negative"),
    (["--min-dist", "inf"], "--min-dist wants a finite NON-NEGATIVE", "min-dist inf"),
]


@needs_blender
@pytest.mark.parametrize("extra,needle,label", _CLI_FAILURES, ids=[c[2] for c in _CLI_FAILURES])
def test_headless_export_fails_closed_on_a_malformed_cli_value(tmp_path, extra, needle, label):
    disk = [_write_tiny_asset(tmp_path / "v.vply", 5)]
    out = tmp_path / "carpet.instances.json"
    out.write_text('{"stale": true}')          # a PREVIOUS carpet, as in a re-export
    proc = _run_blender(disk, out, extra=extra)
    assert proc.returncode != 0, "%s exited 0 (traceback-only failure)\n%s" % (label, proc.stderr[-2000:])
    assert "CARPET_EXPORT_RESULT FAIL" in proc.stdout, proc.stdout + proc.stderr[-2000:]
    assert "CARPET_EXPORT_RESULT PASS" not in proc.stdout
    assert json.loads(out.read_text()) == {"stale": True}, "stale carpet was overwritten"
    assert needle in proc.stderr, proc.stderr[-2000:]
    assert "unexpected ValueError" not in proc.stderr, proc.stderr[-2000:]


@needs_blender
def test_min_dist_nan_no_longer_silently_disables_spacing(tmp_path):
    """NEW-A, with the ORIGINAL reproduction as the assertion rather than only the CLI
    message. `--count 30 --seed 9 --min-dist nan --region=-4,-4,4,4` used to exit 0 with
    `CARPET_EXPORT_RESULT PASS`, 30 instances and a MINIMUM PAIRWISE XY DISTANCE OF 0.2734 m
    — a spacing request degraded to "off" with no trace anywhere, because `nan > 0.0` is
    False and the grid was never built. Same for `-5`.

    The distance is asserted directly, so a fix that merely reworded the error message (or
    that rejected the value at the wrong layer and still emitted a carpet) stays RED."""
    disk = [_write_tiny_asset(tmp_path / "v.vply", 5)]
    for bad in ("nan", "-5"):
        out = tmp_path / ("md_%s.instances.json" % bad)
        proc = _run_blender_raw(["--variants", disk[0], "--region=-4,-4,4,4",
                                 "--count", "30", "--seed", "9", "--min-dist", bad,
                                 "--out", str(out)])
        assert proc.returncode != 0, (bad, proc.stdout, proc.stderr[-2000:])
        assert "CARPET_EXPORT_RESULT FAIL" in proc.stdout, proc.stdout
        assert "CARPET_EXPORT_RESULT PASS" not in proc.stdout
        assert "--min-dist wants a finite NON-NEGATIVE" in proc.stderr, proc.stderr[-2000:]
        assert not out.exists(), (
            "a carpet was emitted for --min-dist %s; if it is the old behaviour its "
            "instances are ~0.27 m apart despite a spacing request" % bad)

    # the check must not be a blanket no: 0 means "off" and a real spacing still spaces.
    out = tmp_path / "md_ok.instances.json"
    proc = _run_blender_raw(["--variants", disk[0], "--region=-4,-4,4,4",
                             "--count", "8", "--seed", "9", "--min-dist", "1.5",
                             "--out", str(out)])
    assert proc.returncode == 0, proc.stderr[-2000:]
    pts = [(i["pos"][0], i["pos"][1]) for i in json.loads(out.read_text())["instances"]]
    assert len(pts) == 8
    assert min(math.dist(a, b) for a in pts for b in pts if a is not b) >= 1.5 - 1e-9

    out0 = tmp_path / "md_zero.instances.json"
    assert _run_blender_raw(["--variants", disk[0], "--region=-4,-4,4,4", "--count", "8",
                             "--seed", "9", "--min-dist", "0", "--out",
                             str(out0)]).returncode == 0

    # NEW-C: the parameters that shape the scatter are on disk, so a future silent
    # degradation of this class leaves evidence in the artifact.
    side = json.loads(_side(out0).read_text())
    assert side["scatter"] == {"seed": 9, "min_dist": 0.0,
                               "yaw_range": [0.0, pytest.approx(2 * math.pi)],
                               "scale_range": [1.0, 1.0]}, side["scatter"]


@needs_blender
def test_blender_CAN_import_ply_io_so_the_docstrings_must_not_claim_otherwise():
    """NEW-B, checked against real Blender rather than restated. Both docstrings justified
    the `ply_header` extraction with "Blender's bundled interpreter has none of our conda
    deps, so the addon cannot import ply_io". Blender 5.2 bundles numpy 2.3.4 and
    `from precompute.core import ply_io` succeeds under `/snap/bin/blender`.

    Invariant #2 is honored either way — this pins the FACT, so if a future Blender really
    did drop numpy the corrected rationale would have to be revisited deliberately rather
    than silently becoming true again by accident."""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(
            "import sys\n"
            "sys.path.insert(0, %r)\n"
            "import numpy as np\n"
            "from precompute.core import ply_io, ply_header\n"
            "print('PROBE', np.__version__,\n"
            "      ply_io._parse_header is ply_header.parse_header)\n" % str(REPO))
        script = f.name
    try:
        proc = subprocess.run([str(BLENDER), "--background", "--python", script],
                              capture_output=True, text=True, timeout=300)
    finally:
        os.unlink(script)
    line = [l for l in proc.stdout.splitlines() if l.startswith("PROBE")]
    assert line, ("ply_io did NOT import under Blender — the corrected rationale in "
                  "ply_header.py / carpet_export_core.py needs revisiting:\n%s"
                  % (proc.stdout[-2000:] + proc.stderr[-2000:]))
    _, version, same = line[0].split()
    assert same == "True", "Blender resolved a DIFFERENT header parser: %s" % line[0]
    assert int(version.split(".")[0]) >= 2, version


@needs_blender
def test_headless_export_fails_closed_on_a_bad_command_line(tmp_path):
    """argparse's own exit path must obey the same invariant (it exits 2 on its own)."""
    proc = _run_blender_raw(["--variants", "a.vply", "--region=0,0,1,1"])   # no --count/--out
    assert proc.returncode != 0
    assert "CARPET_EXPORT_RESULT FAIL" in proc.stdout, proc.stdout + proc.stderr[-2000:]


@needs_blender
def test_headless_export_fails_on_a_saturated_scatter(tmp_path):
    """Invariant #7: 50 requested, ~7 placeable (min_dist 3 over an 8x8 rect) used to emit
    ok:true / problems:[] / exit 0 — an 86% shortfall no metric caught."""
    disk = [_write_tiny_asset(tmp_path / "v.vply", 5)]
    out = tmp_path / "saturated.instances.json"
    proc = _run_blender_raw(["--variants", disk[0], "--region=-4,-4,4,4",
                             "--count", "50", "--seed", "7", "--min-dist", "3",
                             "--out", str(out)])
    assert proc.returncode != 0, proc.stdout + proc.stderr[-2000:]
    assert "CARPET_EXPORT_RESULT FAIL" in proc.stdout
    assert "shortfall" in proc.stderr, proc.stderr[-2000:]
    assert not out.exists(), "a failed export must not write a carpet"
    # The sidecar IS written on failure and says ok:false — the artifact on disk must
    # describe THIS attempt. (It used to be written only on success, so after a failure the
    # last SUCCESSFUL run's `{"ok": true}` stayed on disk and a consumer gating on the
    # sidecar saw green. See test_carpet_export_core::test_a_failed_export_leaves_a_RED_sidecar.)
    side = json.loads(_side(out).read_text())
    assert side["ok"] is False and any("shortfall" in p for p in side["problems"]), side


@needs_blender
@needs_godot
def test_emitted_carpet_loads_in_godot_carpet_smoke():
    """GATE 4 + the consumer half of GATE 2.

    Emits a carpet whose variants live under the Godot project (so they resolve as res://
    paths), then runs the project's own headless carpet gate against it. The gate is handed
    an EXTERNALLY computed expected Godot-frame position for instance 0 — computed here from
    the pure core scatter with the documented M = [[-1,0,0],[0,0,1],[0,1,0]] — so the loader
    must apply the conversion exactly ONCE: pre-converting in the producer (or converting
    twice) lands the instance somewhere else and fails.

    Writes into the gitignored godot/gs_assets/ and cleans up after itself — but ONLY the
    files it actually created (see _cleanup_targets). Every one of them, sidecar included, is
    PID-suffixed: the sidecar is named after ITS carpet, so it inherits the carpet's per-run
    name instead of colliding with the owner's real exports on one fixed name.
    """
    GS_ASSETS.mkdir(parents=True, exist_ok=True)
    # PER-RUN fixture names. `godot/gs_assets/` is a SHARED real directory and this test
    # must hand carpet_smoke a `res://` path, so the fixtures cannot live in tmp_path.
    # With fixed names, two concurrent `commands.test` runs destroy each other: run A's
    # `finally` unlinks the variants while run B is between fixture-write and Blender read
    # (reproduced at an 11s offset -> "cannot open variant PLY").
    # The PID cannot perturb `variants[]` ORDER, and not for the reason previously claimed
    # here (it is not about where in the name the suffix sits): that order is first-seen over
    # `instances_from_proxies`'s walk, which sorts the PROXY OBJECT names (`carpet_%05d`, i.e.
    # scatter order) — never the variant FILENAMES. So variant order tracks the seeded
    # scatter and is PID-independent, while the assertion below stays genuinely
    # order-sensitive (handing the CLI the variants as [b, a] emits ['b', 'a']).
    stem_a, stem_b = "_carpet_gate_%d_a" % os.getpid(), "_carpet_gate_%d_b" % os.getpid()
    disk = [str(GS_ASSETS / f"{stem_a}.vply"), str(GS_ASSETS / f"{stem_b}.vply")]
    out = GS_ASSETS / ("_carpet_gate_%d.instances.json" % os.getpid())
    metrics = _side(out)
    made = _cleanup_targets([out, metrics] + [Path(p) for p in disk])
    try:
        _write_tiny_asset(disk[0], 5)
        _write_tiny_asset(disk[1], 7)
        proc = _run_blender(disk, out, godot_project=GODOT_PROJECT)
        assert proc.returncode == 0, proc.stderr
        doc = json.loads(out.read_text())
        assert [v["path"] for v in doc["variants"]] == [
            f"res://gs_assets/{stem_a}.vply", f"res://gs_assets/{stem_b}.vply"]

        # Independent ground truth: M applied ONCE to the pure-core Blender-frame scatter.
        bx, by, bz = _expected_scatter([stem_a, stem_b])[0]["pos"]
        expect_godot = (-bx, bz, by)

        env = dict(os.environ)
        env["CARPET_SMOKE_EMITTED_JSON"] = "res://gs_assets/%s" % out.name
        env["CARPET_SMOKE_EXPECT_GODOT_POS"] = "%.9f,%.9f,%.9f" % expect_godot
        godot = subprocess.run(
            [str(GODOT), "--path", str(GODOT_PROJECT), "--headless",
             "--script", "res://relight/tools/carpet_smoke.gd"],
            capture_output=True, text=True, env=env, timeout=600)
        assert "CARPET_SMOKE_RESULT PASS" in godot.stdout, godot.stdout[-4000:] + godot.stderr[-4000:]
        assert godot.returncode == 0
        # the gate must actually have RUN the emitted-carpet section, not skipped it
        assert "instances loaded + converted OK" in godot.stdout
        assert "matches external ground truth" in godot.stdout
    finally:
        for p in made:
            if p.exists():
                p.unlink()


# Driver for the UI-operator gate: registers the addon inside Blender, builds two tagged
# proxies, runs the Export Carpet operator, then breaks one proxy's scale and runs it again
# (which must CANCEL). Exercises entry path (a) — the operator the owner actually clicks.
_OPERATOR_DRIVER = '''
import bpy, importlib.util, sys
a = sys.argv[sys.argv.index("--") + 1:]
script, out_ok, out_bad, out_shear, out_bare, va, vb = (
    a[0], a[1], a[2], a[3], a[4], a[5], a[6])
spec = importlib.util.spec_from_file_location("_sce", script)
mod = importlib.util.module_from_spec(spec)
sys.modules["_sce"] = mod          # bpy class registration resolves annotations via sys.modules
spec.loader.exec_module(mod)
mod.register()
core = mod._core()
mod.build_proxies([core.instance("a", (1.0, 2.0, 0.0), 0.5, 1.0, 11),
                   core.instance("b", (-3.0, 4.0, 0.0), -0.25, 2.0, 22)],
                  {"a": va, "b": vb})
# A HIDDEN proxy is STILL exported (documented behaviour, not a guess at owner intent) and
# must be COUNTED in the report so the author can see why it is in the carpet.
bpy.data.objects["carpet_00001"].hide_viewport = True
bpy.data.objects["carpet_00001"].hide_render = True
print("OP_OK", bpy.ops.splat.carpet_export(filepath=out_ok, godot_project=""))
# A BARE name with no extension — what Blender's file browser hands over when the author
# types `meadow`, since a plain Operator (no ExportHelper) appends nothing. The core refuses
# a non-`.json` target, so this used to CANCEL; the operator appends the extension itself.
# Guarded so a CANCELLED run (which bpy re-raises as RuntimeError because the operator
# reports an ERROR) still lets the rest of the driver run — otherwise this one regression
# masks every assertion below it.
try:
    print("OP_BARE", bpy.ops.splat.carpet_export(filepath=out_bare, godot_project=""))
except RuntimeError as exc:
    print("OP_BARE_CANCELLED", exc)
bpy.data.objects["carpet_00000"].scale = (1.0, 1.0, 2.0)   # contract cannot express this
try:
    print("OP_UNEXPECTED", bpy.ops.splat.carpet_export(filepath=out_bad, godot_project=""))
except RuntimeError as exc:
    print("OP_CANCELLED", exc)
# SHEAR: a yawed proxy under a NON-UNIFORMLY SCALED parent. matrix_world.decompose() reports
# a perfectly UNIFORM scale here (shear does not exist in loc/quat/scale), so every TRS check
# passes and the emitted yaw is silently wrong — only the raw 3x3 shows it.
bpy.data.objects["carpet_00000"].scale = (1.0, 1.0, 1.0)
parent = bpy.data.objects.new("shear_parent", None)
bpy.context.scene.collection.objects.link(parent)
parent.scale = (2.0, 1.0, 2.5 ** 0.5)
child = bpy.data.objects["carpet_00000"]
child.parent = parent
child.rotation_euler = (0.0, 0.0, 0.7853981633974483)      # authored yaw = 45 deg
bpy.context.view_layer.update()
m3 = child.matrix_world.to_3x3()
print("OP_SHEAR_COL_DOT %.6f" % m3.col[0].dot(m3.col[1]))
print("OP_SHEAR_DECOMPOSED_SCALE", tuple(round(v, 5) for v in child.matrix_world.decompose()[2]))
print("OP_SHEAR_DECOMPOSED_YAW %.5f" % child.matrix_world.decompose()[1].to_euler("XYZ").z)
try:
    print("OP_SHEAR_UNEXPECTED", bpy.ops.splat.carpet_export(filepath=out_shear, godot_project=""))
except RuntimeError as exc:
    print("OP_SHEAR_CANCELLED", exc)
'''


@needs_blender
def test_ui_operator_exports_and_rejects_non_uniform_scale(tmp_path):
    """The interactive path (a) shares the core, so it must produce the same contract —
    and must REFUSE a proxy the contract cannot express instead of emitting bad TRS."""
    va = _write_tiny_asset(tmp_path / "a.vply", 5)
    vb = _write_tiny_asset(tmp_path / "b.vply", 6)
    driver = tmp_path / "drive_operator.py"
    driver.write_text(_OPERATOR_DRIVER)
    out_ok, out_bad = tmp_path / "ui.instances.json", tmp_path / "ui_bad.instances.json"
    out_shear = tmp_path / "ui_shear.instances.json"
    out_bare = tmp_path / "ui_bare_name"            # NO extension, as typed in the browser
    proc = subprocess.run(
        [str(BLENDER), "--background", "--python", str(driver), "--",
         str(SCRIPT), str(out_ok), str(out_bad), str(out_shear), str(out_bare), va, vb],
        capture_output=True, text=True, timeout=300)
    assert "OP_OK {'FINISHED'}" in proc.stdout, proc.stdout + proc.stderr
    assert "OP_CANCELLED" in proc.stdout and "NON-UNIFORM" in proc.stdout, proc.stdout

    # MINOR-7: the operator must be able to satisfy the `.json` rule the core enforces. A
    # plain Operator's file browser appends no extension, so a bare name was CANCELLED with a
    # message about an extension the operator never offered to add.
    assert "OP_BARE {'FINISHED'}" in proc.stdout, proc.stdout + proc.stderr[-2000:]
    appended = tmp_path / "ui_bare_name.json"
    assert appended.exists(), "the operator did not append .json to a bare name"
    assert json.loads(appended.read_text())["schema"] == "splat_carpet 1"
    assert not out_bare.exists(), "wrote an extension-less carpet the contract forbids"

    # SHEAR must be REJECTED — and the driver's own numbers prove the check is non-vacuous:
    # real shear (column dot -1.5) hiding behind a uniform decomposed scale and a yaw that
    # is NOT the authored 0.78540.
    assert "OP_SHEAR_COL_DOT -1.500000" in proc.stdout, proc.stdout
    assert "OP_SHEAR_DECOMPOSED_SCALE (1.58114, 1.58114, 1.58114)" in proc.stdout, proc.stdout
    assert "OP_SHEAR_DECOMPOSED_YAW 0.76358" in proc.stdout, proc.stdout
    assert "OP_SHEAR_CANCELLED" in proc.stdout and "SHEARED" in proc.stdout, proc.stdout
    assert not out_shear.exists(), "a sheared proxy must not be exported at all"

    # a hidden proxy is still exported (2 instances below), and the report says so.
    # (`scanned` counts every scene object — Blender's startup Cube/Camera/Light too — so
    # only the tagged/hidden counts are pinned here.)
    assert "tagged=2 hidden=1" in proc.stdout, proc.stdout

    doc = json.loads(out_ok.read_text())
    assert doc["frame"] == "blender_zup" and doc["schema"] == "splat_carpet 1"
    assert core.validate_doc(doc, {"a": va, "b": vb}) == []
    assert [v["id"] for v in doc["variants"]] == ["a", "b"]
    assert doc["instances"] == [
        {"variant": "a", "pos": [1.0, 2.0, 0.0], "yaw": pytest.approx(0.5),
         "scale": pytest.approx(1.0), "seed": 11},
        {"variant": "b", "pos": [-3.0, 4.0, 0.0], "yaw": pytest.approx(-0.25),
         "scale": pytest.approx(2.0), "seed": 22},
    ]
    # Item 5: the operator must emit a `region` block derived from the proxies' bounding box
    # (the CLI always writes one; this makes operator/CLI output interchangeable). Proxies at
    # a:(1,2,0) and b:(-3,4,0) -> XY bounds [(-3,2),(1,4)], ground_y = min Z = 0.0. Mutation
    # proof: drop the region derivation in execute() -> this assertion fails (no region key).
    assert "region" in doc, "operator-emitted doc has no region block (item 5 regressed)"
    region = doc["region"]
    assert set(region) == {"min", "max", "ground_y"}
    assert region["min"] == [pytest.approx(-3.0), pytest.approx(2.0)], region
    assert region["max"] == [pytest.approx(1.0), pytest.approx(4.0)], region
    assert math.isfinite(region["ground_y"]), region
    assert core.validate_doc(doc, {"a": va, "b": vb}) == []
    assert not out_bad.exists(), "a rejected export must write nothing"


def _blank_gd_string_bodies(expr):
    """`expr` with the CONTENTS of every string literal replaced by `X`, quotes kept.

    Lets a caller ask "does this token appear OUTSIDE the string?" — needed because a token
    search over raw text lets a literal vouch for itself: `"user://carpet_smoke._pid.%s"`
    contains `_pid` as TEXT while substituting nothing (a live-proven bypass of the
    per-process gate below)."""
    out, quote = [], None
    i = 0
    while i < len(expr):
        ch = expr[i]
        if quote:
            if ch == "\\":                      # keep escapes opaque, same as _gd_code_lines
                out.append("XX")
                i += 2
                continue
            if ch == quote:
                quote = None
                out.append(ch)
            else:
                out.append("X")
        else:
            if ch in "\"'":
                quote = ch
            out.append(ch)
        i += 1
    return "".join(out)


def _gd_code_lines(src):
    """`src` split into lines with COMMENTS stripped — a `#` outside a string literal starts
    one. Needed so a fixed `user://` path cannot be waved through by a mention of `_pid` in a
    trailing comment."""
    out = []
    for line in src.splitlines():
        code, quote, i = [], None, 0
        while i < len(line):
            ch = line[i]
            if quote:
                if ch == "\\":
                    code.append(line[i:i + 2])
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch == "#":
                break
            code.append(ch)
            i += 1
        out.append("".join(code))
    return out


def test_carpet_smoke_user_paths_are_ALL_per_process():
    """THE concurrency gate (deterministic, no Godot needed). `user://` is ONE directory
    shared by every Godot process on the machine and this gate has two launchers (by hand and
    this suite), so a FIXED fixture name lets concurrent runs clobber each other mid-parse —
    reproduced as a RED run with 'Parse JSON failed' / 'not a JSON object'.

    STRUCTURAL, over EVERY `user://` literal in the file, because the concurrent-run check
    that used to carry this gate was vacuous. Reverting ONLY `_scratch_json` to a fixed name
    — the exact regression the smoke's own comment cites — left the whole test GREEN:
    `"OS.get_process_id()" in smoke` still passed (the `_pid` var remained) and the regex
    `"user://carpet_smoke_[a-z]` did NOT match `"user://carpet_smoke_%s" % name` (`%` is not
    `[a-z]`), while 2- and 3-process races passed every trial. Checking the whole EXPRESSION
    (the literal plus whatever substitutes into it) makes any fixed name fail here."""
    _assert_every_user_path_is_per_process("tools/carpet_smoke.gd", min_occurrences=3)


@pytest.mark.parametrize("name", [
    "meadow.metrics.json",              # the current derived name (glob)
    "_carpet_gate_9999.metrics.json",
    # ...and the PRE-RENAME fixed name, which the `*.metrics.json` glob does NOT match. Any
    # machine that exported before the rename still has this file sitting in gs_assets/, and
    # while it was un-ignored it dirtied a tree that `precompute/smoke.sh` and the commit gate
    # both require to be clean. Cheap to keep ignored, so it stays ignored.
    "metrics_carpet_export.json",
])
def test_export_sidecars_are_GITIGNORED(name):
    """`godot/gs_assets/` is a derived-output directory: every sidecar spelling the exporter
    has ever written must be ignored, or a routine export makes the tree dirty and blocks the
    commit gate. Asked of git itself (`check-ignore`), not of a hand-read pattern."""
    proc = subprocess.run(
        ["git", "-C", str(REPO), "check-ignore", "-q", "godot/gs_assets/%s" % name],
        capture_output=True, text=True)
    assert proc.returncode == 0, (
        "godot/gs_assets/%s is NOT gitignored (git check-ignore rc=%d) — an export leaves a "
        "dirty tree:\n%s" % (name, proc.returncode, proc.stderr))


def test_carpet_perf_user_paths_are_ALL_per_process():
    """The SAME gate for `carpet_perf.gd`, which had the same fixed-name fixtures
    (`user://carpet_perf_tiny_a.vply` / `_tiny_b.vply` / `_tiny.json` / `_hero.json`) that
    `carpet_smoke.gd` was fixed for — one shared `user://` directory, several launchers (the
    headless structure gate and the DISPLAY=:0 3b one-shot), so two concurrent runs overwrite
    each other's fixtures mid-parse and one of them goes spuriously RED.

    Deliberately the identical check, not a weaker restatement: every bypass enumerated in
    `_assert_every_user_path_is_per_process` was proven live against the other harness and
    applies verbatim here."""
    _assert_every_user_path_is_per_process("tools/carpet_perf.gd", min_occurrences=4)


def test_splat_studio_user_paths_are_ALL_per_process():
    """The SAME gate for `splat_studio_smoke.gd`, which had ZERO per-process suffixing at all
    (no `OS.get_process_id()` anywhere, ~14 fixed `user://` paths) while carrying a gate whose
    OWN EVIDENCE is a byte-comparison through one of them.

    That makes it worse than an ordinary fixture race, and is why it belongs to this item
    rather than being cosmetic: `_check_foreign_frame_fail_closed` /
    `_check_instances_only_fail_closed` prove their refusals by comparing the bytes `save_to`
    writes before and after a refused load, through fixed `user://_ss_foreign_after.json`.
    This harness has exactly ONE real launcher (by hand) — THIS test never subprocesses it, it
    only reads it as TEXT (see `_assert_every_user_path_is_per_process` below) — but one
    launcher run concurrently with itself collides on a fixed name exactly as two different
    launchers would: a concurrent clean run could leave its own bytes where a mutant run reads
    them, and the item-1 mutation proof would go GREEN with the destroy live. A gate's
    fixtures must be per-process or the gate is not evidence.

    Identical check, not a weaker restatement — all four live bypasses in
    `_assert_every_user_path_is_per_process` apply verbatim."""
    _assert_every_user_path_is_per_process("tools/splat_studio_smoke.gd", min_occurrences=5)


def test_splat_studio_product_user_paths_are_ALL_per_process():
    """G1 (round-2 hardening): the per-process gate above covers the TEST harness
    (`relight/tools/splat_studio_smoke.gd`) but not the PRODUCT code it drives.
    `godot/relight/splat_studio.gd::_rebuild` funnels every commit through a scratch autosave
    under `user://`, and that path was fixed-name — invisible to the tools/-only gate above,
    and the reason concurrent `splat_studio_smoke.gd` runs failed 1/6, 5/10, 2/3 with
    `[carpet] user://splat_studio_autosave.json: not a JSON object` (another process's partial
    write), landing INSIDE the very refusal gates item 1 added. Same predicate, same helper,
    just pointed at product code instead of a tools/ harness — `_assert_every_user_path_is_per_process`
    takes a path relative to `relight/` for exactly this reason."""
    _assert_every_user_path_is_per_process("splat_studio.gd", min_occurrences=1)


def _assert_every_user_path_is_per_process(rel_path, min_occurrences):
    """Every `user://` path in `relight/<rel_path>` must carry the PID.

    An independent lens defeated earlier versions of this gate FOUR times. Each hole below
    was proven LIVE (the mutant wrote a machine-wide fixed name in `user://` while both the
    gate and the harness stayed green), so every narrowing here is paying off a real bypass,
    not hypothetical paranoia:
      1. double-quote-only matching — GDScript accepts single quotes, so an ADDED
         `var f := 'user://…'` was invisible while the occurrence count stayed satisfied.
      2. the checked expression ran to END OF LINE, so `… % [name] ; var _u := _pid`
         passed: an unrelated later `_pid` vouched for a fixed literal.
      3. `_pid` INSIDE the literal — `"user://carpet_smoke._pid.%s" % [name]` — because the
         token search ran over raw text including string bodies, so the literal vouched for
         ITSELF. A one-token authoring slip (placeholder written as text).
      4. a placeholder/arg MISMATCH — `"user://carpet_smoke_%s" % [name, _pid]`. Godot
         raises "not all arguments converted" and the result COLLAPSES to the literal
         `user://carpet_smoke_%s`: one shared filename for every scratch path, i.e. worse
         than the original bug, and nothing gates on engine ERROR lines.
    Hence: match either quote style AND a single-slash `user:/` (so a split scheme
    `"user:/" + "/…"` is seen), bound each expression at `;`, search for the PID token with
    string BODIES BLANKED (kills 3), and require the body to carry the `%d` the PID is
    formatted with (kills 4). `OS.get_user_data_dir()` is flagged separately because it
    reaches the same shared directory without any `user://` literal at all (bypass 3's
    sibling — the lens landed a fixed file that way too).

    KNOWN, undefeated bypass (documented, not fixed — same class as #3, cheap to describe,
    not cheap to close without rewriting this into a real expression evaluator): a literal
    split ACROSS a concatenation, e.g. `"user:" + "//ss_fixed.json"` or
    `"us" + "er://ss_fixed.json"`. The anchor regex `['"]user:/` never matches either half, so
    a machine-wide fixed name hidden behind string concatenation walks straight through. This
    is inherited by all three harnesses this helper gates (and now the product-code call for
    `splat_studio.gd`); closing it for real needs the regex to reason about adjacent-literal
    `+` concatenation generally, which is architecture this hardening pass deliberately did not
    take on."""
    src = (GODOT_PROJECT / "relight" / rel_path).read_text()
    gd_name = rel_path
    assert "OS.get_process_id()" in src, "%s fixtures are not per-process" % gd_name

    # See this helper's docstring for why each narrowing below exists (four live bypasses).
    code = _gd_code_lines(src)
    assert not any("get_user_data_dir" in ln for ln in code), (
        "%s reaches the shared user data dir without a user:// literal — every scratch path "
        "must be a user:// literal carrying the PID" % gd_name)

    occurrences = []
    for line in code:
        for mo in re.finditer(r"""['"]user:/""", line):
            expr = line[mo.start():].split(";")[0]
            occurrences.append((line, expr))

    for line, expr in occurrences:
        outside = _blank_gd_string_bodies(expr)   # PID token must live OUTSIDE the literal
        assert re.search(r"\b_pid\b", outside) or "OS.get_process_id()" in outside, (
            "%s: fixed-name user:// path — concurrent runs would collide: %s"
            % (gd_name, line.strip()))
        assert "%d" in expr, (
            "%s: user:// path does not format the integer PID with %%d, so the PID is not "
            "actually substituted into it: %s" % (gd_name, line.strip()))
    assert len(occurrences) >= min_occurrences, (
        "%s: expected %d+ user:// scratch paths to check, walked %d"
        % (gd_name, min_occurrences, len(occurrences)))


@needs_godot
def test_empty_carpet_load_LOGS_a_warning():
    """`instances: []` stays LOADABLE (it is a meaningful "clear the carpet" state) but it
    OVERWRITES the single global RelightPass material buffer with nothing, so every material
    the scene had bound goes away, and it used to happen with NO diagnostic at all
    (`_material_count` 5 -> 0, ok:true, silence).

    Two halves, both needed:
      * the warning FIRES for a doc that is actually loaded;
      * it does NOT fire for an empty-instances doc that is then REFUSED (here by a duplicate
        variant id). The warning asserts that the load CLEARED the material buffer; while it
        was emitted at the `instances` type check — before the dup-id refusal could return —
        it claimed a clearing that never happened, about an innocent document.

    The behavioural half (loads ok, 0 nodes, buffer cleared / refused) is asserted inside
    `carpet_smoke.gd::_test_empty_instances`; the WARNING is asserted HERE because GDScript
    cannot observe its own `push_warning`. Non-vacuous: dropping the `push_warning` from
    carpet_loader.gd leaves carpet_smoke PASS and turns only this test RED, and moving it back
    above the dup-id refusal turns the second half RED on its own."""
    proc = subprocess.run(
        [str(GODOT), "--path", str(GODOT_PROJECT), "--headless",
         "--script", "res://relight/tools/carpet_smoke.gd"],
        capture_output=True, text=True, timeout=900)
    assert "CARPET_SMOKE_RESULT PASS" in proc.stdout, proc.stdout[-4000:] + proc.stderr[-4000:]
    # Godot routes push_warning to stderr; require the WARNING level too, so a mere `print`
    # (which no log scraper would flag) does not satisfy this.
    warned = [ln for ln in proc.stderr.splitlines()
              if "WARNING:" in ln and "'instances' is EMPTY" in ln]
    assert warned, (
        "loading a zero-instance carpet emitted no WARNING — it silently cleared the global "
        "material buffer:\n%s" % proc.stderr[-4000:])
    assert "CLEARS" in warned[0], "the warning does not say what it did: %s" % warned[0]
    # ...and the REFUSED empty doc (`emptyrefused` scratch path) must not be warned about:
    # nothing was cleared, so the warning would be false.
    liars = [ln for ln in warned if "emptyrefused" in ln]
    assert not liars, (
        "the empty-instances warning fired for a doc that was REFUSED, claiming it CLEARED "
        "the material buffer when nothing was loaded:\n%s" % "\n".join(liars))
    # ...while the accepted one IS named, so the check above cannot pass vacuously.
    assert any("emptyinstances" in ln for ln in warned), (
        "no warning names the ACCEPTED empty carpet — the refusal check would be vacuous:\n%s"
        % "\n".join(warned))


@needs_godot
def test_splat_studio_absent_instances_logs_a_warning():
    """G2 (round-2 hardening): a doc with NO `studio` block and NO `instances` key at all
    (distinct from `instances: null` / `instances: {}`, which `open_doc`'s integrity check
    correctly refuses) passes the header + integrity checks HONESTLY — an empty replay matches
    the defaulted-empty `instances` — so `SplatStudio.load_from` does not refuse it. But
    adopting it CLEARS whatever session was live (ops/children -> 0), and used to do so in
    total silence.

    The behavioral half (accepted, session cleared) is asserted inside
    `splat_studio_smoke.gd::_check_absent_instances_clears_session`; the WARNING itself is
    asserted HERE because GDScript cannot observe its own `push_warning` (same split as
    `test_empty_carpet_load_LOGS_a_warning` above). Non-vacuous: dropping the `push_warning`
    from `splat_studio.gd::load_from` leaves `splat_studio_smoke` PASS and turns only this
    test RED."""
    proc = subprocess.run(
        [str(GODOT), "--path", str(GODOT_PROJECT), "--headless",
         "--script", "res://relight/tools/splat_studio_smoke.gd"],
        capture_output=True, text=True, timeout=900)
    assert "SPLAT_STUDIO_RESULT PASS" in proc.stdout, proc.stdout[-4000:] + proc.stderr[-4000:]
    warned = [ln for ln in proc.stderr.splitlines()
              if "WARNING:" in ln and "no editable strokes" in ln]
    assert warned, (
        "loading a doc with an absent `instances` key emitted no WARNING — it silently "
        "cleared the live session:\n%s" % proc.stderr[-4000:])
    assert "CLEARS" in warned[0], "the warning does not say what it did: %s" % warned[0]
    # Named, so this cannot pass on a warning meant for some other check.
    assert any("absent_instances" in ln for ln in warned), (
        "no warning names the absent-instances doc — the check would be vacuous:\n%s"
        % "\n".join(warned))


@needs_godot
def test_splat_studio_drifted_instances_logs_a_warning():
    """Round-3 fix: a doc THIS EDITOR authored (a real, replayable `studio` block) whose saved
    `instances[]` was hand-nudged afterward (`instances[0].pos` moved) must LOAD — not be
    refused — because the replay is real and nothing is dropped. A prior cut of `load_from`
    refused on ANY `integrity == false`, which could not distinguish this from the actual
    destroy condition (an empty replay against a non-empty `instances[]`, still refused —
    see `_check_instances_only_fail_closed`'s items (a)-(d)) and made every previously-saved
    studio doc unopenable the day the op replay changed.

    The behavioral half (loads OK, ops/children restored from the replay) is asserted inside
    `splat_studio_smoke.gd::_check_drifted_studio_doc_loads_and_warns`; the WARNING itself is
    asserted HERE because GDScript cannot observe its own `push_warning` (same split as the
    absent-instances test above). Non-vacuous: dropping the `push_warning` from
    `splat_studio.gd::load_from`'s drift branch leaves `splat_studio_smoke` PASS and turns
    only this test RED."""
    proc = subprocess.run(
        [str(GODOT), "--path", str(GODOT_PROJECT), "--headless",
         "--script", "res://relight/tools/splat_studio_smoke.gd"],
        capture_output=True, text=True, timeout=900)
    assert "SPLAT_STUDIO_RESULT PASS" in proc.stdout, proc.stdout[-4000:] + proc.stderr[-4000:]
    warned = [ln for ln in proc.stderr.splitlines()
              if "WARNING:" in ln and "disagrees with the replayed" in ln]
    assert warned, (
        "loading a doc with a hand-nudged instances[] (but a real, replayable studio block) "
        "emitted no WARNING:\n%s" % proc.stderr[-4000:])
    assert "REPLACED" in warned[0], "the warning does not say what will happen to the hand-edit: %s" % warned[0]
    # Named, so this cannot pass on a warning meant for some other check (e.g. absent-instances).
    assert any("drifted_studio" in ln for ln in warned), (
        "no warning names the drifted-studio doc — the check would be vacuous:\n%s"
        % "\n".join(warned))


@needs_godot
def test_carpet_smoke_survives_concurrent_runs():
    """A SMOKE, deliberately NOT the load-bearing check. Two simultaneous `carpet_smoke`
    runs must both pass.

    It cannot carry the fixture-collision gate, and the claim that used to be here — "two is
    enough to prove fixtures cannot collide" — is FALSE. So is any N: reverting `_scratch_json`
    to a fixed name passed every 2- AND 3-process trial, and even a FULL revert passed at 2
    processes, because the colliding interleaving is not reliably reachable by launching
    processes. The deterministic proof lives in
    test_carpet_smoke_user_paths_are_ALL_per_process; this run only catches a cross-process
    failure structure cannot see (a shared `res://` artifact, a cwd collision, a lock).

    Concurrency is capped at 2: when the gitignored hero assets are present each process
    loads the 2.4M-splat hero pair (~0.75 GB resident — 240 B/splat point data + a
    155,937,088 B concat material buffer), so N processes cost N x that."""
    argv = [str(GODOT), "--path", str(GODOT_PROJECT), "--headless",
            "--script", "res://relight/tools/carpet_smoke.gd"]
    procs = [subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for _ in range(2)]
    outs = [p.communicate(timeout=900) for p in procs]
    for i, (out, err) in enumerate(outs):
        assert "CARPET_SMOKE_RESULT PASS" in out, "run %d:\n%s\n%s" % (i, out[-4000:], err[-4000:])
        assert procs[i].returncode == 0, "run %d rc=%d" % (i, procs[i].returncode)


def test_addon_docstring_does_not_promise_depsgraph_instancing():
    """MINOR-6 (scope-honest): the addon exports REAL tagged OBJECTS only. The docstring
    used to invite 'geometry-node those proxies however you like', which under-exports
    silently (a GN scatter of 500 proxies emits n=1)."""
    doc = SCRIPT.read_text().split('"""')[1]
    assert "geometry-node those proxies" not in doc, "the misleading promise is back"
    low = doc.lower()
    assert "depsgraph" in low and "geometry-nodes" in low
    assert "not exported" in low
    assert "hidden" in low          # hidden proxies ARE exported; that is stated, not guessed


def test_fail_docstring_states_the_ACHIEVABLE_sentinel_invariant():
    """The `_fail` docstring used to claim the `non-zero exit <=> FAIL sentinel` invariant
    held "in BOTH directions". Two exits the script cannot control break the converse:
    `blender -b -P script.py --variants ...` (the `--` forgotten) is rejected by Blender's
    own argv parsing and exits non-zero with NO sentinel, and a bare
    `blender -b -P script.py` exits 0 with no sentinel (the UI-registration path). So
    "absence of FAIL" is not success, and the docstring must send callers to PASS instead."""
    src = SCRIPT.read_text()
    doc = src.split("def _fail(", 1)[1].split('"""')[1]
    assert "in BOTH directions" not in doc, "the unachievable claim is back"
    low = doc.lower()
    assert "converse does not hold" in low
    assert "carpet_export_result pass" in low, "callers are not told to require PASS"
    assert "absence of fail" in low and "not success" in low


@needs_blender
def test_cli_sidecar_is_strictly_parseable_json(tmp_path):
    """Invariant #7's artifact must be machine-readable by the consumers that gate on it:
    Godot's JSON.parse_string, jq and strict JS all REJECT the `NaN` / `Infinity` literals
    python's json emits by default. Asserted on a REAL CLI run's sidecar."""
    disk = [_write_tiny_asset(tmp_path / "v.vply", 5)]
    out = tmp_path / "c.instances.json"
    proc = _run_blender(disk, out, extra=["--proxy-size", "1.25"])
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "CARPET_EXPORT_RESULT PASS" in proc.stdout

    def _reject(name):
        raise AssertionError("non-finite JSON literal %r in the sidecar" % name)

    for path in (_side(out), out):
        raw = path.read_text()
        assert "NaN" not in raw and "Infinity" not in raw, (path.name, raw[:400])
        json.loads(raw, parse_constant=_reject)
    assert json.loads(_side(out).read_text())["proxy_size"] == 1.25


def test_carpet_loader_does_not_use_String_constructor_on_doc_controlled_values():
    """FAST structural supplement to carpet_smoke.gd::_test_wrong_typed_header (the behavioral
    gate). The `String()` constructor RAISES `Invalid call 'String' constructor` on a
    Dictionary/Array and ABORTS `load_carpet`, so a malformed header (`"schema": {}`,
    `"frame": []`) crashed with NO diagnostic — callers failed closed by accident with an empty
    dict. `str(...)` stringifies safely. Every doc-controlled String() site in load_carpet must
    use str(); this catches a regression in SECONDS (no Godot boot), while the behavioral gate
    is the real proof. Mirrors the project's existing text-as-structural-gate pattern
    (see `_assert_every_user_path_is_per_process`)."""
    src = (GODOT_PROJECT / "relight" / "carpet_loader.gd").read_text()
    doc_controlled = [
        r'String\(\s*doc\.get\(\s*"schema"',
        r'String\(\s*doc\.get\(\s*"frame"',
        r'String\(\s*v\[\s*"id"\s*\]',
        r'String\(\s*v\[\s*"path"\s*\]',
        r'String\(\s*inst\.get\(\s*"variant"',
    ]
    hits = [pat for pat in doc_controlled if re.search(pat, src)]
    assert not hits, (
        "carpet_loader.gd uses the String() constructor on doc-controlled value(s) %s — a "
        "malformed header (e.g. '\"schema\": {}') RAISES and aborts load_carpet with no "
        "diagnostic. Use str() instead (carpet_smoke::_test_wrong_typed_header is the "
        "behavioral gate)" % hits)


def test_expected_conversion_matches_the_loader_docstring():
    """Pins the matrix this file's ground truth uses to what carpet_loader.gd documents
    and implements, so the two cannot drift silently (grep-level, no Godot needed)."""
    src = (GODOT_PROJECT / "relight" / "carpet_loader.gd").read_text()
    assert "return Vector3(-p.x, p.z, p.y)" in src
    assert 'const FRAME_BLENDER := "blender_zup"' in src
    # Whitespace-INSENSITIVE: this pins the yaw conversion's SEMANTICS (identity, so the
    # sign is +1), not the .gd file's indentation — a tab->space reformat of carpet_loader.gd
    # must not turn the precompute suite RED. The non-vacuous sign check lives where it can
    # actually execute: carpet_smoke.gd::_test_frame_math's independent direction argument.
    assert re.search(r"func\s+blender_yaw_to_godot\s*\(\s*yaw\s*:\s*float\s*\)\s*->\s*float\s*:"
                     r"\s*return\s+yaw\s*$", src, re.M), "blender_yaw_to_godot is no longer the identity"
    # det(M) == +1: a reflection would break relight.glsl's rotation-only normal transform.
    m = np.array([[-1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, 1.0, 0.0]])
    assert np.linalg.det(m) == pytest.approx(1.0)
    assert np.allclose(m @ (0, 0, 1), (0, 1, 0))          # Blender up   -> Godot up
    assert np.allclose(m @ (0, -1, 0), (0, 0, -1))        # Blender fwd  -> Godot fwd
    # conjugation preserves the yaw angle about the mapped axis (the sign argument)
    t = 0.7
    rz = np.array([[math.cos(t), -math.sin(t), 0], [math.sin(t), math.cos(t), 0], [0, 0, 1]])
    ry = np.array([[math.cos(t), 0, math.sin(t)], [0, 1, 0], [-math.sin(t), 0, math.cos(t)]])
    assert np.allclose(m @ rz @ np.linalg.inv(m), ry)
