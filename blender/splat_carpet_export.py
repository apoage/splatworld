"""Blender carpet-export addon — the SECONDARY `splat_carpet 1` producer (M4 task 6).

Two entry paths, ONE export core:

  (a) interactive addon — install this file via Preferences > Add-ons > Install, then
      View3D sidebar (N) > "Splat Carpet": "Add Proxy" picks a variant `.vply` and drops
      a tagged proxy EMPTY; place/duplicate those proxies (`Shift+D`, `Alt+D`, or by hand);
      "Export Carpet" writes `<name>.instances.json`.

WHAT COUNTS AS A PROXY (read this before authoring a big scene). The export walks REAL
OBJECTS only — `bpy.data.objects` / `context.scene.objects` carrying the `splat_variant`
custom property. So `Shift+D` / `Alt+D` duplicates and hand-placed proxies export; anything
that exists only as a DEPSGRAPH instance is NOT exported:
  * geometry-nodes scatters (`Instance on Points` over a tagged proxy),
  * particle-system instancing / `Object > Duplication` (verts/faces),
  * collection-instance empties.
A GN scatter of 500 proxies therefore exports n=1 (the source object), not 500. That is a
scope boundary, not a bug to work around here: depsgraph instancing is the owner-attended
follow-on (the same task line as geometry-node weight-paint polish). To catch it the export
REPORTS the object counts it walked (`scanned=`/`tagged=`) — if you scattered 500 proxies
and the report says `tagged=1`, this is why.
HIDDEN PROXIES ARE STILL EXPORTED: hiding a proxy (`H` / hide_viewport / hide_render) does
not exclude it, because "hidden" is a viewport concern and the owner may be hiding proxies
just to see the ground. The report counts them (`hidden=`) so it is visible; delete or
untag a proxy you do not want in the carpet.

  (b) headless parametric scatter (what the gate drives):

      /snap/bin/blender --background --python blender/splat_carpet_export.py -- \
          --variants a.vply,b.vply --region=-8,-8,8,8 --count 12 --seed 7 \
          --out carpet/meadow.instances.json \
          [--ground 0.0] [--proxy-size 1.0] [--yaw-range=0,6.2832] \
          [--scale-range 0.9,1.2] [--min-dist 0.0] [--godot-project godot]

      NB the `=` form for any value that can start with `-`: argparse reads a bare
      `--region -8,...` as an option, not a value.

      The CLI *builds real proxy empties* at the scattered transforms and reads their
      world matrices back, so the headless path exercises the SAME proxy read-back code
      the UI operator uses (a gate on the CLI is a gate on the operator).

NEVER LOADS SPLATS. A variant is a proxy EMPTY (display type CUBE) carrying the variant
id + `.vply` path as custom properties; the heavy gaussians stay in the `.vply` and are
loaded only by Godot's `carpet_loader` at runtime. The only file access here is a
HEADER-ONLY PLY read (`carpet_export_core.read_ply_header`). There is no AABB in our PLY
header, so the proxy footprint comes from `--proxy-size` / the operator's Proxy Size
field — see the core module's docstring for why that must stay that way.

NEVER CONVERTS COORDINATES. Output is always `"frame": "blender_zup"` (raw Blender-world
TRS: Z-up, -Y forward). The ONE Blender->Godot conversion lives on the consumer side in
`godot/relight/carpet_loader.gd`, mirroring how `ply_io.colmap_to_godot` owns the one
COLMAP->Godot conversion applied once in `export`. There is deliberately no `--frame`
option: pre-converting here plus converting there = double conversion.

`bpy` is imported behind a guard so the module stays importable (and unit-testable)
outside Blender; all bpy classes are defined lazily inside `_ui_classes()`.

NB: NO `from __future__ import annotations` in this file. Blender resolves an operator's
`prop: bpy.props.X(...)` declarations through its class annotations, and PEP-563 turns
those into strings that registration cannot evaluate ("NameError: name 'bpy' is not
defined" at register time). The pure core keeps the future import; this file must not.
"""
import math
import os
import sys

