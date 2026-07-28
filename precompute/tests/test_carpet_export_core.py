"""Gates for the Blender carpet-export CORE (M4 task 6) — `splat_carpet 1` emitter.

Runs in-process (no Blender): the core is deliberately pure-stdlib so BOTH runners can
gate it. What would break without these:

  * contract validity (gate 1) — `validate_doc` mirrors `carpet_loader.gd`'s validation
    pass, so an emitted doc that this accepts is one the loader accepts. Every required
    field is dropped/corrupted in turn and must be REPORTED (a validator that returns []
    for a broken doc is the failure mode that makes the whole gate vacuous).
  * no heavy load (gate 3) — the export path must never read a `.vply`'s VERTEX BODY.
    Proven structurally: a header claiming 1e6 vertices with ZERO body bytes exports
    successfully. Any body read (struct/numpy/seek+read) would raise on that file.
  * header-parse WIRING — there is no mirror to drift: the header parser was EXTRACTED to
    the stdlib-only `precompute.core.ply_header`, which `ply_io` consumes as its
    `_parse_header`, so `ply_io._parse_header is ply_header.parse_header` must hold. (It is
    stdlib-only to keep the Blender lane dependency-free and cheap, NOT because Blender
    cannot import `ply_io` — it can; Blender 5.2 bundles numpy.)
  * TRS-only — a non-uniform / mirrored / tilted proxy must FAIL the export with a clear
    error instead of silently emitting a wrong transform (relight.glsl transforms normals
    with a rotation-only mat3(model)).
  * determinism — the parametric scatter is seeded and replayable.
  * bpy independence — `blender/splat_carpet_export.py` must import in a bpy-less
    interpreter (that is what makes the core gate-able here at all).

The frame round-trip (gate 2) is asserted on the CONSUMER side, where the one conversion
lives: `godot/relight/tools/carpet_smoke.gd` (_test_frame_math / _test_blender_frame_load /
_test_frame_godot_unchanged), driven end-to-end by test_blender_carpet_export.py.
"""
import importlib.util
import json
import math
import os
import re
import signal
import stat
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from precompute.core import ply_header, ply_io, schema
from precompute.tools import carpet_export_core as core

REPO = Path(__file__).resolve().parents[2]
BLENDER_SCRIPT = REPO / "blender" / "splat_carpet_export.py"
LOADER_GD = REPO / "godot" / "relight" / "relight_ply_loader.gd"


# --- fixtures ----------------------------------------------------------------
def _write_tiny_asset(path, n=6):
    """A real (tiny) `splat_relight_schema 2` asset via the ONE writer, ply_io."""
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


def _write_header_only_vply(path, n_declared=1_000_000):
    """A PLY with a VALID header declaring `n_declared` vertices and NO body bytes at all.

    This is the gate-3 tripwire: the header read must succeed, and any attempt to read the
    vertex body (which does not exist) would raise. Written by hand — ply_io cannot emit a
    bodyless file, which is the point."""
    lines = ["ply", "format binary_little_endian 1.0", f"comment {schema.HEADER_COMMENT}",
             f"element vertex {n_declared}"]
    for name, t in schema.field_layout(0):
        lines.append(f"property {'float' if t == 'f4' else 'uchar'} {name}")
    lines.append("end_header\n")
    Path(path).write_bytes("\n".join(lines).encode("ascii"))
    return str(path)


def _doc(tmp_path, count=10, seed=7, n_variants=2):
    disk = [_write_tiny_asset(tmp_path / f"v{i}.vply", n=5 + i) for i in range(n_variants)]
    reg = core.collect_variants(disk, None)
    region = core.make_region((-4.0, -4.0), (4.0, 4.0), 0.0)
    insts = core.scatter_region(region, reg.ids(), count, seed)
    return core.build_doc(core.FRAME_BLENDER, reg, insts, region), reg


def _header_only_vply(path, version, prop_names):
    """A header-only `.vply` declaring an ARBITRARY schema version + property list, so the
    emitter's mirror-the-loader checks can be exercised without a body."""
    lines = ["ply", "format binary_little_endian 1.0",
             f"comment {core.SCHEMA_COMMENT_KEY} {version}", "element vertex 3"]
    for name in prop_names:
        lines.append(f"property {'uchar' if name == 'label' else 'float'} {name}")
    lines.append("end_header\n")
    Path(path).write_bytes("\n".join(lines).encode("ascii"))
    return str(path)


# --- header-only read (gate 3) -----------------------------------------------
def test_header_matches_ply_io(tmp_path, monkeypatch):
    """WIRING, not a mirror: `read_ply_header` must DELEGATE to the one shared parser
    (`precompute.core.ply_header.parse_header`, which `ply_io` consumes as its
    `_parse_header`) and take the provenance marker from `schema`. A reintroduced inline
    parse loop in the Blender lane would put two PLY header parsers in the repo
    (CLAUDE.md/invariant #2) — and would show up here as zero delegated calls."""
    assert ply_io._parse_header is ply_header.parse_header      # ONE implementation...
    assert core._ply_header is ply_header                       # ...and both consume it
    assert core.SCHEMA_COMMENT_KEY == schema.HEADER_COMMENT.split()[0]
    assert core.SCHEMA_COMMENT_KEY == "splat_relight_schema"

    p = _write_tiny_asset(tmp_path / "a.vply", n=4)
    calls = []
    real = ply_header.parse_header

    def spy(f):
        calls.append(f)
        return real(f)

    monkeypatch.setattr(core._ply_header, "parse_header", spy)
    h = core.read_ply_header(p)
    assert len(calls) == 1, "read_ply_header did not go through the shared parser"

    monkeypatch.undo()
    with open(p, "rb") as f:
        props, n, offset, comments = ply_io._parse_header(f)
    assert h.n_vertex == n == 4
    assert h.data_offset == offset
    assert h.comments == comments
    assert h.props == props
    assert h.schema_version == schema.SCHEMA_VERSION


def test_emitter_refuses_what_the_loader_would_refuse(tmp_path):
    """The emitter's accept-set must equal the CONSUMER's, or it PASSes a variant that dies
    at load time (`variant 'x' failed to load`). Both facts are read from the loader's own
    source so the two cannot drift silently."""
    src = LOADER_GD.read_text()
    m = re.search(r"const SUPPORTED_VERSIONS\s*:?=\s*\[([^\]]*)\]", src)
    assert m, "could not find SUPPORTED_VERSIONS in relight_ply_loader.gd"
    assert list(core.SUPPORTED_SCHEMA_VERSIONS) == sorted(int(v) for v in re.findall(r"\d+", m.group(1)))
    m = re.search(r"const REQUIRED_FLOATS\s*:?=\s*\[(.*?)\n\]", src, re.S)
    assert m, "could not find REQUIRED_FLOATS in relight_ply_loader.gd"
    assert list(core.REQUIRED_PROPS) == re.findall(r'"([^"]+)"', m.group(1))

    # a header the loader accepts (current version, full layout, label present)
    ok = _header_only_vply(tmp_path / "ok.vply", schema.SCHEMA_VERSION,
                           [n for n, _t in schema.field_layout(0)])
    assert core.read_ply_header(ok).schema_version == schema.SCHEMA_VERSION
    # v1 (no emission columns) is still loadable -> still accepted here
    v1 = _header_only_vply(tmp_path / "v1.vply", 1,
                           [n for n, _t in schema.field_layout(0)
                            if not n.startswith("emission_")])
    assert core.read_ply_header(v1).schema_version == 1

    # a version the loader cannot read
    bad_ver = _header_only_vply(tmp_path / "v7.vply", 7,
                                [n for n, _t in schema.field_layout(0)])
    with pytest.raises(core.ExportError, match="cannot read"):
        core.read_ply_header(bad_ver)

    # right version tag, but NOT our vertex layout (the loader's REQUIRED_FLOATS check)
    stub = _header_only_vply(tmp_path / "stub.vply", schema.SCHEMA_VERSION, ["x", "y", "z"])
    with pytest.raises(core.ExportError, match="missing"):
        core.read_ply_header(stub)

    # and both must be refused by the EXPORT path, not just the header read
    reg = core.VariantRegistry()
    reg.add("bogus", "res://bogus.vply", disk_path=stub)
    region = core.make_region((-1.0, -1.0), (1.0, 1.0))
    insts = core.scatter_region(region, ["bogus"], 2, 1)
    out = tmp_path / "bogus.instances.json"
    with pytest.raises(core.ExportError, match="FAILED validation"):
        core.export_instances(insts, reg, str(out), region=region)
    assert not out.exists()


