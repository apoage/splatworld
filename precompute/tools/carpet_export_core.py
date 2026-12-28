"""`splat_carpet 1` emitter CORE — the pure-python half of the Blender carpet
exporter (M4 task 6).

WHY THIS LIVES HERE (and not under `blender/`): it must be importable by our pytest suite
(`precompute/tests`), which only covers the python lane, AND by Blender's *bundled*
interpreter — so the SAME code the gate exercises is the code the addon runs, and the UI
path cannot drift from the tested one. `blender/splat_carpet_export.py` is the bpy
deliverable: an operator + a `--background --python` CLI, both thin wrappers over this file.

This module is **stdlib only** — no numpy, no bpy. That is a deliberate property, but NOT
for the reason once claimed here ("Blender's bundled interpreter has none of our conda
deps"): Blender 5.2 bundles numpy 2.3.4 and `from precompute.core import ply_io` succeeds
under Blender (resolved via SPLAT_BLENDER/PATH) — verified, not assumed. The real payoff is that the Blender-lane
import surface carries no third-party dependency and costs nothing at import time, so it
does not depend on whichever numpy the host application happens to ship. The two
`precompute.core` modules imported below (`ply_header`, `schema`) are themselves
import-free, which is what keeps that true — see `test_core_needs_no_bpy` and the numpy
assertion beside it.

WHAT IT DOES
  * builds / validates / serializes the D-INSTANCES-CONTRACT (`splat_carpet 1`,
    `tasks/2026-07-18-m4-carpet-authoring.md` §Contract) — consumer of record is
    `godot/relight/carpet_loader.gd`;
  * reads a variant `.vply` **HEADER ONLY** (never the vertex body — see the big-splats
    rule below);
  * the deterministic parametric scatter (seeded, replayable).

THE BIG-SPLATS RULE (why Blender never chokes)
Blender NEVER imports the heavy gaussian data. A variant is represented by a
lightweight PROXY EMPTY carrying the variant id + `.vply` path as custom properties;
the addon scatters proxies, reads their transforms back, and emits the contract. The
splats live only in the `.vply`, loaded by Godot's `carpet_loader` at runtime.
`read_ply_header` stops at `end_header` and NEVER seeks into the vertex body, so a
1e6-vertex variant costs a few hundred bytes of I/O here.

NO AABB IS AVAILABLE, BY DESIGN. `precompute/core/ply_io.py:write_asset_ply` writes
only `comment splat_relight_schema N` + the vertex property list — there is **no AABB
in the PLY header**, and computing one would mean reading the body (exactly what this
tool must not do). So the proxy footprint comes from the `--proxy-size` CLI /
operator parameter (unit default), NOT from the file. Do NOT "fix" this by inventing a
schema field, adding an AABB sidecar, or reading the body: that would bump the schema
(owner decision) and defeat the whole design. The header read is used for what it CAN
prove: the path resolves, the file really is one of our binary PLYs, and its declared
vertex count (for the perf-budget metric).

HEADER PARSING IS NOT DUPLICATED. CLAUDE.md/invariant #2 puts all PLY byte handling in
one place, and that holds here: the header parser is `precompute.core.ply_header`, which
`ply_io` itself also consumes as its `_parse_header` (`ply_io._parse_header is
ply_header.parse_header`). There is one full header PARSER (`_ply_header_markers` in gaussian_twinkle is a 2nd marker-only scan); this module
never touches the vertex body at all. The provenance marker likewise comes from
`precompute.core.schema`, not a local copy. Both of those modules are import-free — see
this module's opening note for why that is a cost/robustness choice and not, as previously
stated, a workaround for a Blender interpreter that cannot import numpy.

FRAME DISCIPLINE — THE ADDON NEVER CONVERTS COORDINATES. Everything this module emits
is in the frame named by `doc["frame"]`: for the Blender producer that is
`blender_zup` (Z-up, -Y forward) — raw Blender-world TRS. The single documented
Blender->Godot conversion lives on the consumer side, in
`godot/relight/carpet_loader.gd` (mirroring how `ply_io.colmap_to_godot` owns the one
COLMAP->Godot conversion applied once in `export`). There is deliberately NO
`--frame godot` option: a pre-converting producer plus a converting loader = double
conversion, the exact bug the frame gate exists to catch.
"""
from __future__ import annotations

import json
import math
import os
from typing import Any, Callable, NamedTuple, Sequence

# The ONE PLY header parser + the PLY->numpy type map, and the schema contract itself.
# BOTH are import-free/stdlib-only so the Blender lane's import surface carries no
# third-party dependency (see this module's docstring — NOT because Blender lacks numpy; it
# bundles 2.3.4 and imports ply_io fine): there is no second header parser and no
# local copy of the provenance marker / field layout anywhere in the Blender lane.
from precompute.core import ply_header as _ply_header
from precompute.core import schema as _schema

# --- the contract -------------------------------------------------------------
SCHEMA = "splat_carpet 1"
FRAME_GODOT = "godot"
FRAME_BLENDER = "blender_zup"
FRAMES = (FRAME_GODOT, FRAME_BLENDER)

# `comment <this> N` in a variant PLY header — our provenance marker, taken from the
# schema module (NOT re-spelled here) so a marker change cannot drift.
SCHEMA_COMMENT_KEY = _schema.HEADER_COMMENT.split()[0]

# Schema versions a variant may declare. The consumer of record is
# `godot/relight/relight_ply_loader.gd::SUPPORTED_VERSIONS`, which mirrors
# `schema.SUPPORTED_READ_VERSIONS`; the emitter must refuse what the loader refuses, so
# it reads the same set rather than accepting any `splat_relight_schema N`.
SUPPORTED_SCHEMA_VERSIONS = tuple(sorted(_schema.SUPPORTED_READ_VERSIONS))

# Vertex properties a variant header MUST declare, mirroring the loader's
# `relight_ply_loader.gd::REQUIRED_FLOATS`: everything in the schema field layout except
# `label` and the v2 `emission_*` columns, which the loader treats as OPTIONAL (absent in
# v1 -> defaulted). Derived from schema.field_layout(), never hand-listed.
_OPTIONAL_PROPS = ("label", "emission_r", "emission_g", "emission_b")
REQUIRED_PROPS = tuple(n for n, _t in _schema.field_layout(0) if n not in _OPTIONAL_PROPS)
# name -> numpy dtype STRING, the form `ply_header.parse_header` reports property types in.
SCHEMA_PROP_TYPES = {n: _ply_header.PLY_TO_NP[t] for n, t in _schema.field_layout(0)}

# Perf budget flag threshold (the measured budget lives in docs/2026-12-06-perf-remeasure.md;
# CLAUDE.md sets no fixed splat cap, only "as many visible splats as possible" at 60 fps).
# Mirrors ScatterCore.BUDGET_GREEN. Over-budget is FLAGGED in metrics, not an
# error — the owner may knowingly author a big scene and cull later (task 7).
BUDGET_GREEN = 1_500_000

# Read-only SOURCE roots (invariant #4). Mirrors ScatterCore.PROTECTED_WRITE_SUBSTRS:
# `write_doc` refuses to write anywhere inside these.
PROTECTED_WRITE_SUBSTRS = ("datasets", "assets/raw", "photoscan")

# Proxy transform tolerances. A proxy's scale must be UNIFORM and its rotation must be
# yaw-only: the contract carries one scalar scale + one yaw because relight.glsl
# transforms normals with a rotation-only mat3(model).
# UNIFORM_SCALE_TOL is RELATIVE (compared against the largest |component|), not absolute:
# an absolute 1e-4 would wave through scale (1e-4, 2e-4, 1e-4) — a 2:1 squash — and emit
# its mean. TILT_TOL stays absolute: it bounds an ANGLE in radians.
UNIFORM_SCALE_TOL = 1e-4
TILT_TOL = 1e-4
# Orthogonality tolerance for a proxy's world 3x3, as |cos(angle)| between two columns.
# `Matrix.decompose()` DISCARDS shear by construction (it returns loc/quat/scale), so a
# proxy sheared by a non-uniform parent scale decomposes to a plausible-looking uniform
# scale and a WRONG yaw. The only place that fact survives is the raw 3x3.
SHEAR_TOL = 1e-4