bl_info = {
    "name": "Splat Carpet Export",
    "author": "splat-relight (M4 task 6)",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > Splat Carpet",
    "description": "Scatter lightweight .vply proxies and export the splat_carpet 1 "
                   "instances.json consumed by godot/relight/carpet_loader.gd",
    "category": "Import-Export",
}

try:                                    # guarded: the module must import without Blender
    import bpy                          # noqa: F401
    HAVE_BPY = True
except ImportError:                     # pragma: no cover - exercised by the pytest gate
    bpy = None
    HAVE_BPY = False


# --- core import (repo-root sys.path insert; core is stdlib-only on purpose) ---
def _core():
    """Import the pure-python export core, which is stdlib-only on purpose: the Blender
    lane should not depend on whichever numpy the host application happens to ship, nor pay
    for a numpy import to answer "is this one of our PLYs". NOT because Blender cannot
    import it — Blender 5.2 bundles numpy 2.3.4 and `from precompute.core import ply_io`
    succeeds there (verified). See `precompute/core/ply_header.py`'s docstring."""
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo not in sys.path:
        sys.path.insert(0, repo)
    from precompute.tools import carpet_export_core as core
    return core


PROXY_COLLECTION = "SplatCarpet"


# --- proxy build / read-back (shared by the CLI and the UI operator) ----------
def build_proxies(instances, variant_disk_paths, proxy_size=1.0,
                  collection_name=PROXY_COLLECTION):
    """Create one proxy EMPTY per instance at its Blender-frame TRS. Returns the objects
    in the order given. Names are zero-padded so the read-back's name sort reproduces
    scatter order (determinism: the emitted instance order must be reproducible)."""
    core = _core()
    coll = bpy.data.collections.get(collection_name)
    if coll is None:
        coll = bpy.data.collections.new(collection_name)
        bpy.context.scene.collection.children.link(coll)
    objs = []
    for i, inst in enumerate(instances):
        obj = bpy.data.objects.new("carpet_%05d" % i, None)
        obj.empty_display_type = "CUBE"
        # empty_display_size is a RADIUS for the CUBE display, hence the halving. This is
        # the ONLY footprint we have (no AABB in the PLY header) and it is cosmetic:
        # nothing in the emitted contract depends on it.
        obj.empty_display_size = max(float(proxy_size), 1e-4) * 0.5
        obj.location = (inst["pos"][0], inst["pos"][1], inst["pos"][2])
        obj.rotation_mode = "XYZ"
        obj.rotation_euler = (0.0, 0.0, float(inst["yaw"]))
        s = float(inst["scale"])
        obj.scale = (s, s, s)
        obj[core.PROP_VARIANT] = str(inst["variant"])
        obj[core.PROP_VPLY] = str(variant_disk_paths.get(str(inst["variant"]), ""))
        obj[core.PROP_SEED] = int(inst.get("seed", 0))
        coll.objects.link(obj)
        objs.append(obj)
    # A freshly linked object's `matrix_world` is stale until the depsgraph evaluates —
    # without this the read-back sees IDENTITY for every proxy and the export silently
    # emits a pile of instances at the origin (found the hard way, headless).
    bpy.context.view_layer.update()
    return objs


def _is_hidden(obj):
    """True if the proxy is hidden in the viewport / render (it is STILL exported — see the
    module docstring; this is only counted so a surprised author can see it)."""
    hidden = bool(getattr(obj, "hide_viewport", False)) or bool(getattr(obj, "hide_render", False))
    try:                                # view-layer hide (`H` / hide_set)
        hidden = hidden or not obj.visible_get()
    except (RuntimeError, AttributeError):   # no view layer to ask (rare, headless edge)
        pass
    return hidden


