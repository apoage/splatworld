"""Per-Gaussian asset schema — THE CONTRACT (see CLAUDE.md).

This module is the single source of truth for the extended Gaussian-splat
schema written to `assets/built/<name>/asset.ply`. It holds *only* field
names, dtypes, versions and label semantics — the actual binary read/write
lives in `ply_io.py`, which imports from here.

Rules (from CLAUDE.md, do not re-litigate):
- albedo_* is SH degree 0 ONLY (light-free base color). Never bake higher SH.
- Any schema change bumps SCHEMA_VERSION and updates BOTH the exporter and the
  Godot importer in the same commit, and gets an entry in docs/decisions.md.
- Binary little-endian PLY; header carries the comment `splat_relight_schema N`.
"""

# Version history:
#   1 — initial extended schema (albedo/normal/rough/trans/label [+optional basis]).
#   2 — add per-Gaussian emission_r/g/b (f32) after trans (PURELY ADDITIVE: v1 files
#       load with emission=0; a v1 asset re-exported as v2 with emission=0 keeps every
#       non-emission column byte-identical). Nothing populates emission yet — it is
#       format provisioning for a future authoring/labeling path (see the 2026-07-25
#       schema-v2 decision). read_asset_ply stays back-compatible with v1.
SCHEMA_VERSION = 2
HEADER_COMMENT = f"splat_relight_schema {SCHEMA_VERSION}"

# Reader back-compat: v1 files (no emission columns) still load — the reader accepts
# any version in this set and defaults emission to zeros when the columns are absent.
SUPPORTED_READ_VERSIONS = frozenset({1, SCHEMA_VERSION})

# File extension (no leading dot) for OUR non-vanilla extended splat files — the
# built `asset.vply` and the `decompose.vply` intermediate, and their Godot mirror.
# This is a FILENAME/ROUTING marker only, NOT a schema field: the bytes and the
# `splat_relight_schema N` header comment are byte-identical regardless of extension.
# It disambiguates "our extended splat, use our reader" from a genuine vanilla 3DGS
# `.ply` (e.g. train_base.ply, which stays `.ply`). Changing THIS does not bump
# SCHEMA_VERSION (no bytes change); the header comment still distinguishes the actual
# schema of the file's contents.
ASSET_EXT = "vply"

# --- Standard 3DGS geometry (kept verbatim from vanilla 3DGS) -----------------
# Conventions (enforced/documented in ply_io.py):
#   position  : world units, Godot convention in the *built* asset (Y-up, -Z fwd)
#   scale_*   : 3DGS log-scale (stored pre-exp), as gsplat emits
#   rot_*     : quaternion, order (w, x, y, z), normalized
#   opacity   : 3DGS logit (stored pre-sigmoid), as gsplat emits
GEOMETRY_FIELDS = [
    ("x", "f4"), ("y", "f4"), ("z", "f4"),
    ("scale_0", "f4"), ("scale_1", "f4"), ("scale_2", "f4"),
    ("rot_0", "f4"), ("rot_1", "f4"), ("rot_2", "f4"), ("rot_3", "f4"),
    ("opacity", "f4"),
]

# --- Extended material attributes (this project's additions) ------------------
# NOTE: color is represented by albedo_* here, NOT by 3DGS f_dc_*/f_rest_*.
# The runtime shades albedo directly; higher SH orders are forbidden in exports.
MATERIAL_FIELDS = [
    ("albedo_r", "f4"), ("albedo_g", "f4"), ("albedo_b", "f4"),  # linear, SH deg0
    ("nx", "f4"), ("ny", "f4"), ("nz", "f4"),                    # unit normal
    ("rough", "f4"),                                             # [0,1]
    ("trans", "f4"),                                             # [0,1] transmission
    # v2: additive emissive radiance (unlit). Appended AFTER trans so a v1->v2 diff is
    # purely additive. Lower-bounded at 0, NOT clamped to 1 (emissive radiance can
    # exceed 1). Zero for all current assets; a future authoring path populates it.
    ("emission_r", "f4"), ("emission_g", "f4"), ("emission_b", "f4"),
]

LABEL_FIELD = ("label", "u1")  # u8

