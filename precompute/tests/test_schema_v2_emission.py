"""Schema v2 gates — the per-Gaussian `emission` channel (2026-07-25 schema-v2).

Covers the contract for the additive emission provisioning:
  * ply_io round-trip (v2): nonzero emission survives write->read exactly.
  * v1 back-compat: a v1 file (no emission columns, header `splat_relight_schema 1`)
    loads with emission = zeros and every other field intact.
  * additive byte-compat: re-exporting a v1 asset as v2 with emission=0 keeps every
    NON-emission column byte-identical (emission is purely appended to the material block).
  * emission defaults: AssetGaussians.emission=None writes zeros.
  * FIELD_RANGES: emission lower-bounded 0, UPPER UNBOUNDED (radiance > 1 is legal),
    negatives / NaN still caught.
  * export threads emission (v2 header + zero-emission metric).
  * relight.glsl adds emission as an UNLIT ADDITIVE term after the direct+back+ambient sum.
"""
import os
import sys

import numpy as np
import pytest

from precompute.core import ply_io, schema
from precompute.stages import export as export_mod


# --- v1 fixture writer (no emission columns) ----------------------------------
# The v1 on-disk layout: geometry + albedo/normal/rough/trans + label, header comment
# `splat_relight_schema 1`. Mirrors write_asset_ply's byte format WITHOUT emission, so
# we can prove the reader stays back-compatible with pre-v2 mirrors.
_V1_FLOAT_PROPS = [
    "x", "y", "z", "scale_0", "scale_1", "scale_2",
    "rot_0", "rot_1", "rot_2", "rot_3", "opacity",
    "albedo_r", "albedo_g", "albedo_b", "nx", "ny", "nz", "rough", "trans",
]


def _write_v1_asset(path, g: ply_io.AssetGaussians) -> None:
    n = g.count
    dt = np.dtype([(p, "<f4") for p in _V1_FLOAT_PROPS] + [("label", "|u1")])
    out = np.empty(n, dt)
    out["x"], out["y"], out["z"] = g.xyz[:, 0], g.xyz[:, 1], g.xyz[:, 2]
    out["scale_0"], out["scale_1"], out["scale_2"] = g.scale[:, 0], g.scale[:, 1], g.scale[:, 2]
    for i in range(4):
        out[f"rot_{i}"] = g.rot[:, i]
    out["opacity"] = g.opacity
    out["albedo_r"], out["albedo_g"], out["albedo_b"] = g.albedo[:, 0], g.albedo[:, 1], g.albedo[:, 2]
    out["nx"], out["ny"], out["nz"] = g.normal[:, 0], g.normal[:, 1], g.normal[:, 2]
    out["rough"] = g.rough
    out["trans"] = g.trans
    out["label"] = g.label.astype(np.uint8)
    header = ["ply", "format binary_little_endian 1.0", "comment splat_relight_schema 1",
              f"element vertex {n}"]
    header += [f"property float {p}" for p in _V1_FLOAT_PROPS]
    header += ["property uchar label", "end_header\n"]
    with open(path, "wb") as f:
        f.write("\n".join(header).encode("ascii"))
        f.write(out.tobytes(order="C"))


def _synthetic(n=40, seed=0):
    rng = np.random.default_rng(seed)
    rot = rng.standard_normal((n, 4)).astype(np.float32)
    rot /= np.linalg.norm(rot, axis=1, keepdims=True)
    normal = rng.standard_normal((n, 3)).astype(np.float32)
    normal /= np.linalg.norm(normal, axis=1, keepdims=True)
    return ply_io.AssetGaussians(
        xyz=rng.standard_normal((n, 3)).astype(np.float32),
        scale=rng.standard_normal((n, 3)).astype(np.float32),
        rot=rot,
        opacity=rng.standard_normal(n).astype(np.float32),
        albedo=rng.random((n, 3), dtype=np.float32),
        normal=normal,
        rough=rng.random(n, dtype=np.float32),
        trans=rng.random(n, dtype=np.float32),
        label=rng.integers(0, 4, n, dtype=np.uint8),
        basis=None,
    )


# --- schema plumbing ----------------------------------------------------------
def test_schema_version_is_2_and_emission_in_material_fields():
    assert schema.SCHEMA_VERSION == 2
    assert schema.HEADER_COMMENT == "splat_relight_schema 2"
    names = [n for n, _ in schema.MATERIAL_FIELDS]
    assert names[-3:] == ["emission_r", "emission_g", "emission_b"]
    # appended strictly AFTER trans (purely additive to the material block)
    assert names.index("trans") < names.index("emission_r")


# --- Gate 1: ply_io round-trip (v2) -------------------------------------------
def test_v2_roundtrip_preserves_nonzero_emission(tmp_path):
    g = _synthetic()
    rng = np.random.default_rng(1)
    # emission can exceed 1 (radiance) — exercise a value > 1 explicitly.
    g.emission = (rng.random((g.count, 3), dtype=np.float32) * 5.0).astype(np.float32)
    p = tmp_path / "asset.vply"
    ply_io.write_asset_ply(str(p), g)
    r = ply_io.read_asset_ply(str(p))
    assert r.emission is not None
    np.testing.assert_array_equal(r.emission, g.emission)
    # header carries v2
    assert b"splat_relight_schema 2" in p.read_bytes()[:200]


def test_emission_none_writes_zeros(tmp_path):
    g = _synthetic()
    assert g.emission is None
    p = tmp_path / "asset.vply"
    ply_io.write_asset_ply(str(p), g)
    r = ply_io.read_asset_ply(str(p))
    assert r.emission.shape == (g.count, 3)
    np.testing.assert_array_equal(r.emission, np.zeros((g.count, 3), np.float32))