# Blender object custom-property names carrying the variant binding on a proxy empty.
PROP_VARIANT = "splat_variant"
PROP_VPLY = "splat_vply"
PROP_SEED = "splat_seed"


class ExportError(Exception):
    """Author-facing export failure (bad proxy transform, unreadable variant, ...).

    Raised instead of emitting a doc the loader would reject or — worse — silently
    accept with wrong TRS."""


# --- PLY header (HEADER ONLY — never the vertex body) -------------------------
class PlyHeader(NamedTuple):
    n_vertex: int          # DECLARED vertex count (from the header; body never read)
    props: list            # [(name, numpy_dtype_string), ...] in file order
    comments: list         # header comments, sans the leading `comment` keyword
    schema_version: int    # N from `comment splat_relight_schema N`
    data_offset: int       # byte offset of the first vertex byte (== end of header)


def read_ply_header(path: str) -> PlyHeader:
    """Parse a variant `.vply`'s PLY header and STOP. Never seeks past `end_header`.

    Delegates the actual parse to `precompute.core.ply_header.parse_header` — the ONE
    header parser in the repo, which `ply_io` also consumes — and translates its
    ValueError vocabulary into author-facing ExportError.

    Validates, on top of the parse, everything the CONSUMER
    (`godot/relight/relight_ply_loader.gd`) validates, so the emitter refuses exactly what
    the loader would refuse instead of exporting a variant that dies at load time:
      * our `comment splat_relight_schema N` provenance marker is present and well formed;
      * N is one of SUPPORTED_SCHEMA_VERSIONS (== schema.SUPPORTED_READ_VERSIONS ==
        the loader's SUPPORTED_VERSIONS) — a `schema 7` file is refused HERE;
      * every REQUIRED_PROPS vertex property is declared, with the schema's dtype (the
        loader's REQUIRED_FLOATS check). `label` / `emission_*` stay OPTIONAL, matching
        the loader. A header-only `.vply` declaring just x/y/z is refused HERE.

    Deliberately does NOT read, count or checksum a single vertex byte: the whole
    point of the Blender producer is that it never loads splats. A file whose body is
    absent or truncated parses fine here — `test_header_only_body_absent` and the
    headless e2e gate assert exactly that. All of the above is decided from the header
    ALONE (declared properties + declared version), never from vertex data.
    """
    try:
        f = open(path, "rb")
    except OSError as exc:
        raise ExportError(f"{path}: cannot open variant PLY ({exc})") from exc
    with f:
        try:
            props, n_vertex, data_offset, comments = _ply_header.parse_header(f)
        except KeyError as exc:                     # unknown PLY property type
            raise ExportError(f"{path}: unsupported PLY property type {exc}") from exc
        except (ValueError, IndexError) as exc:     # not a PLY / bad format / EOF / list prop
            raise ExportError(f"{path}: {exc}") from exc

    version = None
    for c in comments:
        bits = c.split()
        if bits and bits[0] == SCHEMA_COMMENT_KEY:
            if len(bits) != 2:
                raise ExportError(f"{path}: malformed schema header comment {c!r}")
            try:
                version = int(bits[1])
            except ValueError as exc:
                raise ExportError(f"{path}: malformed schema version in {c!r}") from exc
            break
    if version is None:
        raise ExportError(
            f"{path}: not a splat_relight asset "
            f"(missing 'comment {SCHEMA_COMMENT_KEY} N' header)")
    if version not in _schema.SUPPORTED_READ_VERSIONS:
        raise ExportError(
            f"{path}: declares {SCHEMA_COMMENT_KEY} {version}, which the Godot loader "
            f"cannot read (supported: {list(SUPPORTED_SCHEMA_VERSIONS)})")

    declared = dict(props)
    missing = [n for n in REQUIRED_PROPS if n not in declared]
    if missing:
        raise ExportError(
            f"{path}: header declares no '{missing[0]}' property "
            f"(missing {len(missing)} required schema field(s): {missing}) — the Godot "
            f"loader requires the full splat_relight vertex layout")
    wrong = [f"{n}={declared[n]} (want {SCHEMA_PROP_TYPES[n]})"
             for n in REQUIRED_PROPS if declared[n] != SCHEMA_PROP_TYPES[n]]
    if "label" in declared and declared["label"] != SCHEMA_PROP_TYPES["label"]:
        wrong.append(f"label={declared['label']} (want {SCHEMA_PROP_TYPES['label']})")
    if wrong:
        raise ExportError(f"{path}: wrong property type(s) in header: {wrong}")
    # An EMPTY asset is refused here, mirroring `relight_ply_loader.gd`'s `count <= 0`
    # rejection. `ply_io.write_asset_ply` happily writes `element vertex 0` for a
    # zero-Gaussian input (an over-aggressive prune, an aborted decompose), and without
    # this the emitter reported PASS on a carpet whose variant dies at LOAD time — exactly
    # the emitter-laxer-than-loader class every other check above exists to close.
    # The DECLARED count is a header-only fact, so reading it breaks no body-read rule.
    if n_vertex <= 0:
        raise ExportError(
            f"{path}: header declares {n_vertex} vertices — an EMPTY asset, which the "
            f"Godot loader rejects (relight_ply_loader.gd: count <= 0). Re-export the "
            f"variant (an over-aggressive prune produces this)")
    return PlyHeader(n_vertex, props, comments, version, data_offset)


# --- variant registry --------------------------------------------------------
class VariantRegistry:
    """id -> emitted path, in FIRST-SEEN order.

    Order is authoritative: `carpet_loader` binds each unique resource's material
    region in first-seen spawn order, and `variants[]` order is the contract's record
    of that. Insertion order of a dict is the order — do not sort it.
    """

    def __init__(self) -> None:
        self._paths: dict = {}       # id -> emitted path (what the doc records)
        self._disk: dict = {}        # id -> disk path (what the header read used)

    def add(self, variant_id: str, emitted_path: str, disk_path: str | None = None) -> str:
        vid = str(variant_id)
        if not vid:
            raise ExportError("variant id is empty")
        prev = self._paths.get(vid)
        if prev is not None and prev != emitted_path:
            raise ExportError(
                f"variant id '{vid}' bound to two paths ('{prev}' and '{emitted_path}')")
        if prev is None:
            self._paths[vid] = emitted_path
            self._disk[vid] = disk_path if disk_path is not None else emitted_path
        return vid

    def __contains__(self, vid: object) -> bool:
        return str(vid) in self._paths

    def __len__(self) -> int:
        return len(self._paths)

    def ids(self) -> list:
        return list(self._paths.keys())

    def disk_paths(self) -> dict:
        return dict(self._disk)

    def entries(self) -> list:
        """`variants[]` for the doc: [{"id","path"}, ...] in first-seen order."""
        return [{"id": vid, "path": p} for vid, p in self._paths.items()]


def variant_id_for(disk_path: str) -> str:
    """Default variant id = the `.vply` basename without extension (`pxl_144634.vply`
    -> `pxl_144634`). Stable, human-readable, and what the owner sees in Blender."""
    return os.path.splitext(os.path.basename(disk_path))[0]


def to_godot_path(disk_path: str, godot_project_dir: str | None) -> str:
    """Map a filesystem variant path to what the DOC should record.

    Godot resolves `res://...` against its project dir; the owner picking a `.vply` in
    Blender has an absolute filesystem path. When the file lives under
    `godot_project_dir` we emit `res://<relative>` (what the loader wants); otherwise we
    emit the absolute path verbatim (FileAccess reads absolute paths too, and a variant
    outside the project is the owner's explicit choice).
    """
    real = os.path.realpath(disk_path)
    if godot_project_dir:
        root = os.path.realpath(godot_project_dir)
        rel = os.path.relpath(real, root)
        if not rel.startswith(os.pardir + os.sep) and rel != os.pardir:
            return "res://" + rel.replace(os.sep, "/")
    return real