def instances_from_proxies(objs, godot_project_dir=None, master_seed=0):
    """Read proxy world transforms back into (instances, VariantRegistry).

    Iterates `objs` in NAME order (Blender's object/selection order is not a stable
    contract; a name sort is). `variants[]` first-seen order therefore follows that
    deterministic walk — which is what `carpet_loader` binds material regions against.

    Only REAL OBJECTS in `objs` are considered (see the module docstring: depsgraph /
    geometry-nodes / particle / collection instances are NOT exported), so the walked
    counts are PRINTED — `scanned=` vs `tagged=` is what makes a silent n=1 visible.

    A proxy the contract cannot express (shear, non-uniform scale, tilt, mirrored) raises
    ExportError from the core rather than emitting a wrong TRS.
    """
    core = _core()
    # `matrix_world` is only valid after a depsgraph evaluation (see build_proxies).
    bpy.context.view_layer.update()
    reg = core.VariantRegistry()
    instances = []
    objs = list(objs)
    tagged = [o for o in objs if core.PROP_VARIANT in o]
    hidden = sum(1 for o in tagged if _is_hidden(o))
    print("[carpet-export] proxies: scanned=%d tagged=%d hidden=%d "
          "(real objects only — depsgraph/geometry-nodes/particle instances are NOT exported)"
          % (len(objs), len(tagged), hidden))
    for i, obj in enumerate(sorted(tagged, key=lambda o: o.name)):
        vid = str(obj[core.PROP_VARIANT])
        disk = str(obj.get(core.PROP_VPLY, "") or "")
        if not disk:
            raise ExportAbort("proxy '%s' has no '%s' path property" % (obj.name, core.PROP_VPLY))
        core.read_ply_header(disk)      # HEADER ONLY: resolvable + really one of ours
        reg.add(vid, core.to_godot_path(disk, godot_project_dir), disk_path=disk)
        mw = obj.matrix_world
        loc, quat, scale = mw.decompose()
        eul = quat.to_euler("XYZ")
        seed = int(obj.get(core.PROP_SEED, core.instance_seed(master_seed, i)))
        # `decompose()` DISCARDS shear, so the raw 3x3 columns go along too — otherwise a
        # proxy sheared by a non-uniform parent scale exports a silently wrong yaw.
        m3 = mw.to_3x3()
        cols = [(m3.col[c][0], m3.col[c][1], m3.col[c][2]) for c in range(3)]
        instances.append(core.instance_from_proxy_trs(
            vid, (loc.x, loc.y, loc.z), (eul.x, eul.y, eul.z),
            (scale.x, scale.y, scale.z), seed, label="proxy '%s'" % obj.name,
            basis_cols=cols))
    return instances, reg


class ExportAbort(Exception):
    """Raised for addon-level (non-core) export failures."""


# --- headless CLI -------------------------------------------------------------
def _argv_after_dashdash(argv=None):
    argv = list(sys.argv if argv is None else argv)
    return argv[argv.index("--") + 1:] if "--" in argv else []


def _pair(text, name):
    """Parse a `min,max` CLI value. Raises ExportAbort (never a bare ValueError) — an
    exception type main() does not handle escapes as a Blender traceback and, because
    Blender exits 0 on a --python script exception, that used to be a SILENT FAILURE:
    exit 0, no output file, no result sentinel, and a stale carpet left in place."""
    bits = [b for b in str(text).split(",") if b.strip() != ""]
    if len(bits) != 2:
        raise ExportAbort("--%s wants 2 comma-separated numbers, got %r" % (name, text))
    try:
        return (float(bits[0]), float(bits[1]))
    except ValueError as exc:
        raise ExportAbort("--%s wants 2 comma-separated NUMBERS, got %r" % (name, text)) from exc