# --- Gate 1: v1 back-compat ---------------------------------------------------
def test_v1_file_loads_with_zero_emission(tmp_path):
    g = _synthetic(seed=3)
    p = tmp_path / "v1.vply"
    _write_v1_asset(str(p), g)
    r = ply_io.read_asset_ply(str(p))
    # every non-emission field survives
    for f in ("xyz", "scale", "rot", "opacity", "albedo", "normal", "rough", "trans"):
        np.testing.assert_array_equal(getattr(r, f), getattr(g, f), err_msg=f)
    np.testing.assert_array_equal(r.label, g.label)
    # emission defaults to zeros (the reader must not drop it or choke on its absence)
    assert r.emission.shape == (g.count, 3)
    np.testing.assert_array_equal(r.emission, np.zeros((g.count, 3), np.float32))


# --- Gate 2: additive byte-compat ---------------------------------------------
def test_v1_reexported_as_v2_nonemission_columns_byte_identical(tmp_path):
    """A v1 asset re-exported as v2 with emission=0 keeps every non-emission column
    byte-identical (emission is purely appended to the material block)."""
    g = _synthetic(seed=5)
    v1 = tmp_path / "v1.vply"
    _write_v1_asset(str(v1), g)

    # read v1 (emission -> zeros) and re-write via the v2 writer
    r = ply_io.read_asset_ply(str(v1))
    v2 = tmp_path / "v2.vply"
    ply_io.write_asset_ply(str(v2), r)

    arr1, names1, _ = ply_io._read_structured(str(v1))
    arr2, names2, _ = ply_io._read_structured(str(v2))
    # v2 adds exactly the three emission columns
    assert set(names2) - set(names1) == {"emission_r", "emission_g", "emission_b"}
    # every column the v1 file carried is byte-identical in the v2 file
    for nm in names1:
        assert arr1[nm].tobytes() == arr2[nm].tobytes(), f"column {nm} changed bytes"
    # and the appended emission columns are all zero
    for nm in ("emission_r", "emission_g", "emission_b"):
        np.testing.assert_array_equal(arr2[nm], np.zeros(g.count, np.float32))


# --- FIELD_RANGES: emission lower-bounded 0, upper unbounded ------------------
def test_emission_range_upper_unbounded_but_negative_and_nan_caught():
    n = 10
    hot = {"emission_r": np.full(n, 12.0, np.float32),   # radiance > 1 is legal
           "emission_g": np.full(n, 0.0, np.float32),
           "emission_b": np.full(n, 3.5, np.float32)}
    assert schema.validate_ranges(hot) == []

    neg = dict(hot)
    neg["emission_r"] = np.full(n, -0.01, np.float32)
    assert any("emission_r" in m for m in schema.validate_ranges(neg))

    nan = dict(hot)
    nan["emission_b"] = np.full(n, np.nan, np.float32)
    assert any("emission_b" in m and "NaN" in m for m in schema.validate_ranges(nan))


# --- Gate: export threads emission (v2 header + zero-emission metric) ----------
def _logit(p):
    return np.log(p / (1.0 - p))


def test_export_writes_v2_with_zero_emission_metric(tmp_path, monkeypatch):
    import json
    n = 16
    rng = np.random.default_rng(9)
    xyz = rng.normal(size=(n, 3)).astype(np.float32)
    f_dc = rng.normal(size=(n, 3)).astype(np.float32)
    shN = np.zeros((n, 0, 3), np.float32)
    opacity = _logit(np.full(n, 0.5, np.float64)).astype(np.float32)
    scales = np.log(np.full((n, 3), 0.1, np.float32))
    quats = np.tile(np.array([1.0, 0, 0, 0], np.float32), (n, 1))
    inp = tmp_path / "train_base.ply"
    ply_io.write_standard_3dgs_ply(str(inp), xyz, f_dc, shN, opacity, scales, quats)

    out = tmp_path / "asset.vply"
    monkeypatch.setattr(sys, "argv", ["export", "--in", str(inp), "--out", str(out)])
    export_mod.main()

    # asset carries the v2 header and read-back emission is all zero
    r = ply_io.read_asset_ply(str(out))
    np.testing.assert_array_equal(r.emission, np.zeros((n, 3), np.float32))
    m = json.loads((tmp_path / "metrics_export.json").read_text())
    assert m["schema_version"] == 2
    assert "emission" in m
    assert m["emission"]["min"] == 0.0 and m["emission"]["max"] == 0.0
    assert m["emission"]["nan"] == 0 and m["emission"]["inf"] == 0


# --- render: relight.glsl emission is an UNLIT ADDITIVE term -------------------
def test_relight_glsl_emission_is_additive_after_ambient_sum():
    """Source guard: emission is added AFTER the direct+back+ambient sum and NOT folded
    into the light-multiplied term — so emission=0 is a no-op and nonzero emission adds
    independent of light direction. Fails if someone multiplies emission by light/ambient
    or removes the additive line."""
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    glsl = open(os.path.join(repo, "godot", "relight", "relight.glsl"),
                encoding="utf-8").read()
    assert "color += m.emission.rgb;" in glsl
    sum_at = glsl.index("vec3 color = albedo * (direct + back) * light_color")
    add_at = glsl.index("color += m.emission.rgb;")
    assert add_at > sum_at, "emission must be added AFTER the direct+back+ambient sum"
    # the additive line must not multiply emission by light/normal/ambient
    add_line = glsl[add_at:glsl.index("\n", add_at)]
    for forbidden in ("light_color", "ambient", "direct", "back", "dot("):
        assert forbidden not in add_line