# --- instances ---------------------------------------------------------------
def wrap_angle(a: float) -> float:
    """Wrap a yaw into (-pi, pi]. Rotation is 2pi-periodic so this is a no-op for the
    loader (`Basis(UP, yaw)`), but it makes the emitted number CANONICAL: a proxy's
    yaw read back from Blender comes out of `Quaternion.to_euler()` already wrapped, so
    wrapping here keeps the parametric scatter and the proxy read-back byte-comparable
    (the e2e gate compares them to catch a pre-converting producer)."""
    a = math.fmod(float(a), 2.0 * math.pi)
    if a <= -math.pi:
        a += 2.0 * math.pi
    elif a > math.pi:
        a -= 2.0 * math.pi
    return a


def instance(variant: str, pos: Sequence[float], yaw: float, scale: float,
             seed: int) -> dict:
    """One contract instance row. TRS-only: pos + single yaw + SCALAR uniform scale.
    Key order matches the contract as written in the task doc."""
    x, y, z = (float(pos[0]), float(pos[1]), float(pos[2]))
    return {
        "variant": str(variant),
        "pos": [x, y, z],
        "yaw": wrap_angle(yaw),
        "scale": float(scale),
        "seed": int(seed),
    }


def instance_seed(master_seed: int, index: int) -> int:
    """Deterministic per-instance seed (contract's `seed`, reserved for M5 wind phase).
    A cheap mix of the master seed and the instance index — reproducible across runs
    and across python versions (no `hash()`, which is salted for str but not int;
    still, explicit arithmetic is the honest choice for a persisted value)."""
    return (int(master_seed) * 1_000_003 + int(index) * 97) & 0x7FFF_FFFF


def check_no_shear(basis_cols: Sequence[Sequence[float]], label: str = "proxy") -> None:
    """Reject a proxy whose world 3x3 is NOT orthogonal, i.e. carries SHEAR.

    Why this cannot be folded into the checks below: they run on
    `Matrix.decompose()` output, and decompose returns (loc, quat, scale) — a
    representation in which shear DOES NOT EXIST. A proxy yawed 45 degrees under a parent
    scaled (2, 1, sqrt(2.5)) decomposes to a perfectly UNIFORM scale (1.581, 1.581, 1.581)
    and passes every TRS check, while its real basis has column dot product -1.5 and its
    emitted yaw is 1.25 degrees off what the author sees. Shear is only visible in the raw
    3x3, so the caller passes `matrix_world.to_3x3()`'s COLUMNS here.

    `basis_cols` is the three column vectors (each 3 floats). Tolerance is relative:
    |cos(angle)| between each column pair must be <= SHEAR_TOL. A degenerate (zero-length)
    column is skipped — the non-positive-scale check below owns that case.
    """
    cols = [[float(v) for v in col] for col in basis_cols]
    if len(cols) != 3 or any(len(c) != 3 for c in cols):
        raise ExportError(f"{label}: malformed 3x3 basis {cols}")
    if not all(math.isfinite(v) for c in cols for v in c):
        raise ExportError(f"{label}: non-finite 3x3 basis {cols}")
    lens = [math.sqrt(sum(v * v for v in c)) for c in cols]
    for i, j in ((0, 1), (0, 2), (1, 2)):
        denom = lens[i] * lens[j]
        if denom <= 1e-12:
            continue
        cos = abs(sum(a * b for a, b in zip(cols[i], cols[j]))) / denom
        if cos > SHEAR_TOL:
            raise ExportError(
                f"{label}: proxy world basis is SHEARED (columns {i} and {j} are not "
                f"perpendicular, |cos|={cos:.6f}) — usually a non-uniform scale on a "
                f"PARENT of a rotated proxy. Blender's Matrix.decompose() silently DROPS "
                f"shear, so the contract's yaw/scale would not be the transform you see. "
                f"Remove the parent's non-uniform scale (or Object > Apply > Visual "
                f"Transform on the proxy) and re-export.")


def instance_from_proxy_trs(variant: str, location: Sequence[float],
                            rotation_euler: Sequence[float], scale: Sequence[float],
                            seed: int, label: str = "proxy",
                            basis_cols: Sequence[Sequence[float]] | None = None) -> dict:
    """A Blender proxy's decomposed world TRS -> one contract instance row.

    REJECTS (ExportError, never a silently-wrong TRS) anything the contract cannot
    express, per the task spec and D-SCALE-POLICY:
      * SHEAR — checked on the raw world 3x3 columns when `basis_cols` is supplied (both
        real callers supply it; see check_no_shear for why decompose() cannot see it);
      * non-uniform scale (sx/sy/sz differ RELATIVELY) — `relight.glsl:187-191` transforms
        the normal with a rotation-only `mat3(model)`, so squash/stretch would skew normals;
      * non-positive scale (a mirrored / zeroed proxy — `decompose()` reports a negative
        scale for a mirrored object, and the loader rejects scale <= 0 anyway);
      * tilt: any rotation about Blender X or Y. Only yaw (Blender Z, the up axis) has a
        contract slot; a tilted proxy would silently export upright.
      * non-finite anything.
    `rotation_euler` is XYZ-order radians in BLENDER world frame (caller passes
    `matrix_world.decompose()` -> quaternion -> `to_euler('XYZ')`).
    """
    loc = [float(v) for v in location]
    rot = [float(v) for v in rotation_euler]
    sc = [float(v) for v in scale]
    for name, vals in (("location", loc), ("rotation", rot), ("scale", sc)):
        if len(vals) != 3 or not all(math.isfinite(v) for v in vals):
            raise ExportError(f"{label}: non-finite / malformed {name} {vals}")
    if basis_cols is not None:
        check_no_shear(basis_cols, label)
    # RELATIVE uniformity: an absolute span tolerance passes (1e-4, 2e-4, 1e-4) — a 2:1
    # squash — and emits its mean. The near-zero denominator is guarded; an all-zero scale
    # falls through to the non-positive check right below.
    ref = max(abs(v) for v in sc)
    if ref > 1e-12 and (max(sc) - min(sc)) / ref > UNIFORM_SCALE_TOL:
        raise ExportError(
            f"{label}: NON-UNIFORM scale {sc} — the splat_carpet contract carries one "
            f"SCALAR scale (relight.glsl transforms normals rotation-only). Apply a "
            f"uniform scale to the proxy (or Object > Apply > Scale) and re-export.")
    if min(sc) <= 0.0:
        raise ExportError(f"{label}: non-positive scale {sc} (mirrored or zeroed proxy)")
    if abs(rot[0]) > TILT_TOL or abs(rot[1]) > TILT_TOL:
        raise ExportError(
            f"{label}: proxy is TILTED (rotation X={rot[0]:.4f} Y={rot[1]:.4f} rad) — "
            f"the contract carries yaw only (rotation about Blender +Z). Zero the X/Y "
            f"rotation and re-export.")
    s = (sc[0] + sc[1] + sc[2]) / 3.0
    return instance(variant, loc, rot[2], s, seed)


# --- parametric scatter (deterministic) --------------------------------------
class _CellGrid:
    """Min-distance neighbour grid — the same relaxed-Poisson trick as
    `ScatterCore.SpatialHash` (cell == min_dist, so any too-close neighbour is in the
    3x3 around a point's cell). Keeps the scatter O(n) instead of O(n^2)."""

    def __init__(self, cell: float) -> None:
        self._cell = max(float(cell), 1e-6)
        self._cells: dict = {}

    def _key(self, x: float, y: float):
        return (int(math.floor(x / self._cell)), int(math.floor(y / self._cell)))

    def too_close(self, x: float, y: float, min_dist: float) -> bool:
        kx, ky = self._key(x, y)
        md2 = min_dist * min_dist
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for (px, py) in self._cells.get((kx + dx, ky + dy), ()):
                    if (px - x) ** 2 + (py - y) ** 2 <= md2:
                        return True
        return False

    def add(self, x: float, y: float) -> None:
        self._cells.setdefault(self._key(x, y), []).append((x, y))


# ~30x the requested count is the standard relaxed-Poisson attempt ceiling (mirrors
# ScatterCore.POISSON_ATTEMPTS_MULT); on exhaustion we return what we have, never loop.
POISSON_ATTEMPTS_MULT = 30