def test_header_only_body_absent(tmp_path):
    """GATE 3: a header-only `.vply` (1e6 declared vertices, zero body bytes) exports
    fine — so nothing on this path reads the vertex body."""
    p = _write_header_only_vply(tmp_path / "big.vply")
    h = core.read_ply_header(p)
    assert h.n_vertex == 1_000_000
    # The header IS the whole file: proof no body byte exists to be read.
    assert h.data_offset == os.path.getsize(p)

    reg = core.collect_variants([p], None)
    region = core.make_region((-2.0, -2.0), (2.0, 2.0))
    insts = core.scatter_region(region, reg.ids(), 5, 1)
    out = tmp_path / "c.instances.json"
    metrics = core.export_instances(insts, reg, str(out), region=region)
    assert metrics["ok"] and metrics["instance_count"] == 5
    # The declared count still feeds the perf-budget metric (the one splat fact a header
    # legitimately gives us).
    assert metrics["rendered_points"] == 5_000_000 and metrics["over_budget"]


def test_header_read_refuses_a_ZERO_vertex_asset(tmp_path):
    """The emitter must refuse exactly what the loader refuses. `ply_io.write_asset_ply`
    writes `element vertex 0` for a zero-Gaussian input (an over-aggressive prune, an
    aborted decompose), and `relight_ply_loader.gd` rejects `count <= 0` — so a 0-splat
    variant used to PASS the emitter and then die at LOAD, the exact emitter-laxer-than-
    loader class every other mirror check here closes. The DECLARED count is a header-only
    fact, so this reads no vertex bytes."""
    empty = _write_header_only_vply(tmp_path / "pruned_to_nothing.vply", n_declared=0)
    with pytest.raises(core.ExportError, match="0 vertices"):
        core.read_ply_header(empty)
    # and it cannot sneak in through the export path either
    with pytest.raises(core.ExportError, match="0 vertices"):
        core.collect_variants([empty], None)

    # the loader's own check is the reference — keep the two in sync
    assert "count <= 0" in LOADER_GD.read_text()
    # a 1-vertex asset is still fine: the rule is emptiness, not a size floor
    assert core.read_ply_header(
        _write_header_only_vply(tmp_path / "one.vply", n_declared=1)).n_vertex == 1


def test_header_read_rejects_foreign_files(tmp_path):
    bad = tmp_path / "nope.vply"
    bad.write_bytes(b"not a ply at all\n")
    with pytest.raises(core.ExportError, match="not a PLY"):
        core.read_ply_header(str(bad))

    ascii_ply = tmp_path / "ascii.ply"
    ascii_ply.write_bytes(b"ply\nformat ascii 1.0\nelement vertex 0\nend_header\n")
    with pytest.raises(core.ExportError, match="unsupported PLY format"):
        core.read_ply_header(str(ascii_ply))

    with pytest.raises(core.ExportError, match="cannot open"):
        core.read_ply_header(str(tmp_path / "absent.vply"))

    # a vanilla 3DGS PLY has no `splat_relight_schema` comment -> refused
    vanilla = tmp_path / "vanilla.ply"
    vanilla.write_bytes(b"ply\nformat binary_little_endian 1.0\nelement vertex 0\n"
                        b"property float x\nend_header\n")
    with pytest.raises(core.ExportError, match="not a splat_relight asset"):
        core.read_ply_header(str(vanilla))


# --- contract shape (gate 1) -------------------------------------------------
def test_doc_shape_and_variant_order(tmp_path):
    doc, reg = _doc(tmp_path, count=10, seed=7)
    assert doc["schema"] == "splat_carpet 1"
    assert doc["frame"] == "blender_zup"          # the producer NEVER emits godot frame
    assert list(doc["region"]) == ["min", "max", "ground_y"]
    assert [v["id"] for v in doc["variants"]] == reg.ids() == ["v0", "v1"]
    assert all(set(v) == {"id", "path"} for v in doc["variants"])
    assert len(doc["instances"]) == 10
    for inst in doc["instances"]:
        assert set(inst) == {"variant", "pos", "yaw", "scale", "seed"}
        assert len(inst["pos"]) == 3
        assert isinstance(inst["scale"], float) and inst["scale"] > 0
    assert core.validate_doc(doc, reg.disk_paths()) == []


def test_variant_registry_is_first_seen_order():
    reg = core.VariantRegistry()
    for vid in ("b", "a", "b", "c"):
        reg.add(vid, f"res://{vid}.vply")
    assert reg.ids() == ["b", "a", "c"]           # first-seen, NOT sorted
    with pytest.raises(core.ExportError, match="two paths"):
        reg.add("a", "res://other.vply")


def test_godot_res_path_mapping(tmp_path):
    project = tmp_path / "godot"
    (project / "gs_assets").mkdir(parents=True)
    inside = _write_tiny_asset(project / "gs_assets" / "x.vply")
    outside = _write_tiny_asset(tmp_path / "y.vply")
    assert core.to_godot_path(inside, str(project)) == "res://gs_assets/x.vply"
    assert core.to_godot_path(outside, str(project)) == os.path.realpath(outside)
    assert core.to_godot_path(inside, None) == os.path.realpath(inside)


@pytest.mark.parametrize("mutate,needle", [
    (lambda d: d.__setitem__("schema", "splat_carpet 2"), "schema"),
    (lambda d: d.pop("schema"), "schema"),
    (lambda d: d.__setitem__("frame", "blender_yup"), "frame"),
    (lambda d: d.pop("frame"), "frame"),
    (lambda d: d.__setitem__("variants", []), "variants"),
    (lambda d: d.pop("variants"), "variants"),
    (lambda d: d["variants"][0].pop("path"), "missing 'id'/'path'"),
    (lambda d: d["variants"][0].pop("id"), "missing 'id'/'path'"),
    (lambda d: d["variants"].append(dict(d["variants"][0])), "duplicate id"),
    (lambda d: d.pop("instances"), "instances"),
    (lambda d: d["instances"][3].__setitem__("variant", "ghost"), "unknown variant"),
    (lambda d: d["instances"][3].pop("variant"), "unknown variant"),
    (lambda d: d["instances"][3].pop("pos"), "'pos'"),
    (lambda d: d["instances"][3].__setitem__("pos", [0.0, 1.0]), "'pos'"),
    (lambda d: d["instances"][3].__setitem__("pos", ["foo", 1.0, 2.0]), "'pos'"),
    (lambda d: d["instances"][3].__setitem__("pos", [True, 1.0, 2.0]), "'pos'"),
    (lambda d: d["instances"][3].__setitem__("pos", [float("inf"), 1.0, 2.0]), "'pos'"),
    (lambda d: d["instances"][3].__setitem__("yaw", "0.5"), "'yaw'"),
    (lambda d: d["instances"][3].__setitem__("yaw", float("nan")), "'yaw'"),
    (lambda d: d["instances"][3].__setitem__("scale", 0.0), "must be > 0"),
    (lambda d: d["instances"][3].__setitem__("scale", -1.0), "must be > 0"),
    (lambda d: d["instances"][3].__setitem__("scale", [1.0, 1.0, 1.0]), "'scale'"),
    (lambda d: d["instances"].__setitem__(3, "not an object"), "not an object"),
    (lambda d: d["region"].__setitem__("min", [0.0]), "region.min"),
    (lambda d: d["region"].__setitem__("ground_y", "low"), "region.ground_y"),
])
def test_validate_doc_catches_every_broken_field(tmp_path, mutate, needle):
    """GATE 1's teeth: the validator must REPORT each corruption. A validator that
    silently returns [] would let the emitter ship docs `carpet_loader` rejects."""
    doc, reg = _doc(tmp_path, count=6, seed=3)
    assert core.validate_doc(doc, reg.disk_paths()) == []
    mutate(doc)
    problems = core.validate_doc(doc, reg.disk_paths())
    assert problems, f"corruption ({needle}) was NOT reported"
    assert any(needle in p for p in problems), problems