def _parse_args(args):
    import argparse
    p = argparse.ArgumentParser(
        prog="blender --background --python blender/splat_carpet_export.py --",
        description="Headless parametric splat-carpet scatter -> splat_carpet 1 instances.json")
    p.add_argument("--variants", required=True,
                   help="comma-separated variant .vply paths (HEADER read only)")
    p.add_argument("--region", required=True,
                   help="min_x,min_y,max_x,max_y of the scatter rect in the BLENDER ground "
                        "plane (Blender is Z-up, so the ground plane is XY). Use the "
                        "--region=-8,-8,8,8 form for negative bounds")
    p.add_argument("--count", type=int, required=True, help="target instance count")
    p.add_argument("--seed", type=int, default=0, help="master scatter seed")
    p.add_argument("--out", required=True, help="output <name>.instances.json")
    p.add_argument("--ground", type=float, default=0.0,
                   help="ground height along Blender +Z (contract key: region.ground_y)")
    p.add_argument("--proxy-size", type=float, default=1.0,
                   help="proxy empty footprint in metres (cosmetic; there is NO AABB in "
                        "the PLY header to derive it from — see carpet_export_core)")
    p.add_argument("--yaw-range", default="0,6.283185307179586",
                   help="min,max yaw in radians about Blender +Z")
    p.add_argument("--scale-range", default="1,1", help="min,max uniform scale")
    p.add_argument("--min-dist", type=float, default=0.0,
                   help="minimum spacing between instances (0 = off)")
    p.add_argument("--allow-shortfall", action="store_true", default=False,
                   help="opt-in escape hatch: a saturated scatter (shortfall > 10%%) is "
                        "RECORDED in the sidecar but does NOT fail the export — for a "
                        "deliberate high-density author who will cull later. Default (unset) "
                        "is the strict behaviour (fail). NOT a UI operator field: the operator "
                        "stays strict; this is a power-user CLI control")
    p.add_argument("--godot-project", default=None,
                   help="Godot project dir; variants under it are emitted as res:// "
                        "paths (default: <repo>/godot)")
    return p.parse_args(args)


RESULT_SENTINEL = "CARPET_EXPORT_RESULT"


def _fail(msg, code=1):
    """THE only non-zero return path, and the reason `main()` catches everything: once
    `main()` runs, a non-zero return ALWAYS carries a `CARPET_EXPORT_RESULT FAIL` line on
    stdout. Without that, an escaping exception makes Blender print a traceback and still
    exit 0 (a caller checking the exit code records success) while a bare `return 1` with no
    sentinel defeats a caller grepping stdout — either way a failed re-export reads as
    success and silently leaves the previous carpet in place.

    THE CONVERSE DOES NOT HOLD, and callers must not assume it: two exits this script never
    reaches carry NO sentinel at all.
      * `blender -b -P script.py --variants ...` (the `--` before our args FORGOTTEN) —
        Blender rejects the unknown argv itself and exits non-zero before the script runs;
      * `blender -b -P script.py` with no args — the intended UI-registration path, exit 0.
    So `absence of FAIL` is NOT success. **Gate on the presence of
    `CARPET_EXPORT_RESULT PASS`**, which only ever follows a completed export."""
    print("[carpet-export] FAIL: %s" % msg, file=sys.stderr)
    print("%s FAIL" % RESULT_SENTINEL)
    sys.stdout.flush()
    return code