def make_region(min_xy: Sequence[float], max_xy: Sequence[float],
                ground: float = 0.0) -> dict:
    """The contract's `region` block.

    FRAME NOTE: `region` is expressed in the frame named by `doc["frame"]`, like
    everything else in the doc. `min`/`max` are the two GROUND-PLANE axes of that frame
    (godot -> [x, z]; blender_zup -> [x, y]) and `ground_y` is the UP-axis coordinate
    (godot -> world Y; blender_zup -> world Z). The key stays `ground_y` VERBATIM — it
    is the contract's name and this task invents no schema. `carpet_loader` does not
    consume `region` at all (it is authoring metadata), which is why the loader's
    blender_zup conversion touches instance TRS only.
    """
    mn = [float(min_xy[0]), float(min_xy[1])]
    mx = [float(max_xy[0]), float(max_xy[1])]
    return {"min": mn, "max": mx, "ground_y": float(ground)}


def scatter_region(region: dict, variant_ids: Sequence[str], count: int, seed: int,
                   yaw_range: Sequence[float] = (0.0, 2.0 * math.pi),
                   scale_range: Sequence[float] = (1.0, 1.0),
                   min_dist: float = 0.0) -> list:
    """Deterministic parametric scatter over `region`, in the DECLARED frame.

    Draw order per accepted candidate is fixed (u -> v -> variant -> yaw -> scale) and
    all randomness comes from one `random.Random(seed)`, so the same arguments always
    produce byte-identical instances (the determinism gate). Returns fewer than `count`
    only if the min_dist rejection saturates.

    Positions are `[ground_axis_a, ground_axis_b, up]` ORDERED FOR THE DECLARED FRAME:
    for `blender_zup` that is [x, y, z] with z = region ground (Blender is Z-up), which
    is exactly `pos` in the contract. No conversion happens here — see the module
    docstring.
    """
    import random  # stdlib; imported here to keep the module's import surface obvious

    vids = [str(v) for v in variant_ids]
    if not vids:
        raise ExportError("scatter needs at least one variant")
    mn, mx = region["min"], region["max"]
    ground = float(region["ground_y"])
    lo_a, hi_a = float(mn[0]), float(mx[0])
    lo_b, hi_b = float(mn[1]), float(mx[1])
    if hi_a < lo_a or hi_b < lo_b:
        raise ExportError(f"region max {mx} is below min {mn}")
    n = max(int(count), 0)
    yaw_lo, yaw_hi = float(yaw_range[0]), float(yaw_range[1])
    sc_lo, sc_hi = float(scale_range[0]), float(scale_range[1])
    if sc_lo <= 0.0 or sc_hi <= 0.0:
        raise ExportError(f"scale range {scale_range} must be strictly positive")

    rng = random.Random(int(seed))
    grid = _CellGrid(min_dist) if min_dist > 0.0 else None
    out: list = []
    attempts = 0
    cap = max(POISSON_ATTEMPTS_MULT * n, 1)
    while len(out) < n and attempts < cap:
        attempts += 1
        a = lo_a + rng.random() * (hi_a - lo_a)
        b = lo_b + rng.random() * (hi_b - lo_b)
        if grid is not None:
            if grid.too_close(a, b, min_dist):
                continue
            grid.add(a, b)
        vid = vids[rng.randrange(len(vids))]
        yaw = yaw_lo + rng.random() * (yaw_hi - yaw_lo)
        sc = sc_lo + rng.random() * (sc_hi - sc_lo)
        out.append(instance(vid, (a, b, ground), yaw, sc,
                            instance_seed(seed, len(out))))
    return out


# --- doc build / validate / write --------------------------------------------
def build_doc(frame: str, variants: VariantRegistry, instances: Sequence[dict],
              region: dict | None = None) -> dict:
    """Assemble the contract doc. Key order mirrors the contract as documented."""
    if frame not in FRAMES:
        raise ExportError(f"frame '{frame}' is not one of {FRAMES}")
    doc: dict = {"schema": SCHEMA, "frame": frame}
    if region:
        doc["region"] = region
    doc["variants"] = variants.entries()
    doc["instances"] = [dict(i) for i in instances]
    return doc