def test_validate_doc_catches_unresolvable_variant(tmp_path):
    doc, reg = _doc(tmp_path, count=4, seed=1)
    disk = reg.disk_paths()
    disk["v0"] = str(tmp_path / "vanished.vply")
    problems = core.validate_doc(doc, disk)
    assert any("v0" in p and "cannot open" in p for p in problems), problems


def test_export_refuses_to_write_an_invalid_doc(tmp_path):
    doc, reg = _doc(tmp_path, count=4, seed=1)
    insts = doc["instances"]
    insts[2]["scale"] = -1.0
    out = tmp_path / "bad.instances.json"
    with pytest.raises(core.ExportError, match="FAILED validation"):
        core.export_instances(insts, reg, str(out), region=doc["region"])
    assert not out.exists()


# --- TRS-only (proxy read-back) ----------------------------------------------
def test_proxy_uniform_scale_and_yaw_only():
    ok = core.instance_from_proxy_trs("v", (1.0, 2.0, 3.0), (0.0, 0.0, 0.5), (2.0, 2.0, 2.0), 9)
    assert ok == {"variant": "v", "pos": [1.0, 2.0, 3.0], "yaw": 0.5, "scale": 2.0, "seed": 9}

    with pytest.raises(core.ExportError, match="NON-UNIFORM"):
        core.instance_from_proxy_trs("v", (0, 0, 0), (0, 0, 0), (1.0, 1.0, 2.0), 0)
    with pytest.raises(core.ExportError, match="non-positive"):
        core.instance_from_proxy_trs("v", (0, 0, 0), (0, 0, 0), (-1.0, -1.0, -1.0), 0)
    with pytest.raises(core.ExportError, match="TILTED"):
        core.instance_from_proxy_trs("v", (0, 0, 0), (0.3, 0.0, 0.0), (1, 1, 1), 0)
    with pytest.raises(core.ExportError, match="TILTED"):
        core.instance_from_proxy_trs("v", (0, 0, 0), (0.0, 0.3, 0.0), (1, 1, 1), 0)
    with pytest.raises(core.ExportError, match="non-finite"):
        core.instance_from_proxy_trs("v", (0, float("nan"), 0), (0, 0, 0), (1, 1, 1), 0)


def test_proxy_shear_is_rejected():
    """`Matrix.decompose()` CANNOT see shear (it returns loc/quat/scale), so a proxy yawed
    45 degrees under a parent scaled (2, 1, sqrt(2.5)) decomposes to a perfectly uniform
    scale and passes every TRS check — while emitting a yaw 1.25 degrees off the authored
    one. Only the raw 3x3 columns carry the fact, so they must be checked."""
    c, s = math.cos(math.pi / 4), math.sin(math.pi / 4)
    parent = (2.0, 1.0, math.sqrt(2.5))                 # non-uniform scale on the PARENT
    cols = [(parent[0] * c, parent[1] * s, 0.0),        # diag(parent) @ R_z(45deg)
            (parent[0] * -s, parent[1] * c, 0.0),
            (0.0, 0.0, parent[2])]
    # the real shear signal: columns 0 and 1 are NOT perpendicular
    assert sum(a * b for a, b in zip(cols[0], cols[1])) == pytest.approx(-1.5)
    # ...while the decomposition looks innocent (uniform scale, plausible yaw)
    decomposed_scale = (1.5811388, 1.5811388, 1.5811388)
    core.instance_from_proxy_trs("v", (0, 0, 0), (0, 0, 0.76358), decomposed_scale, 0)

    with pytest.raises(core.ExportError, match="SHEAR"):
        core.instance_from_proxy_trs("v", (0, 0, 0), (0, 0, 0.76358), decomposed_scale, 0,
                                     basis_cols=cols)
    with pytest.raises(core.ExportError, match="SHEAR"):
        core.check_no_shear(cols, "proxy 'carpet_00000'")

    # an honest yaw + uniform scale basis stays accepted (the check must not be a blanket no)
    good = [(2.0 * c, 2.0 * s, 0.0), (2.0 * -s, 2.0 * c, 0.0), (0.0, 0.0, 2.0)]
    core.check_no_shear(good)
    assert core.instance_from_proxy_trs("v", (1, 2, 3), (0, 0, math.pi / 4),
                                        (2.0, 2.0, 2.0), 5, basis_cols=good)["scale"] == 2.0
    with pytest.raises(core.ExportError, match="non-finite 3x3"):
        core.check_no_shear([(float("nan"), 0, 0), (0, 1, 0), (0, 0, 1)])
    with pytest.raises(core.ExportError, match="malformed 3x3"):
        core.check_no_shear([(1, 0), (0, 1, 0), (0, 0, 1)])


def test_uniform_scale_tolerance_is_relative_not_absolute():
    """An ABSOLUTE span tolerance waves through a 2:1 squash whose components are merely
    small ((1e-4, 2e-4, 1e-4)) and emits their mean as the scalar scale."""
    with pytest.raises(core.ExportError, match="NON-UNIFORM"):
        core.instance_from_proxy_trs("v", (0, 0, 0), (0, 0, 0), (1e-4, 2e-4, 1e-4), 0)
    # a big-but-truly-uniform proxy is still fine, and so is float noise at that magnitude
    assert core.instance_from_proxy_trs("v", (0, 0, 0), (0, 0, 0),
                                        (500.0, 500.0, 500.0), 0)["scale"] == 500.0
    assert core.instance_from_proxy_trs("v", (0, 0, 0), (0, 0, 0),
                                        (2e-4, 2e-4 + 1e-9, 2e-4), 0)["scale"] > 0.0
    # an all-zero scale must still be caught (near-zero denominator guard, then non-positive)
    with pytest.raises(core.ExportError, match="non-positive"):
        core.instance_from_proxy_trs("v", (0, 0, 0), (0, 0, 0), (0.0, 0.0, 0.0), 0)


def test_yaw_is_wrapped_canonically():
    """Proxy yaw read back from Blender arrives already wrapped to (-pi, pi]; wrapping the
    parametric side too keeps the two byte-comparable (the e2e anti-pre-conversion check
    compares them)."""
    assert core.instance("v", (0, 0, 0), 5.0, 1.0, 0)["yaw"] == pytest.approx(5.0 - 2 * math.pi)
    assert core.instance("v", (0, 0, 0), -math.pi, 1.0, 0)["yaw"] == pytest.approx(math.pi)
    assert core.instance("v", (0, 0, 0), 0.4, 1.0, 0)["yaw"] == pytest.approx(0.4)


# --- scatter determinism -----------------------------------------------------
def test_scatter_is_deterministic_and_in_region():
    region = core.make_region((-3.0, 5.0), (7.0, 9.0), 1.25)
    a = core.scatter_region(region, ["x", "y"], 40, 11, scale_range=(0.5, 1.5))
    b = core.scatter_region(region, ["x", "y"], 40, 11, scale_range=(0.5, 1.5))
    c = core.scatter_region(region, ["x", "y"], 40, 12, scale_range=(0.5, 1.5))
    assert a == b, "same seed must replay byte-identically"
    assert a != c
    for inst in a:
        x, y, z = inst["pos"]
        assert -3.0 <= x <= 7.0 and 5.0 <= y <= 9.0
        assert z == 1.25                     # blender_zup: pos[2] is the UP axis
        assert 0.5 <= inst["scale"] <= 1.5
        assert inst["variant"] in ("x", "y")
    assert len({inst["seed"] for inst in a}) == len(a)


def test_scatter_min_dist_spacing():
    region = core.make_region((0.0, 0.0), (10.0, 10.0))
    out = core.scatter_region(region, ["x"], 60, 5, min_dist=1.0)
    pts = [(i["pos"][0], i["pos"][1]) for i in out]
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            d = math.dist(pts[i], pts[j])
            assert d >= 1.0 - 1e-9, f"pair {i},{j} spaced {d}"


def test_scatter_rejects_degenerate_args():
    region = core.make_region((0.0, 0.0), (1.0, 1.0))
    with pytest.raises(core.ExportError, match="at least one variant"):
        core.scatter_region(region, [], 3, 0)
    with pytest.raises(core.ExportError, match="strictly positive"):
        core.scatter_region(region, ["x"], 3, 0, scale_range=(0.0, 1.0))
    with pytest.raises(core.ExportError, match="below min"):
        core.scatter_region(core.make_region((5.0, 5.0), (0.0, 0.0)), ["x"], 3, 0)