def main(args=None):
    """Headless entry point. Returns 0 on success, non-zero on ANY failure — and every
    non-zero return goes through `_fail`, so it always prints the FAIL sentinel."""
    core = _core()
    try:
        ns = _parse_args(_argv_after_dashdash() if args is None else args)
    except SystemExit as exc:               # argparse: bad/missing option, or --help
        code = 0 if exc.code is None else exc.code
        if code:
            return _fail("bad command line (see --help above)", code)
        return 0
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    project = ns.godot_project if ns.godot_project else os.path.join(repo, "godot")

    try:
        # THE TWO options argparse's bare `type=float` lets through unvalidated. (The comment
        # that used to sit here claimed everything else was "already caught downstream by
        # validate_doc / the shortfall metric" — wrong about WHICH options and wrong about
        # WHO catches them. The accurate map is below, and each line was reproduced.)
        #
        #   * `--proxy-size` never reaches the scatter, so nan/inf flowed straight into the
        #     metrics sidecar as a literal `NaN` — invalid JSON that Godot's
        #     JSON.parse_string, jq and strict JS all REJECT — with rc=0 and PASS.
        #   * `--min-dist` degrades SILENTLY to "off". `scatter_region` builds the spacing
        #     grid only `if min_dist > 0.0`, and both `nan > 0.0` and `-5 > 0.0` are False,
        #     so `--count 30 --seed 9 --min-dist nan --region=-4,-4,4,4` placed all 30
        #     instances 0.2734 m apart at rc=0 / PASS: a spacing request ignored with no
        #     trace on disk. (`inf` did fail, but only as a 97% SHORTFALL — misdiagnosed as
        #     a region too small for the count, not as a bad value.) The scatter parameters
        #     are recorded in the sidecar now too (`build_metrics(..., scatter=...)`), so a
        #     future degradation of this kind at least leaves evidence.
        #
        # What genuinely IS caught downstream, and by whom — note it is NEVER `validate_doc`:
        # every one of these dies in the PROXY READ-BACK, which runs first.
        #   * `--region` non-numeric        -> the `float()` parse just below;
        #   * `--region` / `--ground` nan   -> `instance_from_proxy_trs` ("non-finite /
        #                                      malformed location");
        #   * `--yaw-range` / `--scale-range` nan -> `check_no_shear` ("non-finite 3x3 basis");
        #   * `--scale-range` non-positive  -> `scatter_region` ("strictly positive").
        if not math.isfinite(ns.proxy_size) or ns.proxy_size <= 0.0:
            raise ExportAbort("--proxy-size wants a finite POSITIVE number of metres, "
                              "got %r" % (ns.proxy_size,))
        if not math.isfinite(ns.min_dist) or ns.min_dist < 0.0:
            raise ExportAbort("--min-dist wants a finite NON-NEGATIVE number of metres "
                              "(0 = off), got %r" % (ns.min_dist,))
        try:
            rmin_x, rmin_y, rmax_x, rmax_y = [float(b) for b in ns.region.split(",")]
        except ValueError:
            raise ExportAbort("--region wants min_x,min_y,max_x,max_y (got %r)" % ns.region)

        disk_paths = [p for p in ns.variants.split(",") if p.strip()]
        seed_reg = core.collect_variants(disk_paths, project)
        region = core.make_region((rmin_x, rmin_y), (rmax_x, rmax_y), ns.ground)
        yaw_range = _pair(ns.yaw_range, "yaw-range")
        scale_range = _pair(ns.scale_range, "scale-range")
        scattered = core.scatter_region(
            region, seed_reg.ids(), ns.count, ns.seed,
            yaw_range=yaw_range, scale_range=scale_range, min_dist=ns.min_dist)

        # Round-trip through real Blender proxies so the headless path covers the SAME
        # read-back the UI operator uses (and so a proxy Blender cannot express fails here).
        objs = build_proxies(scattered, seed_reg.disk_paths(), ns.proxy_size)
        instances, reg = instances_from_proxies(objs, project, master_seed=ns.seed)

        metrics = core.export_instances(
            instances, reg, ns.out, region=region,
            frame=core.FRAME_BLENDER, proxy_size=ns.proxy_size,
            requested_count=ns.count,
            allow_shortfall=ns.allow_shortfall,
            # the scatter's own inputs, so the carpet is reproducible from its sidecar and a
            # silently-degrading parameter leaves evidence (see core.scatter_params)
            scatter=core.scatter_params(ns.seed, ns.min_dist, yaw_range, scale_range))
    except (core.ExportError, ExportAbort) as exc:
        return _fail(exc)
    except Exception as exc:                # noqa: BLE001 - see _fail: the invariant is
        # `non-zero exit <=> FAIL sentinel`, so NOTHING may escape to Blender (which prints
        # a traceback and then exits 0). The traceback is still printed, for debugging.
        import traceback
        traceback.print_exc()
        return _fail("unexpected %s: %s" % (type(exc).__name__, exc))

    print("[carpet-export] frame=%s variants=%d instances=%d rendered_points=%d%s"
          % (metrics["frame"], metrics["variant_count"], metrics["instance_count"],
             metrics["rendered_points"], "  OVER BUDGET" if metrics["over_budget"] else ""))
    print("%s PASS out=%s" % (RESULT_SENTINEL, os.path.abspath(ns.out)))
    return 0