# --- Label semantics ----------------------------------------------------------
# NOTE: adding a new label ENUM VALUE (e.g. 4=opaque) needs NO SCHEMA_VERSION bump —
# the `label` field is still a single u8 and the on-disk byte layout is unchanged. BUT
# it is NOT free on the Godot side: the label-bound gate in
# godot/relight/tools/relight_smoke.gd VALIDATES the label VALUE (it flags label_max >
# MAX and counts out-of-range labels), so that bound MUST be widened in the SAME commit
# as any new label id here (CLAUDE.md cross-language invariant #2 — GDScript cannot
# import this Python enum, so the two sides move together). `opaque` is the hard-surface
# bucket for pottery / rock / clay pot — materials with effectively no translucency, so
# transmission pins them to 0 (the pot-must-not-glow prior).
LABELS = {
    0: "ground",
    1: "grass",
    2: "leaf",
    3: "bark",
    4: "opaque",
}
LABEL_IDS = {v: k for k, v in LABELS.items()}


def basis_fields(n_basis: int):
    """Mode-B optional baked lighting-basis coefficients: b{i}_r/g/b (f32)."""
    fields = []
    for i in range(n_basis):
        fields += [(f"b{i}_r", "f4"), (f"b{i}_g", "f4"), (f"b{i}_b", "f4")]
    return fields


def field_layout(n_basis: int = 0):
    """Full ordered field list for the built asset PLY.

    n_basis > 0 only for mode-B (PRT-lite) assets; default export is mode-A.
    """
    return GEOMETRY_FIELDS + MATERIAL_FIELDS + [LABEL_FIELD] + basis_fields(n_basis)


# Attribute range / sanity expectations used by metrics.json validation.
# (min, max) inclusive; None = unbounded. NaN/Inf is always a failure.
# NOTE: the albedo upper bound is deliberately GENEROUS (4.0). Pre-decompose
# albedo is baked SH-DC appearance, NOT true reflectance, so it can legitimately
# exceed 1 (live assets peak ~1.82). Export is faithful (no clamp), so the bound
# is a garbage-catcher for NaN/negative/absurd only. M2/decompose will TIGHTEN the
# albedo bound to [0,1] once albedo becomes real reflectance.
FIELD_RANGES = {
    "albedo_r": (0.0, 4.0), "albedo_g": (0.0, 4.0), "albedo_b": (0.0, 4.0),
    "rough": (0.0, 1.0),
    "trans": (0.0, 1.0),
    # emission is unlit additive radiance: lower-bounded at 0, upper UNBOUNDED (finite/
    # NaN checked, not clamped to 1 — an emissive surface can be brighter than white).
    "emission_r": (0.0, None), "emission_g": (0.0, None), "emission_b": (0.0, None),
    "opacity": (None, None),  # logit space, unbounded
}


def validate_ranges(field_arrays: dict, albedo_max: float = 4.0) -> list[str]:
    """Check field arrays against FIELD_RANGES. Returns a list of human-readable
    violation messages (empty == all good).

    `field_arrays` maps a schema field name (e.g. "albedo_r", "rough", "trans",
    "opacity") to its numpy array. Keys NOT in FIELD_RANGES raise ValueError (a
    typo'd caller must not silently disable its own check); fields in FIELD_RANGES but absent from the mapping are skipped. NaN/Inf is
    always a violation regardless of the declared bounds.

    `albedo_max` tightens the albedo upper bound: the M1 neutral path keeps the
    generous 4.0 (baked SH-DC appearance can exceed 1), but the decompose path
    passes 1.0 because albedo there is real reflectance in [0,1].

    This is the consumer FIELD_RANGES always promised to have: export drives it and
    asserts the result, so an out-of-contract attribute fails the stage.
    """
    import numpy as np
    unknown = sorted(set(field_arrays) - set(FIELD_RANGES))
    if unknown:
        raise ValueError(f"validate_ranges: unknown field key(s) {unknown}; "
                         f"known: {sorted(FIELD_RANGES)}")
    ranges = dict(FIELD_RANGES)
    for ch in ("albedo_r", "albedo_g", "albedo_b"):
        lo, _ = ranges[ch]
        ranges[ch] = (lo, albedo_max)
    problems: list[str] = []
    for name, (lo, hi) in ranges.items():
        if name not in field_arrays:
            continue
        a = np.asarray(field_arrays[name])
        if a.size == 0:
            continue
        if bool(np.isnan(a).any()) or bool(np.isinf(a).any()):
            problems.append(f"{name}: NaN/Inf present")
            continue
        amin, amax = float(np.min(a)), float(np.max(a))
        if lo is not None and amin < lo:
            problems.append(f"{name}: min {amin:.4f} < {lo}")
        if hi is not None and amax > hi:
            problems.append(f"{name}: max {amax:.4f} > {hi}")
    return problems