# --- write guards + metrics --------------------------------------------------
@pytest.mark.parametrize("path", [
    "datasets/x.instances.json",
    "/home/lukas/splatworld/assets/raw/pixel4/x.json",
    "/media/lukas/gg/photoscan/x.json",
])
def test_write_refuses_protected_source_roots(path):
    assert core.is_protected_write(path)
    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.write_doc({"schema": core.SCHEMA}, path)


def test_write_refuses_a_RELATIVE_out_inside_a_protected_root(tmp_path, monkeypatch):
    """The guard is a path-SEGMENT match, so it only sees a protected root in an ABSOLUTE
    path: with cwd inside `datasets/` and `--out probe.instances.json`, the raw relative
    name has no segment to match and the write used to FAIL OPEN — the carpet landed in a
    read-only SOURCE root (invariant #4) while only the metrics write refused."""
    src_root = tmp_path / "datasets"
    src_root.mkdir()
    monkeypatch.chdir(src_root)
    assert not core.is_protected_write("probe.instances.json")   # the raw name looks clean
    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.write_doc({"schema": core.SCHEMA}, "probe.instances.json")
    assert not (src_root / "probe.instances.json").exists(), "wrote into a SOURCE root"
    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.write_metrics({"ok": True}, ".")
    assert not (src_root / core.METRICS_NAME).exists()

    # and the whole export path refuses, leaving nothing behind
    disk = _write_tiny_asset(tmp_path / "v.vply", n=4)
    reg = core.collect_variants([disk], None)
    region = core.make_region((-1.0, -1.0), (1.0, 1.0))
    insts = core.scatter_region(region, reg.ids(), 3, 1)
    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.export_instances(insts, reg, "probe.instances.json", region=region)
    assert list(src_root.iterdir()) == []

    # a relative out OUTSIDE any protected root still works (the guard is not a blanket no)
    monkeypatch.chdir(tmp_path)
    core.export_instances(insts, reg, "fine.instances.json", region=region)
    assert (tmp_path / "fine.instances.json").exists()


def test_write_allows_lookalike_paths(tmp_path):
    assert not core.is_protected_write(str(tmp_path / "my_datasets" / "x.json"))
    assert not core.is_protected_write(str(tmp_path / "assets" / "built" / "x.json"))


def test_write_refuses_a_SYMLINK_into_a_protected_root(tmp_path):
    """The guard resolves SYMLINKS, not just relative paths.

    `abspath` does purely lexical cleanup and resolves nothing, so any symlink in the path
    defeated the protected-SEGMENT match: `sneaky_dir -> datasets/` gave a target with no
    `datasets` segment to see, and the write landed in a read-only SOURCE root (invariant
    #4). Both shapes are covered — a symlinked DIRECTORY component and a symlinked FINAL
    FILE — because `realpath` must resolve every component, including the last.

    The `datasets/` root here is a FAKE one under tmp_path. Never point this at real
    source data.
    """
    src_root = tmp_path / "datasets"                 # FAKE source root
    src_root.mkdir()
    victim = src_root / "target.json"
    victim.write_text("ORIGINAL SOURCE DATA")

    (tmp_path / "sneaky_dir").symlink_to(src_root)             # symlinked DIRECTORY
    (tmp_path / "sneaky_file.json").symlink_to(victim)         # symlinked FILE

    # the lexical guard genuinely cannot see it — that is the bug, stated
    assert not core.is_protected_write(str(tmp_path / "sneaky_dir" / "x.json"))

    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.write_doc({"schema": core.SCHEMA}, str(tmp_path / "sneaky_dir" / "x.json"))
    assert not (src_root / "x.json").exists(), "wrote into a SOURCE root via a symlink"

    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.write_doc({"schema": core.SCHEMA}, str(tmp_path / "sneaky_file.json"))
    assert victim.read_text() == "ORIGINAL SOURCE DATA", "clobbered SOURCE data"

    # write_metrics takes a DIRECTORY and must resolve it the same way
    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.write_metrics({"ok": True}, str(tmp_path / "sneaky_dir"))
    assert not (src_root / core.METRICS_NAME).exists()

    # and the whole export path refuses through the symlink, leaving the root untouched
    disk = _write_tiny_asset(tmp_path / "v.vply", n=4)
    reg = core.collect_variants([disk], None)
    region = core.make_region((-1.0, -1.0), (1.0, 1.0))
    insts = core.scatter_region(region, reg.ids(), 3, 1)
    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.export_instances(insts, reg, str(tmp_path / "sneaky_dir" / "c.instances.json"),
                              region=region)
    assert sorted(p.name for p in src_root.iterdir()) == ["target.json"]


def test_write_refuses_a_NAMED_protected_root_that_SYMLINKS_OUT(tmp_path):
    """LATENT hole in a realpath-ONLY guard, closed by matching both resolutions.

    Resolving symlinks correctly closes links pointing INTO a protected root — but it also
    resolves a protected root that IS a symlink OUT of the match. The day `datasets` becomes
    `datasets -> /media/lukas/gg/clips` (plausible: that drive already holds data),
    `--out datasets/x.json` realpaths to a path with no protected segment and the write went
    through. The author NAMED a read-only SOURCE root; that is a refusal whatever it points
    at. `_resolve_write_target` therefore matches the lexical `abspath` AND the `realpath`
    and refuses if EITHER hits.

    Both roots here are FAKE, under tmp_path. Never point this at real source data."""
    elsewhere = tmp_path / "gg_clips"                   # NOT a protected name
    elsewhere.mkdir()
    (tmp_path / "datasets").symlink_to(elsewhere)       # FAKE protected root, symlinked OUT
    named = tmp_path / "datasets" / "x.instances.json"

    # the hole, stated: realpath alone sees nothing to refuse...
    assert not core.is_protected_write(os.path.realpath(named))
    # ...while the path the author actually named is protected
    assert core.is_protected_write(str(named))

    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.write_doc({"schema": core.SCHEMA}, str(named))
    assert list(elsewhere.iterdir()) == [], "wrote through a symlinked-OUT SOURCE root"

    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.write_metrics({"ok": True}, str(tmp_path / "datasets"))
    assert list(elsewhere.iterdir()) == []

    disk = _write_tiny_asset(tmp_path / "v.vply", n=4)
    reg = core.collect_variants([disk], None)
    region = core.make_region((-1.0, -1.0), (1.0, 1.0))
    insts = core.scatter_region(region, reg.ids(), 3, 1)
    with pytest.raises(core.ExportError, match="read-only SOURCE"):
        core.export_instances(insts, reg, str(named), region=region)
    assert list(elsewhere.iterdir()) == []


def test_write_guard_does_not_OVER_refuse_legitimate_destinations(tmp_path, monkeypatch):
    """Matching BOTH abspath and realpath must not turn the guard into a blanket no. Every
    legitimate destination shape is enumerated here so a future tightening of
    `is_protected_write` / `_resolve_write_target` has to keep them all writable."""
    for rel in ("my_datasets_backup", "my_datasets", "assets/built/pxl", "godot/gs_assets",
                "datasetsX", "predatasets", "a.datasets.b"):
        d = tmp_path / rel
        d.mkdir(parents=True)
        core.write_doc({"schema": core.SCHEMA}, str(d / "c.instances.json"))
        assert (d / "c.instances.json").exists(), rel
        assert core.write_metrics({"ok": True}, str(d)), rel

    # a FILE named `datasets.json` is not a `datasets/` directory
    out = tmp_path / "out"
    out.mkdir()
    core.write_doc({"schema": core.SCHEMA}, str(out / "datasets.json"))
    assert (out / "datasets.json").exists()

    # a symlink resolving OUTSIDE any protected root
    real = tmp_path / "real_out"
    real.mkdir()
    (tmp_path / "link_to_fine_dir").symlink_to(real)
    core.write_doc({"schema": core.SCHEMA}, str(tmp_path / "link_to_fine_dir" / "ok.json"))
    assert (real / "ok.json").exists()

    # a NEW (nonexistent) final component, a BARE relative name, and a relative `..` walk
    monkeypatch.chdir(out)
    core.write_doc({"schema": core.SCHEMA}, "brand_new.instances.json")
    assert (out / "brand_new.instances.json").exists()
    core.write_doc({"schema": core.SCHEMA}, "../real_out/via_dotdot.json")
    assert (real / "via_dotdot.json").exists()