# --- Blender UI (operators + panel; classes built lazily so bpy stays optional) ---
def _ui_classes():
    core = _core()

    class SPLAT_OT_carpet_add_proxy(bpy.types.Operator):
        """Pick a variant .vply and drop a tagged proxy empty at the 3D cursor"""
        bl_idname = "splat.carpet_add_proxy"
        bl_label = "Add Splat Proxy"
        bl_options = {"REGISTER", "UNDO"}

        filepath: bpy.props.StringProperty(subtype="FILE_PATH")
        filter_glob: bpy.props.StringProperty(default="*.vply;*.ply", options={"HIDDEN"})
        proxy_size: bpy.props.FloatProperty(
            name="Proxy Size", default=1.0, min=1e-4,
            description="Proxy footprint in metres (cosmetic — there is no AABB in the "
                        "PLY header to derive it from)")

        def invoke(self, context, event):
            context.window_manager.fileselect_add(self)
            return {"RUNNING_MODAL"}

        def execute(self, context):
            path = bpy.path.abspath(self.filepath)
            try:
                header = core.read_ply_header(path)      # HEADER ONLY
            except core.ExportError as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}
            vid = core.variant_id_for(path)
            inst = core.instance(vid, tuple(context.scene.cursor.location), 0.0, 1.0, 0)
            objs = build_proxies([inst], {vid: path}, self.proxy_size)
            objs[0].name = "proxy_%s" % vid
            self.report({"INFO"}, "proxy '%s' (%d splats, not loaded)"
                        % (vid, header.n_vertex))
            return {"FINISHED"}

    class SPLAT_OT_carpet_export(bpy.types.Operator):
        """Export every tagged proxy as a splat_carpet 1 instances.json"""
        bl_idname = "splat.carpet_export"
        bl_label = "Export Carpet"
        bl_options = {"REGISTER"}

        filepath: bpy.props.StringProperty(subtype="FILE_PATH",
                                           default="//carpet.instances.json")
        # Blender's file browser does not append an extension for a plain Operator (only
        # ExportHelper does, via filename_ext), so an author who types a bare `meadow` in the
        # browser handed `core.export_instances` a non-`.json` target and got a CANCELLED
        # export. Kept as a HIDDEN property purely as the documented record of the extension
        # this operator appends in `execute`; the CLI rule is untouched.
        filename_ext: bpy.props.StringProperty(default=".json", options={"HIDDEN"})
        filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})
        selected_only: bpy.props.BoolProperty(
            name="Selected Only", default=False,
            description="Export only selected proxies instead of the whole scene")
        proxy_size: bpy.props.FloatProperty(name="Proxy Size", default=1.0, min=1e-4)
        godot_project: bpy.props.StringProperty(
            name="Godot Project", subtype="DIR_PATH", default="",
            description="Variants under this dir are emitted as res:// paths "
                        "(blank = <repo>/godot)")

        def invoke(self, context, event):
            context.window_manager.fileselect_add(self)
            return {"RUNNING_MODAL"}

        def execute(self, context):
            objs = (list(context.selected_objects) if self.selected_only
                    else list(context.scene.objects))
            repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            project = (bpy.path.abspath(self.godot_project) if self.godot_project
                       else os.path.join(repo, "godot"))
            # `core.export_instances` refuses a target that does not end in `.json` (it
            # opens with mode "w", and a mistyped variant path would truncate the asset).
            # A plain Operator's file browser appends nothing, so a bare `meadow` typed in
            # the browser was CANCELLED with a message about an extension the operator never
            # offered to add. Append it here instead — the CLI keeps the strict rule, since
            # `--out` is typed deliberately and a silent rename there would hide a typo.
            path = bpy.path.abspath(self.filepath)
            if not path.lower().endswith(core.DOC_SUFFIX):
                path += core.DOC_SUFFIX
            try:
                instances, reg = instances_from_proxies(objs, project)
                if not instances:
                    raise ExportAbort("no tagged proxies found (use Add Splat Proxy, or "
                                      "set the '%s' custom property)" % core.PROP_VARIANT)
                # Derive `region` from the proxies' bounding box so operator output carries the
                # SAME authoring-metadata block the CLI always writes (line ~340). Blender is
                # Z-up, so the ground plane is XY: min/max over the proxies' XY locations, and
                # `ground_y` = the MINIMUM proxy Z (the lowest proxy — the honest "ground" when
                # proxies are placed at varying heights, e.g. on a slope). Kept in BLENDER frame
                # (the doc's declared frame is blender_zup; `region` is authoring metadata in the
                # doc's frame — see core.make_region's FRAME NOTE). The loader does not consume
                # `region` today, so this is harmless at load but makes operator/CLI output
                # interchangeable.
                xs = [float(i["pos"][0]) for i in instances]
                ys = [float(i["pos"][1]) for i in instances]
                zs = [float(i["pos"][2]) for i in instances]
                region = core.make_region((min(xs), min(ys)), (max(xs), max(ys)), min(zs))
                metrics = core.export_instances(
                    instances, reg, path,
                    region=region,
                    frame=core.FRAME_BLENDER, proxy_size=self.proxy_size)
            except (core.ExportError, ExportAbort) as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}
            self.report({"INFO"}, "carpet: %d instances / %d variants / %d rendered pts%s -> %s"
                        % (metrics["instance_count"], metrics["variant_count"],
                           metrics["rendered_points"],
                           " (OVER BUDGET)" if metrics["over_budget"] else "", path))
            return {"FINISHED"}

    class VIEW3D_PT_splat_carpet(bpy.types.Panel):
        bl_label = "Splat Carpet"
        bl_idname = "VIEW3D_PT_splat_carpet"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Splat Carpet"

        def draw(self, context):
            col = self.layout.column(align=True)
            col.operator("splat.carpet_add_proxy", icon="OUTLINER_OB_EMPTY")
            col.operator("splat.carpet_export", icon="EXPORT")
            # The count the export will actually walk (real tagged OBJECTS — a
            # geometry-nodes / particle scatter of a proxy still reads as 1 here, which is
            # precisely the surprise this label exists to prevent), plus how many of those
            # are hidden yet still exported. See the module docstring.
            tagged = [o for o in context.scene.objects if core.PROP_VARIANT in o]
            col.label(text="tagged proxies: %d" % len(tagged))
            col.label(text="hidden (still exported): %d"
                      % sum(1 for o in tagged if _is_hidden(o)))

    return (SPLAT_OT_carpet_add_proxy, SPLAT_OT_carpet_export, VIEW3D_PT_splat_carpet)


_REGISTERED = []


def register():
    if not HAVE_BPY:                      # pragma: no cover
        raise RuntimeError("splat_carpet_export.register() needs Blender (bpy)")
    for cls in _ui_classes():
        bpy.utils.register_class(cls)
        _REGISTERED.append(cls)


def unregister():
    while _REGISTERED:
        bpy.utils.unregister_class(_REGISTERED.pop())


if __name__ == "__main__":
    if "--" in sys.argv:
        sys.exit(main())
    elif HAVE_BPY:                        # `blender --python this.py` -> just add the UI
        register()
        print("[carpet-export] UI registered (View3D sidebar > Splat Carpet). "
              "Pass `-- --help` for the headless scatter.")