def _num(v: Any) -> float | None:
    """Finite JSON number or None. `bool` is REJECTED even though it is an int in
    python — `carpet_loader._as_number` deliberately excludes TYPE_BOOL, and the
    emitter's self-check must not accept what the loader rejects."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def validate_doc(doc: Any, variant_disk_paths: dict | None = None) -> list:
    """Emitter self-check: returns a list of human-readable problems ([] == valid).

    Mirrors `carpet_loader.gd::load_carpet`'s VALIDATION PASS field for field (schema
    tag, known frame, non-empty variants each with a UNIQUE id + a path, every instance an
    object referencing a known variant with 3 finite numeric pos components, and `yaw` /
    `scale` PRESENT — the loader requires them explicitly rather than defaulting — each a
    finite number, scale > 0), so anything this accepts the loader accepts.

    The doc-controlled identity fields (schema/frame/variant id/variant path/instance variant)
    are additionally TYPE-GUARDED on both sides: a present-but-non-string value is refused by
    TYPE (isinstance str here, `is String` in the loader) before str()-coercion. This closes the
    Python-vs-Godot str() divergence (str(True)="True" vs str(true)="true", str({})="{}" vs
    "{  }") that previously let this validator accept a doc the loader refused — keeping the
    "anything this accepts the loader accepts" claim true for non-string-typed identities.

    The presence rows are not decoration: while they were missing, this validator returned
    [] for an instance carrying neither `yaw` nor `scale`, so the export wrote the carpet,
    flipped its sidecar GREEN and printed PASS for a doc the loader then REFUSED. Every row
    of the mirror is pinned by `test_validate_doc_catches_every_broken_field`.

    It is STRICTER in two emitter-only ways: duplicate variant ids are a problem (the
    loader resolves them last-write-wins, which would silently mis-bind materials), and
    when `variant_disk_paths` is supplied each variant's file must exist and parse as
    one of our PLYs (HEADER ONLY — see read_ply_header).
    """
    problems: list = []
    if not isinstance(doc, dict):
        problems.append("doc is not an object")
        return problems
    # TYPE GUARD on the doc-controlled identity fields (schema/frame/id/path/variant): refuse a
    # present-but-non-STRING value by TYPE, naming the field, BEFORE str()-coercing — mirroring
    # carpet_loader.gd's type guard field-for-field. This closes the Python-vs-Godot str()
    # divergence (Python str(True)="True" / str({})="{}" / str(None)="None" vs Godot
    # str(true)="true" / str({})="{  }" / str(null)="<null>"): neither validator ever calls str()
    # on a non-string, so the two languages cannot disagree on what a malformed id coerces to.
    # The elif (not the bare old `!= SCHEMA`) catches absent schema (None) and wrong-string
    # schema; the if catches present-but-non-string without the str()-divergence path firing.
    _schema_val = doc.get("schema")
    if _schema_val is not None and not isinstance(_schema_val, str):
        problems.append(f"'schema' must be a string, got {type(_schema_val).__name__}")
    elif _schema_val != SCHEMA:
        problems.append(f"schema {_schema_val!r} != {SCHEMA!r}")
    frame = doc.get("frame")
    if frame is not None and not isinstance(frame, str):
        problems.append(f"'frame' must be a string, got {type(frame).__name__}")
    elif frame not in FRAMES:
        problems.append(f"frame {frame!r} not one of {FRAMES}")

    variants = doc.get("variants")
    known: dict = {}
    if not isinstance(variants, list) or not variants:
        problems.append("'variants' missing or empty")
    else:
        for i, v in enumerate(variants):
            if not isinstance(v, dict) or "id" not in v or "path" not in v:
                problems.append(f"variants[{i}] missing 'id'/'path'")
                continue
            if not isinstance(v["id"], str):
                problems.append(f"variants[{i}] 'id' must be a string, got {type(v['id']).__name__}")
                continue
            if not isinstance(v["path"], str):
                problems.append(f"variants[{i}] 'path' must be a string, got {type(v['path']).__name__}")
                continue
            vid = str(v["id"])
            if vid in known:
                problems.append(f"variants[{i}] duplicate id '{vid}'")
            known[vid] = str(v["path"])

    if variant_disk_paths is not None:
        for vid, path in known.items():
            disk = variant_disk_paths.get(vid)
            if disk is None:
                problems.append(f"variant '{vid}' has no disk path to verify")
                continue
            try:
                read_ply_header(disk)
            except ExportError as exc:
                problems.append(f"variant '{vid}' ({path}): {exc}")

    region = doc.get("region")
    if region is not None:
        if not isinstance(region, dict):
            problems.append("'region' is not an object")
        else:
            for key in ("min", "max"):
                rv = region.get(key)
                if (not isinstance(rv, list) or len(rv) != 2
                        or any(_num(c) is None for c in rv)):
                    problems.append(f"region.{key} must be 2 finite numbers")
            if _num(region.get("ground_y", 0.0)) is None:
                problems.append("region.ground_y is not a finite number")

    instances = doc.get("instances")
    if not isinstance(instances, list):
        problems.append("'instances' missing or not an array")
        return problems
    for i, inst in enumerate(instances):
        tag = f"instances[{i}]"
        if not isinstance(inst, dict):
            problems.append(f"{tag} is not an object")
            continue
        _vid = inst.get("variant", "")
        if not isinstance(_vid, str):
            problems.append(f"{tag} 'variant' must be a string, got {type(_vid).__name__}")
        else:
            vid = str(_vid)
            if vid not in known:
                problems.append(f"{tag} references unknown variant '{vid}'")
        pos = inst.get("pos")
        if (not isinstance(pos, list) or len(pos) != 3
                or any(_num(c) is None for c in pos)):
            problems.append(f"{tag} 'pos' must be 3 finite numbers, got {pos!r}")
        # PRESENCE first, mirroring the loader: an absent `yaw`/`scale` is a problem, NOT a
        # defaulted 0 / 1.0. Reading them with a default here made this validator strictly
        # more permissive than the loader it claims to mirror.
        if "yaw" not in inst:
            problems.append(f"{tag} has no 'yaw' (the contract requires it explicitly)")
        elif _num(inst["yaw"]) is None:
            problems.append(f"{tag} 'yaw' is not a finite number")
        if "scale" not in inst:
            problems.append(f"{tag} has no 'scale' (the contract requires it explicitly)")
        else:
            sc = _num(inst["scale"])
            if sc is None:
                problems.append(f"{tag} 'scale' is not a finite number")
            elif sc <= 0.0:
                problems.append(f"{tag} 'scale' {sc} must be > 0")
    return problems


def is_protected_write(path: str) -> bool:
    """True iff `path` is inside a read-only SOURCE root (invariant #4). Segment match
    (mirrors `ScatterCore._is_protected_write`) so `my_datasets/` is not a false hit."""
    p = str(path).replace("\\", "/").lower()
    for sub in PROTECTED_WRITE_SUBSTRS:
        if (("/" + sub + "/") in p or p.endswith("/" + sub)
                or p.startswith(sub + "/") or p == sub):
            return True
    return False


# The only extension a carpet doc may be written to. `write_doc` opens its target with
# mode "w", which TRUNCATES whatever is already there — and the natural typo is a variant
# path (`--out godot/gs_assets/pxl_144634.vply`), which would replace a ~108 MB derived
# asset with a few KB of JSON and still report PASS. `gs_assets/` and `assets/built/` are
# deliberately NOT protected roots (we write carpets there), so the cheap structural rule
# is the one the contract already implies: the doc is named `<name>.instances.json`, so the
# target must at least end in `.json`. A `.json` file in an output dir is ours to replace;
# anything else is somebody's asset. Simpler and more predictable than sniffing the
# existing file's content (which cannot protect a NEW path at all).
DOC_SUFFIX = ".json"

# The full tail the contract names a carpet doc with. NOT enforced (DOC_SUFFIX is what
# `doc_target` requires) — it is the ONE spelling `metrics_path_for` gives the pretty
# pairing to, so `meadow.instances.json` pairs with `meadow.metrics.json` rather than
# `meadow.instances.json.metrics.json`. Matched CASE-SENSITIVELY, and only when the
# remaining stem is not itself `.json`-tailed: both conditions are load-bearing for
# injectivity — see `metrics_path_for`.
DOC_CONTRACT_SUFFIX = ".instances.json"


def _resolve_write_target(path: str) -> str:
    """Resolve `path` and refuse read-only SOURCE roots. Returns the REAL absolute path.

    The segment match runs against BOTH resolutions, and refuses if EITHER hits, because
    each one alone leaves a hole:
      * `abspath` (lexical only) is needed because RELATIVE paths carry no segment at all
        (`--out probe.instances.json` from a cwd inside `datasets/` used to fail OPEN), and
        because a symlink anywhere in the path defeats it entirely: with
        `ln -s LAB/datasets LAB/sneaky_dir`, `LAB/sneaky_dir/x.json` has no `datasets`
        segment to see and the write landed in the read-only SOURCE root (invariant #4).
      * `realpath` closes that — it resolves EVERY component including the last, so a
        symlinked directory AND a symlinked file (`sneaky.json -> datasets/target.json`)
        both land on their real location before the match runs. But resolving can also
        REMOVE a protected segment: the day `datasets` is itself a symlink OUT of the tree
        (`datasets -> /media/lukas/gg/clips`, plausible — that drive already holds data),
        `--out datasets/x.json` realpaths to a path with no protected segment and the write
        goes through. The author NAMED a protected root; that must be refused whatever it
        points at.
    Matching both keeps the guard fail-closed in both directions. It does not over-refuse:
    a lookalike (`my_datasets/`, `datasetsX/`, `a.datasets.b`, a file NAMED `datasets.json`)
    has no protected SEGMENT under either resolution, and a symlink resolving OUTSIDE any
    protected root is clean under both.

    The REAL path is what gets returned, because that is what makes the atomic replace below
    correct: the temp file must land in the target's REAL directory (same filesystem), which
    a symlinked parent would not be.
    """
    lexical = os.path.abspath(path)
    real = os.path.realpath(path)
    for candidate in (lexical, real):
        if is_protected_write(candidate):
            raise ExportError(f"refusing to write read-only SOURCE path: {candidate}")
    return real


def _atomic_write_json(obj: Any, path: str) -> None:
    """Serialize `obj` to `path` via a same-directory temp file + `os.replace`.

    `os.replace` is atomic, so a reader never sees a half-written file and a FAILED
    serialization (see `allow_nan` below) cannot leave the previous file truncated — the
    partial bytes land in the temp file, which is then removed.

    `allow_nan=False` is the STRUCTURAL backstop against invalid JSON: python's default
    emits the literals `NaN` / `Infinity`, which are NOT JSON and which Godot's
    `JSON.parse_string`, `jq` and strict JS all REJECT. Without it a single non-finite
    float anywhere in a doc or a metrics dict produced an UNREADABLE artifact while the
    export reported success (invariant #7's artifact must be machine-checkable). Raising
    here is the honest outcome: no future field can smuggle a NaN onto disk.

    EVERY serialization failure is caught, not just (OSError, ValueError). A
    non-JSON-serializable VALUE raises `TypeError`, which is reachable from caller data —
    `validate_doc` ignores extra keys on `region` and `build_doc` copies `region` verbatim,
    so one stray object in it used to escape as a raw TypeError, leak this temp file, AND
    break `_try_write_metrics`'s documented "never raises" (its secondary write then
    replaced the real diagnosis). `Exception`, deliberately not `BaseException`: a
    KeyboardInterrupt must still propagate.
    """
    parent = os.path.dirname(path) or "."
    tmp = os.path.join(parent, f".{os.path.basename(path)}.tmp-{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, allow_nan=False)
            f.write("\n")
        os.replace(tmp, path)
    except Exception as exc:                # noqa: BLE001 - see the TypeError note above
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise ExportError(f"{path}: write failed ({exc!r})") from exc


def doc_target(path: str) -> str:
    """Resolve + fully VET a carpet-doc destination, writing nothing. Returns the real
    absolute path. Split out from `write_doc` so `export_instances` can vet the target
    BEFORE it writes the metrics sidecar — otherwise a refused `--out` (protected root,
    non-`.json`, missing dir) would still drop a sidecar next to a carpet it never wrote."""
    given = path
    path = _resolve_write_target(path)
    if not path.lower().endswith(DOC_SUFFIX):
        raise ExportError(
            f"refusing to write a carpet doc to {path}: the splat_carpet contract is "
            f"'<name>.instances.json', so --out must end in '{DOC_SUFFIX}'. Writing "
            f"truncates the target, and a mistyped variant path would destroy the asset")
    # METRICS_SUFFIX is RESERVED for derived output. A carpet may not be named like a
    # sidecar, because the sidecar name is DERIVED from some other carpet's name and would
    # then be written straight over this one: with a real carpet at `meadow.metrics.json`,
    # exporting `meadow.instances.json` resolves its sidecar onto that carpet and destroys
    # it at exit 0 / PASS. Refusing the whole suffix makes the two namespaces DISJOINT, which
    # is stronger than chasing individual collisions (`metrics_path_for` is injective, but
    # injectivity says nothing about a file somebody else put at a sidecar name).
    # Both spellings are checked — the name the author WROTE and the name it RESOLVES to —
    # for the same reason `_resolve_write_target` matches both: a symlink can add or remove
    # the tail, and either direction is a carpet in the sidecar namespace.
    for candidate in (os.path.abspath(given), path):
        if candidate.lower().endswith(METRICS_SUFFIX):
            raise ExportError(
                f"refusing to write a carpet doc to {candidate}: '{METRICS_SUFFIX}' is "
                f"RESERVED for the derived metrics sidecar, so a carpet may not be named "
                f"like one — another carpet's sidecar write would land on it and destroy "
                f"it while the export reported success. Name the carpet "
                f"'<name>.instances.json'")
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        raise ExportError(f"output directory does not exist: {parent}")
    # The carpet and its sidecar MUST be different files. If they alias, phase 3 (the
    # green flip) writes the sidecar OVER the carpet it is supposed to certify, and the
    # export exits 0 / PASS having shipped an `ok:true` sidecar and NO carpet — destroying
    # a pre-existing carpet at that path on the way. That falsifies the whole two-phase
    # guarantee ("an ok:true sidecar implies the carpet beside it landed").
    #
    # The NAME collision is handled ABOVE, by reserving METRICS_SUFFIX: a legal `--out` never
    # ends in it, and the derived sidecar always does, so the two names cannot be equal.
    # (Naming the sidecar after the carpet alone was NOT enough — the derivation is injective
    # but its output is still a real filename, which is what the reservation covers.)
    # What survives is the SYMLINK spelling — `<stem>.metrics.json` being a symlink to the
    # carpet, so the SIDECAR write is the aliasing one while `--out` looks perfectly normal —
    # which a basename test would miss entirely. That one is refused here, on the RESOLVED
    # paths. UI reachability is not theoretical: the operator's filter_glob is "*.json", so
    # sidecars are listed next to the carpets.
    sidecar = _resolve_write_target(metrics_path_for(path))
    if path == sidecar:
        raise ExportError(
            f"refusing to write a carpet doc to {path}: it resolves to the same file as its "
            f"metrics sidecar ({os.path.basename(metrics_path_for(path))} — resolve the "
            f"symlink). The carpet and its sidecar must be separate files, otherwise the "
            f"sidecar overwrites the carpet and the export reports success with no carpet "
            f"on disk")
    return path


def write_doc(doc: dict, path: str) -> None:
    """Serialize the doc as JSON, atomically. Refuses read-only SOURCE roots (symlinks
    resolved) and any target that is not `.json` — see `doc_target` / DOC_SUFFIX."""
    _atomic_write_json(doc, doc_target(path))


# --- metrics (invariant #7: a check that FAILS if the export broke) ----------
# The sidecar is named AFTER THE CARPET: `meadow.instances.json` -> `meadow.metrics.json`.
#
# It used to be one fixed name per DIRECTORY (`metrics_carpet_export.json`), which made
# "the sidecar beside the carpet describes that carpet" a claim a consumer had to VERIFY
# (by reading the `out` field) rather than a property of the layout. Two reachable failures:
#   * two carpets exported into one directory shared one sidecar, so it described only the
#     newest — silently, both exports exiting 0;
#   * CONCURRENTLY (process A stalled inside its two-phase window, B completing inside the
#     stall) the directory ended up holding `ok:true instance_count=400` beside a carpet
#     with 7 instances, both processes exiting 0. That is verbatim the state
#     `test_a_FILE_SIZE_LIMIT_cannot_produce_a_GREEN_sidecar_for_an_unwritten_carpet`
#     asserts is a violation: the two-phase guarantee held per-process but NOT across two
#     processes writing the same directory.
# Naming the sidecar after the carpet makes both STRUCTURALLY impossible rather than
# guarded: `metrics_path_for` is INJECTIVE over every legal `--out` (proof in its docstring),
# so two exports to DIFFERENT `--out` names can never share a sidecar, and the pairing is
# readable off the filenames. Two exports to the SAME `--out` still race, by definition.
#
# The suffix is also RESERVED: `doc_target` refuses an `--out` ending in it. Injectivity
# alone would not have been enough — the derived sidecar is a real filename, so without the
# reservation an unrelated export's sidecar write could land on a carpet somebody named
# `meadow.metrics.json` (reproduced: exit 0 / PASS, carpet gone). Reserving it keeps the
# derived-output namespace disjoint from the carpet namespace instead.
METRICS_SUFFIX = ".metrics.json"


def metrics_path_for(out_path: str) -> str:
    """The sidecar path for the carpet doc `out_path` — `<carpet-stem>.metrics.json` in the
    carpet's own directory. Resolves nothing and writes nothing (see `write_metrics` for the
    guarded write); pass the same `out_path` the carpet was written to.

    INJECTIVE over every legal `--out` (`doc_target` requires a `.json` tail, case-insensitive,
    and REFUSES a `METRICS_SUFFIX` tail). Injectivity is the whole point: it is what makes
    "the sidecar beside the carpet describes THAT carpet" a property of the layout instead of
    a claim a consumer has to verify. Two branches:

      * PRETTY — `X` + `.instances.json` (that exact spelling, and only when `X` is non-empty
        and does not itself end in `.json`) -> `X` + `.metrics.json`. The canonical contract
        tail, so the common case reads as the obvious pair.
      * APPEND — every other legal name `N` -> `N` + `.metrics.json`, the FULL name kept:
        `meadow.json` -> `meadow.json.metrics.json`, `SHOUTY.JSON` ->
        `SHOUTY.JSON.metrics.json`, `meadow.instances.JSON` ->
        `meadow.instances.JSON.metrics.json`.

    Why that is injective. Within APPEND, the only name mapping to `N.metrics.json` is `N`.
    Within PRETTY, `X` is recovered from `X.metrics.json` and the input is `X.instances.json`.
    Across the two, a collision needs a legal APPEND input equal to some PRETTY branch's `X` —
    but `X` never ends in `.json` (excluded above) while every legal `--out` must, so no such
    input exists. Both exclusions pay off a REAL collision, not paranoia:
      * case-insensitive matching aliased `meadow.instances.JSON` onto
        `meadow.instances.json`'s sidecar;
      * allowing a `.json`-tailed `X` aliased `foo.json.instances.json` onto `foo.json`'s.
    And an earlier `os.path.splitext` version aliased `meadow.json` straight onto
    `meadow.instances.json`'s sidecar — the destructive one, since that sidecar is a real
    carpet's name.

    Note the output ALWAYS ends in `METRICS_SUFFIX`, which `doc_target` refuses as an `--out`.
    So the sidecar namespace and the exportable-carpet namespace are disjoint: no sidecar
    write can land on a carpet this tool was ever allowed to write.
    """
    parent, name = os.path.split(out_path)
    if name.endswith(DOC_CONTRACT_SUFFIX):
        stem = name[: -len(DOC_CONTRACT_SUFFIX)]
        if stem and not stem.lower().endswith(DOC_SUFFIX):
            return os.path.join(parent, stem + METRICS_SUFFIX)
    return os.path.join(parent, name + METRICS_SUFFIX)

# Largest instance-count shortfall a scatter may under-deliver before it counts as BROKEN
# rather than jitter. `scatter_region` gives up after POISSON_ATTEMPTS_MULT (30x) rejected
# candidates, so a min_dist that merely crowds the region costs a few percent at most; the
# real failure mode is a region/min_dist combination that CANNOT hold the requested count
# (--count 50 --min-dist 3 over an 8x8 rect places 7 — an 86% shortfall that used to report
# ok:true, problems:[]). 10% is comfortably above jitter and far below that.
MAX_SHORTFALL_FRAC = 0.10


def scatter_params(seed: int, min_dist: float, yaw_range: Sequence[float],
                   scale_range: Sequence[float]) -> dict:
    """The scatter's inputs, in the shape `build_metrics` records them under `scatter`.

    Why the sidecar carries these at all: the artifact recorded `region`, `proxy_size` and
    the requested/placed counts but NOT the parameters that SHAPE the scatter, so a
    parameter that silently degraded left no evidence on disk. `--min-dist nan` was exactly
    that — `scatter_region` builds its spacing grid only `if min_dist > 0.0`, and `nan > 0.0`
    is False, so the spacing request was dropped and the sidecar looked identical to a run
    that never asked for spacing. (The CLI now rejects that value outright; this makes the
    class of bug visible rather than relying on having anticipated each member of it.)
    Together with `seed` these are also what makes a carpet REPRODUCIBLE from its artifact.

    Non-finite values are normalized to None here rather than passed through: the sidecar
    must stay strictly parseable JSON (`_atomic_write_json(allow_nan=False)` would RAISE on
    a float NaN, and the sidecar is the one artifact we must still be able to write while
    reporting a failure CAUSED by a non-finite value).
    """
    def _f(v: Any) -> float | None:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return f if math.isfinite(f) else None

    return {
        "seed": int(seed),
        "min_dist": _f(min_dist),
        "yaw_range": [_f(yaw_range[0]), _f(yaw_range[1])],
        "scale_range": [_f(scale_range[0]), _f(scale_range[1])],
    }


def build_metrics(doc: dict, variant_disk_paths: dict, problems: Sequence[str],
                  proxy_size: float, out_path: str,
                  requested_count: int | None = None,
                  scatter: dict | None = None,
                  allow_shortfall: bool = False) -> dict:
    """Export metrics: counts, per-variant DECLARED point counts (from the header, the
    only splat fact we are allowed to know), the rendered-splat budget, and the
    validation problems. `ok` is false whenever `problems` is non-empty — the caller
    exits nonzero on that, so a broken export cannot pass quietly.

    `requested_count` (the scatter's target, None for the proxy/UI path where the scene IS
    the request) is recorded next to the placed count, and a shortfall beyond
    MAX_SHORTFALL_FRAC becomes a PROBLEM: a saturated min-dist scatter that silently
    returns a fraction of what was asked for is exactly the "no metric would fail" hole
    invariant #7 forbids.

    `allow_shortfall` (default False, opt-in via the CLI `--allow-shortfall` flag; the UI
    operator is deliberately NOT given a field — keep the operator strict, the escape hatch is
    a power-user CLI control) keeps the shortfall RECORDED in the `shortfall` field but does
    NOT append a failing problem, so a deliberate high-density author can write the carpet
    without re-running by hand. Default behaviour is UNCHANGED: shortfall > MAX_SHORTFALL_FRAC
    still hard-fails.

    `scatter` (from `scatter_params`, None for the proxy/UI path — there are no scatter
    parameters when the author placed the proxies by hand) records seed / min_dist /
    yaw_range / scale_range, so the carpet is reproducible from its artifact and a
    parameter that degrades silently leaves evidence. See `scatter_params`."""
    problems = list(problems)
    per_variant: dict = {}
    for v in doc.get("variants", []):
        vid = str(v["id"])
        disk = variant_disk_paths.get(vid)
        try:
            per_variant[vid] = read_ply_header(disk).n_vertex if disk else None
        except ExportError:
            per_variant[vid] = None
    total = 0
    for inst in doc.get("instances", []):
        n = per_variant.get(str(inst.get("variant", "")))
        if isinstance(n, int):
            total += n
    placed = len(doc.get("instances", []))
    requested = None if requested_count is None else int(requested_count)
    # The shortfall fraction (None when there is no request to under-deliver against).
    # ALWAYS recorded in the metrics `shortfall` field so it is visible whether or not it
    # fails the export — `allow_shortfall` only gates whether it becomes a FAILING problem.
    shortfall_frac = None
    if requested is not None and requested > 0 and placed < requested:
        shortfall_frac = (requested - placed) / float(requested)
        if shortfall_frac > MAX_SHORTFALL_FRAC and not allow_shortfall:
            problems.append(
                f"scatter placed {placed} of {requested} requested instances "
                f"({shortfall_frac * 100:.0f}% shortfall, tolerance "
                f"{MAX_SHORTFALL_FRAC * 100:.0f}%) — the min-dist scatter saturated: "
                f"widen --region, lower --min-dist, lower --count, or pass "
                f"--allow-shortfall to record-and-continue")
        # When allow_shortfall=True the shortfall is RECORDED in the `shortfall` field (below)
        # but NOT appended to `problems`, so `ok` stays True and the carpet writes. The sidecar
        # carries the evidence: shortfall + requested_count + placed_count + max_shortfall_frac.
    # `proxy_size` reaches here straight off `--proxy-size` / the operator field. A
    # non-finite or non-positive value is a PROBLEM (it is a footprint in metres), and it is
    # recorded as None rather than NaN so the sidecar stays valid JSON — `--proxy-size nan`
    # used to exit 0 with a literal `NaN` in the artifact, unreadable to Godot's
    # JSON.parse_string / jq while the export claimed PASS.
    size = float(proxy_size)
    if not math.isfinite(size) or size <= 0.0:
        problems.append(
            f"proxy_size {proxy_size!r} is not a finite positive number (it is a footprint "
            f"in metres)")
        size = None
    return {
        "tool": "blender/splat_carpet_export.py",
        "schema": doc.get("schema"),
        "frame": doc.get("frame"),
        # RESOLVED (item 6): the write target is `_resolve_write_target`'d, so reporting a
        # merely-lexical path made the sidecar's own provenance claim disagree with where the
        # carpet actually went whenever `--out` reached us through a symlink.
        "out": os.path.realpath(out_path),
        "region": doc.get("region"),
        "proxy_size": size,
        "variant_count": len(doc.get("variants", [])),
        "instance_count": placed,
        "requested_count": requested,
        "placed_count": placed,
        "max_shortfall_frac": MAX_SHORTFALL_FRAC,
        "shortfall": shortfall_frac,
        "scatter": dict(scatter) if scatter is not None else None,
        "variant_point_counts": per_variant,
        "rendered_points": total,
        "budget_green": BUDGET_GREEN,
        "over_budget": total > BUDGET_GREEN,
        "problems": list(problems),
        "ok": not problems,
    }


def _json_safe(obj: Any) -> Any:
    """Recursively replace non-finite floats with None so a metrics dict is always valid
    JSON. `_atomic_write_json`'s `allow_nan=False` would RAISE on a NaN, and the metrics
    sidecar is the one artifact we must be able to write even when the export is failing
    BECAUSE of a non-finite value (`--ground nan` puts a NaN in `region`, and that failure
    still has to be reported on disk). The doc is deliberately NOT sanitized: `validate_doc`
    already refuses every non-finite number in it, so a NaN there is a bug worth raising on.
    """
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


def write_metrics(metrics: dict, out_path: str) -> str:
    """Write `<carpet-stem>.metrics.json` beside the carpet `out_path`, atomically. Returns
    the sidecar path. Takes the CARPET path (not its directory) because the sidecar's name is
    derived from it — see `metrics_path_for`. Refuses read-only SOURCE roots, including via a
    symlinked directory or final component (`_resolve_write_target`)."""
    path = _resolve_write_target(metrics_path_for(out_path))
    _atomic_write_json(_json_safe(metrics), path)
    return path


# --- one-call export (shared by the CLI and the UI operator) -----------------
# Planted in the PENDING sidecar's `problems` for the whole window in which a carpet write
# is in flight (see `export_instances`'s two-phase protocol). Finding it on disk means: an
# export started and never reached the green flip — killed mid-write, or the carpet / final
# sidecar write failed — so this sidecar does NOT describe a landed carpet.
IN_PROGRESS_PROBLEM = (
    "export IN PROGRESS (or interrupted): this sidecar was written BEFORE the carpet and "
    "was never flipped to ok:true, so the carpet beside it is either the PREVIOUS run's or "
    "absent. Re-run the export")


def _try_write_metrics(metrics: dict, out_path: str) -> str | None:
    """Best-effort sidecar write on a FAILING export. NEVER raises — not even the TypeError
    a non-serializable value would otherwise produce (see `_atomic_write_json`): the caller
    is already raising the real diagnosis and must not have it replaced by a confusing
    secondary error.

    A failure here is safe at BOTH call sites, and neither relies on the carpet being
    untouched (the claim this docstring used to make, which was FALSE at the second one):
      * pre-carpet, after validation failed — nothing has been written at all, so the
        previous sidecar still describes the previous carpet: stale but coherent;
      * post-failure restate — the phase-1 `ok:false` sidecar is ALREADY on disk (it is
        written before the carpet), so failing to enrich it with the real error leaves the
        pair RED-over-carpet, i.e. fail-closed, merely less informative.
    """
    try:
        return write_metrics(metrics, out_path)
    except Exception:                       # noqa: BLE001 - "never raises" is the contract
        return None


def _failed(metrics: dict, reason: str) -> dict:
    """`metrics` restated as a FAILED attempt (never mutates the caller's dict)."""
    return dict(metrics, ok=False, problems=list(metrics.get("problems", [])) + [reason])


def export_instances(instances: Sequence[dict], variants: VariantRegistry,
                     out_path: str, region: dict | None = None,
                     frame: str = FRAME_BLENDER, proxy_size: float = 1.0,
                     requested_count: int | None = None,
                     scatter: dict | None = None,
                     allow_shortfall: bool = False) -> dict:
    """Validate + write metrics + write the doc. Raises ExportError with every problem
    listed if the doc would not load — or if the metrics say the export is not `ok`
    (e.g. a saturated scatter that under-delivered `requested_count`). THE single export
    path — the bpy operator and the headless CLI both end here, so the UI cannot drift
    from what the gate tests.

    `allow_shortfall` (default False) is the opt-in escape hatch threaded through to
    `build_metrics`: when True, a saturated scatter (shortfall > MAX_SHORTFALL_FRAC) is
    RECORDED in the sidecar's `shortfall` field but does NOT raise — the carpet writes and
    the export succeeds. Default behaviour is UNCHANGED (still hard-fails). The UI operator
    deliberately does NOT pass this (it stays strict); the escape hatch is a power-user CLI
    control (`--allow-shortfall`).

    THE WRITE PROTOCOL IS TWO-PHASE. Both files go down via temp-file + `os.replace`
    (`_atomic_write_json`), and the SIDECAR IS WRITTEN TWICE:

      1. `ok:false` + IN_PROGRESS_PROBLEM  — BEFORE the carpet;
      2. the carpet;
      3. `ok:true` (`metrics` verbatim)    — only once the carpet has landed.

    THE ACHIEVED INVARIANT, stated exactly: **an `ok:true` sidecar on disk implies the
    carpet beside it was fully written by that same attempt.** The reachable states are

      * green sidecar + this attempt's carpet    — the export completed (happy path);
      * RED sidecar + the PREVIOUS carpet or none — died before or at the carpet write;
      * RED sidecar + this attempt's carpet      — the carpet landed, the green flip did not;
      * an UNTOUCHED pair                        — refused target, or phase 1 failed, before
                                                   anything was written.

    so the only reachable inconsistency is RED-over-a-good-carpet: FAIL-CLOSED. What is
    NOT claimed: that the sidecar always describes the latest attempt. A phase-1 failure
    leaves the PREVIOUS run's sidecar in place — which is coherent, because the previous
    carpet is still there too, but it is stale, and calling it "the latest attempt" was the
    technically-true-yet-maximally-misleading half of the older wording.

    THE GUARANTEE IS PER-CARPET, WHICH IS NOW ALSO PER-PROCESS. With one fixed sidecar name
    per directory it held per-process only: two exports into the same directory shared the
    sidecar, so B completing inside A's phase-1..phase-3 window left A's carpet beside B's
    GREEN sidecar (reproduced: `ok:true instance_count=400` next to a 7-instance carpet,
    both processes exiting 0). The sidecar is named after the carpet by an INJECTIVE
    derivation (`metrics_path_for`) whose suffix `doc_target` RESERVES, so two exports to
    different `--out` names can no longer collide on a sidecar — the states above are the
    complete set for concurrent exports of DIFFERENT carpets too. Two concurrent exports of
    the SAME carpet still race each other (they are writing the same two files by
    definition); that is the author's own doing, and both files are individually atomic.

    WHY NOT A SINGLE WRITE IN EITHER ORDER — both orders have been shipped and both were
    the same defect with the operands swapped:
      * carpet-then-metrics: a metrics failure left the carpet replaced with the PREVIOUS
        run's `ok:true` sidecar beside it;
      * metrics-then-carpet: the `ok:true` sidecar lands, the carpet write then fails, and
        if the best-effort `ok:false` restate ALSO fails you have a green sidecar for a
        carpet that was never written.
    Any single write leaves a window in which a green sidecar and its carpet disagree, and
    two reachable events land inside it with no handler at all:
      * SIGKILL / OOM / Ctrl-C (`KeyboardInterrupt` is a `BaseException`, so no `except`
        here sees it) between the two writes;
      * a per-file-size limit (`RLIMIT_FSIZE` / disk quota / EFBIG). This one is why the
        phase order is `red -> carpet -> green` and not the reverse: the RED sidecar is
        strictly LARGER than the green one (it appends the marker text), so a limit that
        admits green also admits red, and a limit that rejects red aborts at phase 1 with
        NOTHING written. The old order failed exactly the other way — the limit admitted
        the green sidecar and rejected the red restate.
    Two-phase removes the window instead of moving it: the sidecar is RED for the whole
    duration of the carpet write, so every interruption is fail-closed by construction.

    The destination is resolved and guarded BEFORE any write, so a refused target
    (read-only SOURCE root, non-`.json`, missing directory) leaves nothing at all behind —
    not even a failure sidecar inside a protected root.
    """
    doc = build_doc(frame, variants, instances, region)
    disk = variants.disk_paths()
    problems = validate_doc(doc, variant_disk_paths=disk)
    metrics = build_metrics(doc, disk, problems, proxy_size, out_path,
                            requested_count=requested_count, scatter=scatter,
                            allow_shortfall=allow_shortfall)
    # The RESOLVED carpet path — every sidecar write below is derived from it, so the pair is
    # named consistently even when `out_path` reached us through a symlink or a relative name.
    target = doc_target(out_path)   # raises on a protected root / non-.json / missing dir

    if not metrics["ok"]:
        _try_write_metrics(metrics, target)         # ok:false — describes THIS attempt
        raise ExportError("carpet export FAILED validation:\n  - "
                          + "\n  - ".join(metrics["problems"]))

    # phase 1 — RED first. A failure HERE aborts before the carpet is touched (and it is the
    # BIGGER of the two sidecars, so a size limit trips here, not after the carpet).
    write_metrics(_failed(metrics, IN_PROGRESS_PROBLEM), target)
    try:
        write_doc(doc, out_path)                    # phase 2 — the carpet
        write_metrics(metrics, target)              # phase 3 — flip to ok:true, LAST
    except ExportError as exc:
        # The phase-1 RED sidecar is already on disk, so the pair is fail-closed whatever
        # happens next; enrich it with the real cause if we can.
        _try_write_metrics(_failed(metrics, f"export write failed: {exc}"), target)
        raise
    return metrics


def collect_variants(disk_paths: Sequence[str], godot_project_dir: str | None,
                     id_for: Callable[[str], str] = variant_id_for) -> VariantRegistry:
    """Header-check each variant `.vply` and register it in FIRST-SEEN order. The header
    read is the ONLY file access — no vertex bytes."""
    reg = VariantRegistry()
    for p in disk_paths:
        read_ply_header(p)          # provenance + resolvability; raises ExportError
        reg.add(id_for(p), to_godot_path(p, godot_project_dir), disk_path=p)
    return reg