def test_a_NON_SERIALIZABLE_value_raises_ExportError_and_leaks_no_temp(tmp_path):
    """`_atomic_write_json` caught only `(OSError, ValueError)`, so a non-JSON-serializable
    VALUE escaped as a raw `TypeError`: it leaked its temp file AND made `_try_write_metrics`
    violate its documented "never raises" (the secondary write then replaced the real
    diagnosis with a TypeError from a different call).

    Reachable from caller data, no monkeypatch: `validate_doc` ignores extra keys on `region`
    and `build_doc` copies `region` verbatim, so one stray object in a caller-supplied region
    reaches `json.dump` in both the doc and the metrics."""
    doc, reg = _doc(tmp_path, count=3, seed=13)
    region = dict(doc["region"])
    region["author_note"] = object()                 # not JSON-serializable
    # the reachability half: nothing upstream of the write rejects it
    assert core.validate_doc(
        core.build_doc(core.FRAME_BLENDER, reg, doc["instances"], region),
        reg.disk_paths()) == []

    out = tmp_path / "carpet.instances.json"
    with pytest.raises(core.ExportError, match="write failed"):
        core.export_instances(doc["instances"], reg, str(out), region=region)
    assert not out.exists()
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == [], "temp left"

    # write_doc directly, and the "never raises" helper
    with pytest.raises(core.ExportError, match="write failed"):
        core.write_doc({"schema": core.SCHEMA, "x": object()}, str(tmp_path / "d.json"))
    assert core._try_write_metrics({"ok": True, "x": object()}, str(tmp_path)) is None
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == [], "temp left"


def test_symlink_guard_does_not_OVER_refuse(tmp_path):
    """The realpath resolution must not turn into a blanket no: a symlink that resolves
    OUTSIDE any protected root still writes, and so do the ordinary carpet destinations
    (`assets/built/`, `godot/gs_assets/`, a `my_datasets_backup/` lookalike)."""
    real = tmp_path / "real_out"
    real.mkdir()
    (tmp_path / "link_to_fine_dir").symlink_to(real)
    core.write_doc({"schema": core.SCHEMA}, str(tmp_path / "link_to_fine_dir" / "ok.json"))
    assert (real / "ok.json").exists()          # followed the link, wrote, no refusal

    for rel in ("my_datasets_backup", "assets/built", "godot/gs_assets"):
        d = tmp_path / rel
        d.mkdir(parents=True)
        core.write_doc({"schema": core.SCHEMA}, str(d / "c.instances.json"))
        assert (d / "c.instances.json").exists(), rel
        assert core.write_metrics({"ok": True}, str(d))


def test_out_must_be_json_and_cannot_truncate_an_asset(tmp_path):
    """`--out` opens its target with mode "w", which TRUNCATES it. A mistyped variant path
    (`--out godot/gs_assets/pxl_144634.vply`) therefore replaced a ~108 MB derived asset
    with a few KB of JSON and reported PASS. `gs_assets/` is correctly NOT a protected root,
    so the structural rule is the contract's own shape: the target must end in `.json`."""
    precious = _write_tiny_asset(tmp_path / "precious_asset.vply", n=9)
    before = Path(precious).read_bytes()

    doc, reg = _doc(tmp_path, count=3, seed=3)
    for bad in (precious, str(tmp_path / "carpet.instances"), str(tmp_path / "c.JSONX")):
        with pytest.raises(core.ExportError, match="must end in"):
            core.export_instances(doc["instances"], reg, bad, region=doc["region"])
    assert Path(precious).read_bytes() == before, "truncated a non-carpet target"

    # the contract's own form, and an upper-case extension, still write
    for good in ("meadow.instances.json", "SHOUTY.JSON"):
        core.export_instances(doc["instances"], reg, str(tmp_path / good), region=doc["region"])
        assert (tmp_path / good).exists(), good


def test_non_finite_proxy_size_is_a_problem_and_never_reaches_the_json(tmp_path):
    """`--proxy-size nan` was the one numeric input nothing validated: it is not fed to the
    scatter, so it flowed straight into the sidecar as a literal `NaN` — which Godot's
    JSON.parse_string, jq and strict JS all REJECT — while the export reported PASS. So
    invariant #7's artifact was unreadable *and* green."""
    doc, reg = _doc(tmp_path, count=3, seed=6)
    disk = reg.disk_paths()
    out = str(tmp_path / "o.instances.json")
    for bad in (float("nan"), float("inf"), float("-inf"), 0.0, -1.5):
        m = core.build_metrics(doc, disk, [], bad, out)
        assert m["ok"] is False, bad
        assert any("proxy_size" in p for p in m["problems"]), (bad, m["problems"])
        assert m["proxy_size"] is None, bad          # None, not NaN: valid JSON
        # the sidecar it produces must be strictly parseable (no NaN/Infinity literals)
        raw = Path(core.write_metrics(m, str(tmp_path))).read_text()
        assert "NaN" not in raw and "Infinity" not in raw, raw
        json.loads(raw, parse_constant=_reject_constant)

    with pytest.raises(core.ExportError, match="proxy_size"):
        core.export_instances(doc["instances"], reg, out, region=doc["region"],
                              proxy_size=float("nan"))
    assert not Path(out).exists()
    # a sane proxy_size is untouched by the check
    assert core.build_metrics(doc, disk, [], 1.5, out)["proxy_size"] == 1.5


def test_allow_nan_is_the_structural_backstop(tmp_path):
    """Even if a future field smuggles a non-finite number past every validator, it must not
    reach disk as invalid JSON. `json.dump(allow_nan=False)` raises instead, and the atomic
    temp-file write means the previous file is not left truncated."""
    good = tmp_path / "c.instances.json"
    core.write_doc({"schema": core.SCHEMA, "instances": []}, str(good))
    intact = good.read_text()
    with pytest.raises(core.ExportError, match="write failed"):
        core.write_doc({"schema": core.SCHEMA, "sneaky": float("inf")}, str(good))
    assert good.read_text() == intact, "a rejected write truncated the previous file"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == [], "temp left"


def _reject_constant(name):
    raise AssertionError("non-finite JSON literal %r on disk" % name)


# --- an ok:true sidecar implies the carpet beside it landed (invariant #7) -----
# NB: deliberately NOT "the sidecar always describes the latest attempt" — `export_instances`
# explicitly disclaims that, because a phase-1 failure leaves the previous coherent pair.
def test_a_failed_export_leaves_a_RED_sidecar(tmp_path):
    """No failure path used to write a sidecar at all, so after ANY failed export the
    `metrics_carpet_export.json` on disk was the last SUCCESSFUL run's `{"ok": true}` —
    describing a carpet it did not describe. A consumer gating on the sidecar saw GREEN
    after a failure."""
    doc, reg = _doc(tmp_path, count=4, seed=8)
    out = tmp_path / "carpet.instances.json"
    core.export_instances(doc["instances"], reg, str(out), region=doc["region"])
    green = json.loads((tmp_path / core.METRICS_NAME).read_text())
    assert green["ok"] is True

    bad = [dict(i) for i in doc["instances"]]
    bad[0]["scale"] = -1.0                       # a doc the loader would reject
    with pytest.raises(core.ExportError, match="FAILED validation"):
        core.export_instances(bad, reg, str(out), region=doc["region"])

    side = json.loads((tmp_path / core.METRICS_NAME).read_text())
    assert side["ok"] is False, "sidecar is still GREEN after a failed export"
    assert side != green, "sidecar still describes the PREVIOUS successful attempt"
    assert any("scale" in p for p in side["problems"]), side["problems"]
    # the previous good carpet is untouched — a failed attempt replaces nothing
    assert json.loads(out.read_text()) == doc


def test_a_failed_metrics_write_does_not_replace_the_carpet(tmp_path):
    """ATOMICITY. The carpet used to be written BEFORE the metrics, so a metrics write that
    failed (sidecar path unwritable / a directory) destroyed and replaced the previous
    carpet and *then* reported FAIL — the one failure mode where "nothing is written on
    failure" did not hold. Phase 1 now writes the RED sidecar first, so an unwritable sidecar
    aborts before the carpet is ever touched."""
    doc, reg = _doc(tmp_path, count=4, seed=9)
    out = tmp_path / "carpet.instances.json"
    out.write_text('{"PREVIOUS_CARPET": true}')
    (tmp_path / core.METRICS_NAME).mkdir()          # unwritable: it is a DIRECTORY

    with pytest.raises(core.ExportError):
        core.export_instances(doc["instances"], reg, str(out), region=doc["region"])
    assert json.loads(out.read_text()) == {"PREVIOUS_CARPET": True}, \
        "a failed export replaced the previous carpet"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == [], "temp left"


def test_carpet_target_ALIASING_the_sidecar_is_refused(tmp_path):
    """The carpet and its sidecar must be DIFFERENT files, checked on resolved paths.

    Found by an independent lens AFTER the two-phase protocol shipped, and caused BY it:
    when `--out` aliases the sidecar, phase 3 (the green flip) writes the sidecar OVER the
    carpet it is meant to certify, so the export exits 0 / PASS having shipped an `ok:true`
    sidecar and NO carpet — and destroys any carpet already at that path. The phase order is
    what made it destructive (under metrics-then-carpet the carpet survived), and the
    operator's `filter_glob="*.json"` lists the sidecar right next to the carpets, so it is
    reachable by a click, not just by a typo.

    Three spellings, all refused. Spelling 3 is why the check compares RESOLVED paths rather
    than basenames — there `--out` looks perfectly normal and the SIDECAR is the alias."""
    doc, reg = _doc(tmp_path, count=4, seed=5)

    # 1. --out IS the sidecar name.
    alias = tmp_path / core.METRICS_NAME
    with pytest.raises(core.ExportError, match="metrics sidecar"):
        core.export_instances(doc["instances"], reg, str(alias), region=doc["region"])
    assert not alias.exists(), "refused export still created the aliased file"

    # 2. Same, but a real carpet already lives there — it must SURVIVE.
    alias.write_text('{"PREVIOUS_CARPET": true}')
    with pytest.raises(core.ExportError, match="metrics sidecar"):
        core.export_instances(doc["instances"], reg, str(alias), region=doc["region"])
    assert json.loads(alias.read_text()) == {"PREVIOUS_CARPET": True}, \
        "the aliased carpet was destroyed"
    alias.unlink()

    # 3. The SIDECAR is a symlink to a normally-named carpet, so the sidecar write aliases.
    real = tmp_path / "meadow.instances.json"
    real.write_text('{"PREVIOUS_CARPET": true}')
    (tmp_path / core.METRICS_NAME).symlink_to(real)
    with pytest.raises(core.ExportError, match="metrics sidecar"):
        core.export_instances(doc["instances"], reg, str(real), region=doc["region"])
    assert json.loads(real.read_text()) == {"PREVIOUS_CARPET": True}, \
        "the symlink-aliased carpet was destroyed"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == [], "temp left"


def test_a_normal_carpet_beside_its_sidecar_still_exports(tmp_path):
    """Over-refusal guard for the above: the ORDINARY layout — a carpet and its sidecar as
    two separate files in one directory — must keep working, including a second export into
    the same directory and a carpet whose name merely CONTAINS the sidecar's stem."""
    doc, reg = _doc(tmp_path, count=4, seed=5)
    for name in ("meadow.instances.json",
                 "metrics_carpet_export_backup.instances.json",  # contains the stem
                 "a.instances.json"):
        out = tmp_path / name
        core.export_instances(doc["instances"], reg, str(out), region=doc["region"])
        assert json.loads(out.read_text())["schema"] == core.SCHEMA
        assert json.loads((tmp_path / core.METRICS_NAME).read_text())["ok"] is True


def test_a_readonly_sidecar_export_LANDS_and_resets_the_mode(tmp_path):
    """The chmod-444 sidecar case, with the ACTUAL behaviour pinned.

    This test used to accept `landed = True` OR `False`, so it pinned nothing — a regression
    to "refuse, leaving a half-applied export" would have passed it. The real behaviour:
    `os.replace` over a read-only FILE is governed by the DIRECTORY's permissions, so a
    chmod-444 sidecar does NOT block anything. The export COMPLETES, both artifacts are
    fresh, and the sidecar's mode is reset to what a fresh write gets (replace moves the
    temp file's inode — and therefore its mode — into place), i.e. 444 is GONE."""
    doc, reg = _doc(tmp_path, count=4, seed=10)
    out = tmp_path / "carpet.instances.json"
    core.export_instances(doc["instances"], reg, str(out), region=doc["region"])
    side_path = tmp_path / core.METRICS_NAME
    fresh_mode = stat.S_IMODE(side_path.stat().st_mode)
    assert fresh_mode != 0o444, "fixture assumption: a fresh sidecar is writable"
    side_path.chmod(0o444)

    metrics = core.export_instances(doc["instances"], reg, str(out), region=doc["region"])
    assert metrics["ok"] is True
    side = json.loads(side_path.read_text())
    assert side == metrics and side["ok"] is True
    assert json.loads(out.read_text()) == doc
    assert stat.S_IMODE(side_path.stat().st_mode) == fresh_mode, \
        "the 444 survived: the sidecar was written in place, not replaced atomically"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == [], "temp left"


# --- MAJOR-1: the two-phase sidecar protocol ---------------------------------
def test_export_write_order_is_RED_sidecar_then_carpet_then_GREEN(tmp_path, monkeypatch):
    """The write ORDER is the whole mechanism, so it is asserted directly.

    Single-write history, both orders shipped and both the same defect with the operands
    swapped: carpet-then-metrics left the carpet replaced with the previous run's `ok:true`
    sidecar; metrics-then-carpet landed `ok:true` and then failed to write the carpet. Two
    phases (red -> carpet -> green) remove the window instead of moving it.

    Also pins the SIZE argument that makes the RLIMIT_FSIZE case degrade safely: the RED
    sidecar must be the BIGGER of the two, so a per-file limit trips at phase 1 (nothing
    written) rather than after the carpet."""
    doc, reg = _doc(tmp_path, count=4, seed=12)
    out = tmp_path / "carpet.instances.json"
    seen, sizes = [], {}
    real = core._atomic_write_json

    def spy(obj, path):
        if os.path.basename(path) == out.name:
            tag = "carpet"
        else:
            tag = "sidecar:green" if obj.get("ok") else "sidecar:red"
            sizes[tag] = len(json.dumps(core._json_safe(obj), indent=2, allow_nan=False))
            if tag == "sidecar:red":
                assert any(core.IN_PROGRESS_PROBLEM in p for p in obj["problems"]), obj
        seen.append(tag)
        return real(obj, path)

    monkeypatch.setattr(core, "_atomic_write_json", spy)
    core.export_instances(doc["instances"], reg, str(out), region=doc["region"])
    assert seen == ["sidecar:red", "carpet", "sidecar:green"], seen
    assert sizes["sidecar:red"] > sizes["sidecar:green"], sizes

    # the happy path still ENDS green, with no in-progress marker left behind
    side = json.loads((tmp_path / core.METRICS_NAME).read_text())
    assert side["ok"] is True and side["problems"] == []
    assert json.loads(out.read_text()) == doc


# Killed with SIGKILL exactly in the phase-1 -> phase-3 window. Uncatchable, so it is a
# faithful stand-in for OOM / `kill -9` / a power cut — and for Ctrl-C, which behaves the
# same way here (`KeyboardInterrupt` is a `BaseException`, so no `except` in
# `export_instances` sees it either). Run out-of-process because the process dies.
_KILL_IN_WINDOW = r'''
import os, signal, sys
sys.path.insert(0, sys.argv[1])
from precompute.tools import carpet_export_core as core

tmp, disk = sys.argv[2], sys.argv[3]
out = os.path.join(tmp, "carpet.instances.json")
reg = core.collect_variants([disk], None)
region = core.make_region((-8.0, -8.0), (8.0, 8.0))
insts = core.scatter_region(region, reg.ids(), 400, 3)

core.write_doc = lambda *a, **k: os.kill(os.getpid(), signal.SIGKILL)
core.export_instances(insts, reg, out, region=region, requested_count=400)
print("NOT REACHED")
'''


def test_a_KILL_in_the_write_window_cannot_leave_a_GREEN_sidecar(tmp_path):
    """GATE (b): a kill between the sidecar and the carpet must leave `ok:false` (or an
    untouched pair) — never GREEN over a carpet that was never written.

    Under the previous metrics-then-carpet order this produced exactly that: `sidecar ok=True
    instance_count=400000` beside the PREVIOUS carpet (or, as here, none at all), because
    `KeyboardInterrupt`/SIGKILL reach no handler. Nothing here monkeypatches the protocol —
    only the moment of death is scripted."""
    disk = _write_tiny_asset(tmp_path / "v.vply", n=5)
    script = tmp_path / "kill_in_window.py"
    script.write_text(_KILL_IN_WINDOW)
    proc = subprocess.run([sys.executable, str(script), str(REPO), str(tmp_path), disk],
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == -signal.SIGKILL, (proc.returncode, proc.stdout, proc.stderr)
    assert "NOT REACHED" not in proc.stdout

    out = tmp_path / "carpet.instances.json"
    assert not out.exists(), "the carpet write never ran, so there must be no carpet"
    side = json.loads((tmp_path / core.METRICS_NAME).read_text())
    assert side["ok"] is False, "GREEN sidecar for a carpet that was never written"
    assert any(core.IN_PROGRESS_PROBLEM in p for p in side["problems"]), side["problems"]


# A per-file-size limit inside the write window. `RLIMIT_FSIZE` models a disk quota / EFBIG
# too, and it is the case the OLD order could not survive: the limit ADMITTED the small green
# sidecar and REJECTED the larger red restate, so green-over-stale-carpet was the outcome.
# Run out-of-process because the limit is process-wide.
_RLIMIT_IN_WINDOW = r'''
import json, os, resource, signal, sys
sys.path.insert(0, sys.argv[1])
from precompute.tools import carpet_export_core as core

tmp, disk = sys.argv[2], sys.argv[3]
out = os.path.join(tmp, "carpet.instances.json")
reg = core.collect_variants([disk], None)
region = core.make_region((-40.0, -40.0), (40.0, 40.0))

# a PREVIOUS successful export: a small carpet and its GREEN sidecar
prev = core.scatter_region(region, reg.ids(), 4, 1)
core.export_instances(prev, reg, out, region=region, requested_count=4)

# the attempt that must not be able to lie: a much bigger carpet
big = core.scatter_region(region, reg.ids(), 1200, 2)
doc = core.build_doc(core.FRAME_BLENDER, reg, big, region)
m = core.build_metrics(doc, reg.disk_paths(), [], 1.0, out, requested_count=1200)
green = json.dumps(core._json_safe(m), indent=2, allow_nan=False) + "\n"
limit = len(green.encode("utf-8")) + 8      # GREEN fits, RED (marker appended) does not

# Without ignoring SIGXFSZ, exceeding the limit KILLS the process instead of returning
# EFBIG, and we would be re-testing the kill path rather than the size-limit path.
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
try:
    core.export_instances(big, reg, out, region=region, requested_count=1200)
    print("RESULT completed")
except core.ExportError:
    print("RESULT refused")
'''


def test_a_FILE_SIZE_LIMIT_cannot_produce_a_GREEN_sidecar_for_an_unwritten_carpet(tmp_path):
    """GATE (a): the RLIMIT_FSIZE repro. Observed under the metrics-then-carpet order at
    `RLIMIT_FSIZE=693` (green sidecar 653 B): `sidecar ok=True problems=[] instance_cnt=1200`
    while the carpet on disk was the previous run's 4 instances.

    The invariant asserted is the one that was violated: a GREEN sidecar must describe the
    carpet actually beside it. Phase ordering makes the RED sidecar the bigger write, so a
    limit that rejects it trips at phase 1 and NOTHING is written — the previous carpet and
    its previous (consistent) sidecar both survive."""
    disk = _write_tiny_asset(tmp_path / "v.vply", n=5)
    script = tmp_path / "rlimit_in_window.py"
    script.write_text(_RLIMIT_IN_WINDOW)
    proc = subprocess.run([sys.executable, str(script), str(REPO), str(tmp_path), disk],
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr[-3000:])
    assert "RESULT refused" in proc.stdout, proc.stdout + proc.stderr[-3000:]

    carpet = json.loads((tmp_path / "carpet.instances.json").read_text())
    side = json.loads((tmp_path / core.METRICS_NAME).read_text())
    assert not (side["ok"] and side["instance_count"] != len(carpet["instances"])), \
        "GREEN sidecar claims %d instances, carpet on disk has %d" % (
            side["instance_count"], len(carpet["instances"]))
    assert len(carpet["instances"]) == 4, "the previous carpet was replaced by a failed attempt"
    assert side["instance_count"] == 4


def test_sidecar_records_the_SCATTER_PARAMETERS(tmp_path):
    """NEW-C. The sidecar recorded `region`, `proxy_size` and the requested/placed counts but
    NOT the parameters that SHAPE the scatter — which is exactly why `--min-dist nan`
    degrading to "off" left no evidence on disk (its sidecar was byte-comparable to a run
    that never asked for spacing). Recording them also makes a carpet REPRODUCIBLE from its
    artifact: seed + region + counts + these four is the whole input."""
    doc, reg = _doc(tmp_path, count=4, seed=21)
    disk = reg.disk_paths()
    out = str(tmp_path / "c.instances.json")
    sp = core.scatter_params(21, 0.75, (0.0, 3.0), (0.9, 1.2))
    assert sp == {"seed": 21, "min_dist": 0.75,
                  "yaw_range": [0.0, 3.0], "scale_range": [0.9, 1.2]}

    m = core.build_metrics(doc, disk, [], 1.0, out, requested_count=4, scatter=sp)
    assert m["scatter"] == sp
    # the proxy / UI path has no scatter at all -> recorded as None, never invented
    assert core.build_metrics(doc, disk, [], 1.0, out)["scatter"] is None

    # it must survive the real export round-trip, on disk
    metrics = core.export_instances(doc["instances"], reg, out, region=doc["region"],
                                    requested_count=4, scatter=sp)
    side = json.loads((tmp_path / core.METRICS_NAME).read_text())
    assert side == metrics and side["scatter"] == sp

    # and it must stay STRICTLY parseable JSON: non-finite parameters normalize to null,
    # never to a `NaN` literal (which would also make _atomic_write_json's allow_nan raise).
    nf = core.scatter_params(3, float("nan"), (float("-inf"), 1.0), (1.0, float("inf")))
    assert nf == {"seed": 3, "min_dist": None,
                  "yaw_range": [None, 1.0], "scale_range": [1.0, None]}
    raw = Path(core.write_metrics(
        core.build_metrics(doc, disk, [], 1.0, out, scatter=nf), str(tmp_path))).read_text()
    assert "NaN" not in raw and "Infinity" not in raw, raw
    assert json.loads(raw, parse_constant=_reject_constant)["scatter"] == nf


def test_metrics_flags_problems_and_budget(tmp_path):
    doc, reg = _doc(tmp_path, count=3, seed=2)
    m = core.build_metrics(doc, reg.disk_paths(), [], 1.0, str(tmp_path / "o.json"))
    assert m["ok"] and not m["over_budget"]
    assert m["variant_point_counts"] == {"v0": 5, "v1": 6}
    assert m["rendered_points"] == sum(m["variant_point_counts"][i["variant"]]
                                       for i in doc["instances"])
    bad = core.build_metrics(doc, reg.disk_paths(), ["boom"], 1.0, str(tmp_path / "o.json"))
    assert bad["ok"] is False and bad["problems"] == ["boom"]


def test_metrics_fails_on_a_saturated_scatter(tmp_path):
    """Invariant #7: a metric must FAIL if the stage broke. `scatter_region` silently
    returns FEWER than `count` when min_dist saturates (50 requested over an 8x8 rect with
    min_dist 3 places 7), which used to report ok:true / problems:[] / exit 0."""
    region = core.make_region((-4.0, -4.0), (4.0, 4.0))
    disk = _write_tiny_asset(tmp_path / "v0.vply", n=5)
    reg = core.collect_variants([disk], None)
    insts = core.scatter_region(region, reg.ids(), 50, 7, min_dist=3.0)
    assert len(insts) < 15, "fixture no longer saturates; pick a tighter region/min_dist"

    doc = core.build_doc(core.FRAME_BLENDER, reg, insts, region)
    m = core.build_metrics(doc, reg.disk_paths(), [], 1.0, str(tmp_path / "o.json"),
                           requested_count=50)
    assert m["requested_count"] == 50 and m["placed_count"] == len(insts)
    assert m["ok"] is False
    assert any("shortfall" in p for p in m["problems"]), m["problems"]

    out = tmp_path / "saturated.instances.json"
    with pytest.raises(core.ExportError, match="shortfall"):
        core.export_instances(insts, reg, str(out), region=region, requested_count=50)
    assert not out.exists(), "a failed export must not write a carpet"
    # The sidecar IS written on failure, and says ok:false: the artifact on disk must
    # describe THIS attempt (see test_a_failed_export_leaves_a_RED_sidecar for why a
    # missing sidecar is worse than a red one — it leaves the last SUCCESS on disk).
    side = json.loads((tmp_path / core.METRICS_NAME).read_text())
    assert side["ok"] is False and any("shortfall" in p for p in side["problems"]), side


def test_metrics_tolerates_a_jitter_sized_shortfall(tmp_path):
    """The threshold must not be zero: a relaxed-Poisson scatter legitimately under-delivers
    a little. Only a MATERIAL shortfall (> MAX_SHORTFALL_FRAC) is a problem."""
    doc, reg = _doc(tmp_path, count=20, seed=5)
    disk = reg.disk_paths()
    out = str(tmp_path / "o.json")
    assert core.MAX_SHORTFALL_FRAC > 0.0
    # 20 placed of 21 requested (~5%) -> fine; 20 of 50 (60%) -> a problem
    assert core.build_metrics(doc, disk, [], 1.0, out, requested_count=21)["ok"] is True
    assert core.build_metrics(doc, disk, [], 1.0, out, requested_count=20)["ok"] is True
    assert core.build_metrics(doc, disk, [], 1.0, out, requested_count=50)["ok"] is False
    # the proxy/UI path has no request at all -> nothing to compare, never a problem
    none_m = core.build_metrics(doc, disk, [], 1.0, out)
    assert none_m["requested_count"] is None and none_m["ok"] is True
    assert none_m["placed_count"] == 20
    # build_metrics must not MUTATE the caller's problems list while appending its own
    caller_problems = []
    core.build_metrics(doc, disk, caller_problems, 1.0, out, requested_count=50)
    assert caller_problems == []


def test_export_writes_doc_and_metrics(tmp_path):
    doc, reg = _doc(tmp_path, count=4, seed=4)
    out = tmp_path / "meadow.instances.json"
    metrics = core.export_instances(doc["instances"], reg, str(out), region=doc["region"],
                                    proxy_size=1.5)
    written = json.loads(out.read_text())
    assert written == doc
    side = json.loads((tmp_path / core.METRICS_NAME).read_text())
    assert side == metrics and side["proxy_size"] == 1.5 and side["ok"]


# --- bpy independence --------------------------------------------------------
def test_core_needs_no_bpy():
    assert "bpy" not in sys.modules, "importing the core must not drag bpy in"


def test_core_import_surface_is_DEPENDENCY_FREE():
    """The stdlib-only property, asserted where it is actually observable: a FRESH
    interpreter importing the core must pull neither numpy nor bpy. (`sys.modules` in THIS
    process is useless for numpy — the test module imports it at the top.)

    This is the real content of the claim. What it is NOT is a claim that Blender could not
    import `ply_io` — see test_blender_CAN_import_ply_io_so_the_docstrings_must_not_claim_
    otherwise in test_blender_carpet_export.py, which checks the fact against real Blender."""
    probe = ("import sys; from precompute.tools import carpet_export_core; "
             "print(int('numpy' in sys.modules), int('bpy' in sys.modules))")
    proc = subprocess.run([sys.executable, "-c", probe], cwd=str(REPO),
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == ["0", "0"], (
        "the core's import surface grew a third-party dependency: numpy/bpy = %s"
        % proc.stdout.strip())


def test_the_ply_header_split_rationale_is_the_TRUE_one():
    """The extraction was justified in BOTH docstrings by "Blender's bundled interpreter has
    none of our conda deps, so the addon cannot import ply_io". That is FALSE — Blender 5.2
    bundles numpy 2.3.4 and `from precompute.core import ply_io` succeeds under
    `/snap/bin/blender`. Invariant #2 is honored either way; only the stated reason was
    wrong. This pins the corrected rationale so the refuted one cannot creep back."""
    for path, marker in ((REPO / "precompute" / "core" / "ply_header.py", "numpy 2.3.4"),
                         (REPO / "precompute" / "tools" / "carpet_export_core.py",
                          "bundles numpy")):
        doc = path.read_text().split('"""')[1]
        low = " ".join(doc.lower().split())      # whitespace-insensitive: these are prose
        assert re.search(r"not (for )?the reason", low), \
            "%s no longer refutes the false rationale" % path.name
        assert marker in doc, "%s no longer states the verified fact" % path.name
        # the TRUE reason must still be the headline one
        assert "one header parser" in low or "same function" in low or "one place" in low, \
            "%s no longer states the single-implementation reason" % path.name
    # ...and the single implementation it rests on is real
    assert ply_io._parse_header is ply_header.parse_header

    # WHOLE-FILE sweep, not just the module docstring. The docstring-only version of this
    # gate over-reached its own claim ("so the refuted one cannot creep back"): an
    # independent lens found the refuted sentence still asserted as fact in a COMMENT 60
    # lines below the docstring that refutes it, invisible to the check above. Any restated
    # form of "Blender can't import numpy / has none of our deps" is the drift to catch;
    # sentences that quote the claim IN ORDER TO REFUTE IT are fine, so the refuting
    # qualifier must appear nearby.
    for path in (REPO / "precompute" / "core" / "ply_header.py",
                 REPO / "precompute" / "tools" / "carpet_export_core.py",
                 REPO / "blender" / "splat_carpet_export.py",
                 REPO / "precompute" / "tests" / "test_carpet_export_core.py"):
        text = path.read_text()
        for mo in re.finditer(r"(?i)numpy-less|none of our conda deps|cannot import (our )?"
                              r"(numpy|ply_io)|can't import (our )?(numpy|ply_io)", text):
            window = " ".join(text[max(0, mo.start() - 400):mo.end() + 400].lower().split())
            assert re.search(r"not (for )?the reason|it can|bundles numpy|succeeds|false|"
                             r"refut|used to claim|previously stated|workaround|"
                             r"drift to catch", window), (
                "%s asserts the REFUTED Blender/numpy rationale as fact at offset %d: %r"
                % (path.name, mo.start(), mo.group(0)))


def test_blender_deliverable_imports_without_bpy():
    """The addon module must import in a bpy-less interpreter (that is the whole reason
    the bpy classes are built lazily inside _ui_classes)."""
    spec = importlib.util.spec_from_file_location("_splat_carpet_export", BLENDER_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.HAVE_BPY is False and mod.bpy is None
    assert mod._core() is core

    # `--region=` form: a bare `--region -1,...` would be read as an option, not a value.
    ns = mod._parse_args(["--variants", "a.vply,b.vply", "--region=-1,-1,1,1",
                          "--count", "5", "--seed", "3", "--out", "o.json"])
    assert ns.region == "-1,-1,1,1"
    assert ns.count == 5 and ns.proxy_size == 1.0 and ns.min_dist == 0.0
    assert mod._pair(ns.scale_range, "scale-range") == (1.0, 1.0)
    assert mod._argv_after_dashdash(["blender", "-b", "--", "--count", "2"]) == ["--count", "2"]
    assert mod._argv_after_dashdash(["blender", "-b"]) == []
    # No --frame option exists: pre-converting in the producer is structurally impossible.
    with pytest.raises(SystemExit):
        mod._parse_args(["--frame", "godot", "--variants", "a", "--region", "0,0,1,1",
                         "--count", "1", "--out", "o.json"])
