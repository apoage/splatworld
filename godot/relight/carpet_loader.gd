@tool
extends RefCounted
class_name CarpetLoader

# M4 carpet loader (task 1, THE SPINE). Instances a hand-written `instances.json`
# (D-INSTANCES-CONTRACT) into GaussianSplatNodes that SHARE Gaussian data by resource-
# object identity, and registers the concatenated per-variant materials with RelightPass.
#
# Contract (schema "splat_carpet 1"):
#   {"schema":"splat_carpet 1", "frame":"godot"|"blender_zup",
#    "region":{...}(optional, unused at load),
#    "variants":[{"id","path"}, ...],
#    "instances":[{"variant","pos":[x,y,z],"yaw","scale","seed"}, ...]}
# TRS-only: pos + single Y-yaw + SCALAR uniform scale (relight.glsl:188-192 transforms
# the normal with rotation-only mat3(model), so shear / non-uniform scale is forbidden —
# the contract structurally cannot express them). `seed` is reserved for M5 wind phase
# and ignored here.
#
# ─── STRICTNESS: `yaw`/`scale` are REQUIRED, variant ids are UNIQUE ──────────────────
# The two producers (Splat Studio via scatter_core.build_doc, and blender/
# splat_carpet_export.py via carpet_export_core.validate_doc) both REFUSE to emit a doc
# missing `yaw`/`scale` or carrying duplicate variant ids. The loader used to accept both,
# which made it strictly more permissive than every writer — and each gap was a
# silent-wrong-data path, not a convenience:
#   * a missing `yaw`/`scale` was defaulted (0 / 1.0), so a hand-edited carpet whose author
#     dropped a key rendered a DIFFERENT layout with ok:true and no diagnostic;
#   * duplicate `variants[]` ids resolved last-write-wins, so the doc rendered the WRONG
#     variant's splats for that id (reproduced: `leafy` got `grassy`'s data) — and there is
#     no legitimate use for two paths under one id.
# Both are now loud refusals (the doc is a contract; an author editing JSON by hand gets
# told which key is missing rather than a silently different carpet). `instances: []` stays
# LOADABLE — it is a meaningful "clear the carpet" state, and Splat Studio's own autosave
# emits one when an op list expands to zero instances — but it CLEARS the global relight
# material buffer, so it logs a warning rather than passing unremarked.
#
# BOTH FRAMES ARE HELD TO THIS, equally: strictness is about the CONTRACT's fields, so it is
# frame-independent, and it applies to producer-emitted and hand-authored docs alike.
#
# ─── FRAME: the ONE Blender(Z-up) → Godot(Y-up) conversion (task 6) ──────────────────
# `frame` names the coordinate frame of every TRS in the doc. Two are accepted:
#   "godot"       — already Godot convention (Y-up, −Z forward). NO conversion is applied,
#                   which is the ONLY sense in which this path is unchanged from task 1
#                   (Splat Studio, carpet_perf, hand-authored carpets): the STRICTNESS block
#                   above tightened what BOTH frames accept, so a task-1-era doc missing
#                   `yaw`/`scale` is refused here too.
#   "blender_zup" — raw Blender world TRS (Z-up, −Y forward) as emitted by
#                   blender/splat_carpet_export.py. Converted HERE, exactly once.
#
# This is the second (and last) coordinate conversion in the project, and like
# ply_io.colmap_to_godot (COLMAP→Godot, applied once in `export`) it is *documented and
# applied in exactly one place*. The Blender producer NEVER pre-converts — it has no
# --frame option for that reason. If a Blender-authored carpet lands mirrored or rotated,
# the bug is HERE, never patched producer-side.
#
# Derivation. Three constraints pin the change of basis M (Blender vector → Godot vector):
#   (1) up      → up      : +Z_b → +Y_g
#   (2) forward → forward : −Y_b → −Z_g, i.e. +Y_b → +Z_g
#   (3) det(M) = +1 — a PROPER rotation, no reflection. Mandatory: relight.glsl:188-192
#       transforms the normal with the rotation-only mat3(model), so a reflected basis
#       would flip every shaded normal against its own geometry (and no quaternion
#       represents a reflection).
# (1)+(2) fix two columns; (3) then FORCES the third: +X_b → −X_g. (Taking +X_b → +X_g
# yields det = −1, a reflection — rejected.)
#
#     M = | −1  0  0 |        p_godot = M · p_blender = (−x_b, z_b, y_b)
#         |  0  0  1 |
#         |  0  1  0 |
#
# det(M) = +1 and trace(M) = −1, so M is the 180° rotation about the axis (0,1,1)/√2;
# M = Mᵀ = M⁻¹ (an involution).
#
# YAW converts too — and its sign is PRESERVED, which is a result, not an assumption. A
# Blender yaw is a rotation about +Z_b; the Godot instance basis must be the same physical
# rotation expressed in the Godot frame, i.e. M · R_z(t) · M⁻¹. Conjugating a rotation by a
# PROPER rotation carries its axis and keeps its angle: R(n,t) ↦ R(M·n, t). Since
# M(+Z_b) = +Y_g that is exactly Basis(Vector3.UP, t). Written out:
#     M · R_z(t) · M = [[cos t, 0, sin t], [0, 1, 0], [−sin t, 0, cos t]] = R_y(t)
# The sign survives because M does not flip the up axis (+Z_b → +Y_g, not −Y_g) and is not
# a reflection; either would negate it. Asserted, not trusted: carpet_smoke.gd's
# _test_frame_math rebuilds the conjugated rotation from an independent direction argument
# and compares it to the yaw-derived basis, so "fixing" the sign turns the gate RED.
#
# For the record, the OTHER proper rotation carrying +Z_b → +Y_g is (x_b, z_b, −y_b) — the
# common Blender/glTF map, which keeps +X and sends Blender forward −Y_b to +Z_g (Godot
# BACKWARD). The two differ by diag(−1,1,−1), i.e. a 180° yaw — the same azimuth ambiguity
# ply_io.py:69-74 records for GDGS. We match forward-to-forward per the contract's
# "Blender world = Z-up, −Y forward".
#
# NOT converted: `region` (the loader never consumes it — authoring metadata, so it stays
# in the doc's declared frame) and `scale` (a scalar is frame-invariant).
#
# The one fragile coupling (relight.glsl:171-172): the shader reads
# `materials[si.y]` where si.y is the GLOBAL unique splat-data index built by
# GaussianSceneRegistry in FIRST-SEEN order (= the order nodes are add_child'd =
# the order we spawn instances here). So the ordered unique-resource list passed to
# RelightPass.set_materials_multi MUST match that spawn/first-seen order, and each
# variant's .vply resource OBJECT must be loaded ONCE and shared across all its
# instances (a re-load = a new object = a duplicate VRAM upload + wrong offsets).
#
# OWNERSHIP PRECONDITION (correctness): set_materials_multi OVERWRITES the single global
# RelightPass material buffer with ONLY this carpet's unique resources, in this carpet's
# spawn order. That buffer is indexed by the registry's GLOBAL first-seen order over ALL
# registered GaussianSplatNodes. Therefore the caller MUST guarantee the carpet owns the
# ENTIRE set of registered splat nodes: any OTHER GaussianSplatNode registered before the
# carpet's nodes (or a stale prior carpet not removed before a rebuild) prepends an entry
# to the registry's first-seen order that `ordered_resources` lacks -> every si.y shifts
# -> the whole scene mis-shades. Before calling load_carpet, remove/free any previously
# spawned carpet (and do not mix a lone single-asset RelightPlyLoader node into the same
# scene). The loader has no registry handle so this cannot be asserted here.
#
# ATOMICITY: load_carpet is all-or-nothing. It fully VALIDATES every instance (resolve
# variant, lazy-load its resource, check pos/yaw/scale) with NO add_child and NO
# RelightPass mutation FIRST; only once all instances validate does it spawn nodes and set
# materials. On any failure it mutates nothing and returns ok:false, so a failed (re)load
# can never leave orphan nodes in the render buffer or a stale material buffer that
# mismatches the merged point count (which would drive materials[si.y] out of bounds).

const RelightPlyLoader = preload("res://relight/relight_ply_loader.gd")
const RelightPass = preload("res://relight/relight_pass.gd")

const SCHEMA := "splat_carpet 1"
const FRAME_GODOT := "godot"
const FRAME_BLENDER := "blender_zup"

# Per-parent cache of the last resync's ordered resource IDs (instance_id() per
# RelightGaussianResource). Lets resync_materials detect the "unique set + order
# unchanged" case (add/remove an instance of an ALREADY-PLACED variant — the common
# incremental edit) and SKIP set_materials_multi entirely, so _material_version does
# not bump and no buffer is re-uploaded. Keyed by carpet_parent.get_instance_id() so
# two coexisting carpets (e.g. a compare-A/B scene) don't shadow each other.
static var _resync_state: Dictionary = {}


# Parses `json_path`, VALIDATES every instance, then (only if all valid) spawns one
# GaussianSplatNode per instance under `parent`, assigns the cached (shared) variant
# resource, add_child's it, THEN sets its transform (pos + Y-yaw + uniform scale) per D3,
# and finally registers the ordered unique-resource materials with RelightPass. Returns:
#   {"ok": bool, "error": String,
#    "nodes": Array[GaussianSplatNode],           # one per instance, spawn order
#    "ordered_resources": Array,                  # unique resources, first-seen order
#    "node_variant": Array[String]}               # variant id per node (parallel to nodes)
# On failure: nodes/ordered_resources/node_variant empty, no node parented, RelightPass
# untouched.
static func load_carpet(json_path: String, parent: Node) -> Dictionary:
	if parent == null:
		return _err("parent node is null")

	var f := FileAccess.open(json_path, FileAccess.READ)
	if f == null:
		return _err("cannot open %s" % json_path)
	var text := f.get_as_text()
	f.close()

	var parsed = JSON.parse_string(text)
	if parsed == null or not (parsed is Dictionary):
		return _err("%s: not a JSON object" % json_path)
	var doc: Dictionary = parsed

	# TYPE GUARD + `str(...)` (NOT the `String()` constructor). Two layers defend every
	# doc-controlled String field (schema/frame/id/path/variant):
	#   1. TYPE GUARD: a present-but-non-string value is refused HERE with a clean message naming
	#      the field + bad type, BEFORE any coercion. This closes the Python-vs-Godot str()
	#      divergence (`validate_doc` mirrors it field-for-field): Python str(True)="True" /
	#      str({})="{}" / str(None)="None" vs Godot str(true)="true" / str({})="{  }" /
	#      str(null)="<null>". Without it a hand-authored doc with a non-string id that coerces to
	#      a matching variant loaded ok:true here while the Python validator (str()-coercing the
	#      same value differently) also accepted it — green sidecar, unloadable carpet. With the
	#      guard neither validator ever str()-coerces a non-string, so the two cannot diverge.
	#   2. `str(...)` (NOT `String()`): `String({})` RAISES `Invalid call 'String' constructor`
	#      and ABORTS load_carpet (caller fails closed by accident with NO diagnostic). `str()`
	#      safely stringifies; with the type guard above it only ever sees a String (a no-op),
	#      kept for coherence so a partial revert cannot crash on a dict-valued variant id.
	var schema_val = doc.get("schema", "")
	if not (schema_val is String):
		return _err("%s: 'schema' must be a string, got %s" % [json_path, type_string(typeof(schema_val))])
	if str(schema_val) != SCHEMA:
		return _err("%s: schema '%s' != '%s'" % [json_path, schema_val, SCHEMA])
	var frame_val = doc.get("frame", "")
	if not (frame_val is String):
		return _err("%s: 'frame' must be a string, got %s" % [json_path, type_string(typeof(frame_val))])
	var frame := str(frame_val)
	if frame != FRAME_GODOT and frame != FRAME_BLENDER:
		return _err("%s: frame '%s' unsupported (need '%s' or '%s')" % [json_path, frame, FRAME_GODOT, FRAME_BLENDER])
	# The ONE conversion switch (see the FRAME block in the file header). frame=="godot"
	# leaves this false, so that path never touches a converted value — it is
	# behaviour-identical to task 1.
	var convert_frame := frame == FRAME_BLENDER

	var variants = doc.get("variants", null)
	if not (variants is Array) or (variants as Array).is_empty():
		return _err("%s: 'variants' missing or empty" % json_path)
	var instances = doc.get("instances", null)
	if not (instances is Array):
		return _err("%s: 'instances' missing" % json_path)

	# Map declared variant id -> path (no loading yet; resources load lazily on first
	# instance reference in the validation pass, so an unreferenced declared variant never
	# triggers a multi-million-splat parse). Duplicate ids are REFUSED, not resolved
	# last-write-wins: two paths under one id renders the WRONG variant's splats.
	var variant_path := {}          # id -> path
	for v in variants:
		if not (v is Dictionary) or not v.has("id") or not v.has("path"):
			return _err("%s: variant entry missing 'id'/'path'" % json_path)
		if not (v["id"] is String):
			return _err("%s: variant 'id' must be a string, got %s" % [json_path, type_string(typeof(v["id"]))])
		if not (v["path"] is String):
			return _err("%s: variant 'path' must be a string, got %s" % [json_path, type_string(typeof(v["path"]))])
		var decl_id := str(v["id"])
		if variant_path.has(decl_id):
			return _err(("%s: duplicate variant id '%s' — each id must map to exactly ONE "
					+ "path (a second entry used to win silently, rendering the wrong "
					+ "variant's splats for every instance of that id)") % [json_path, decl_id])
		variant_path[decl_id] = str(v["path"])

	# ---- VALIDATION PASS: resolve + validate EVERY instance. No add_child, no
	# RelightPass mutation. Builds an in-memory spawn plan + first-seen unique list. ----
	var path_res := {}              # path -> RelightGaussianResource (load-once cache)
	var plan: Array = []            # [{res, origin:Vector3, yaw:float, scale:float, vid:String}]
	var ordered_resources: Array = []
	var seen := {}                  # resource instance_id -> true (first-seen tracking)

	for inst in instances:
		if not (inst is Dictionary):
			return _err("%s: instance is not an object" % json_path)
		var variant_val = inst.get("variant", "")
		if not (variant_val is String):
			return _err("%s: instance 'variant' must be a string, got %s" % [json_path, type_string(typeof(variant_val))])
		var vid := str(variant_val)
		if not variant_path.has(vid):
			return _err("%s: instance references unknown variant '%s'" % [json_path, vid])

		# Lazy load (cache by path so two ids sharing a path -> same object -> one upload).
		var p: String = variant_path[vid]
		if not path_res.has(p):
			var r = RelightPlyLoader.load(p)
			if r == null:
				return _err("%s: variant '%s' failed to load '%s'" % [json_path, vid, p])
			path_res[p] = r
		var res = path_res[p]

		var origin = _to_vec3(inst.get("pos", null))
		if origin == null:
			return _err("%s: instance (variant '%s') has bad 'pos' (need 3 finite numbers)" % [json_path, vid])
		# yaw/scale are REQUIRED (see the STRICTNESS block in the header): a defaulted 0 / 1.0
		# renders a silently DIFFERENT layout from the one the author wrote. Presence is
		# checked before the type so the message names the actual fault.
		if not inst.has("yaw"):
			return _err(("%s: instance (variant '%s') has no 'yaw' — the contract requires it "
					+ "explicitly (it used to default to 0, silently changing the layout)")
					% [json_path, vid])
		if not inst.has("scale"):
			return _err(("%s: instance (variant '%s') has no 'scale' — the contract requires it "
					+ "explicitly (it used to default to 1.0, silently changing the layout)")
					% [json_path, vid])
		# yaw/scale MUST be JSON numbers — raw float() would throw on an array/object and
		# silently coerce a string/bool ("foo"->0, true->1). Reject non-numbers cleanly.
		var yaw_n = _as_number(inst["yaw"])
		if yaw_n == null:
			return _err("%s: instance (variant '%s') 'yaw' is not a number" % [json_path, vid])
		var yaw: float = yaw_n
		if not is_finite(yaw):
			return _err("%s: instance (variant '%s') has non-finite 'yaw'" % [json_path, vid])
		# T63-rework-1 (R70 MAJ-1): same post-float32-cast rule as pos/scale. 1e39 is a finite float64 but inf as
		# float32, and Basis(UP, inf) is a NaN transform. The frame conversion only negates/permutes yaw, so
		# checking the cast of the authored value covers both frames.
		if not is_finite(PackedFloat32Array([yaw])[0]):
			return _err("%s: instance (variant '%s') 'yaw' %s overflows float32" % [json_path, vid, str(yaw)])
		var scale_n = _as_number(inst["scale"])
		if scale_n == null:
			return _err("%s: instance (variant '%s') 'scale' is not a number" % [json_path, vid])
		var scale: float = scale_n
		if not is_finite(scale) or scale <= 0.0:
			return _err("%s: instance (variant '%s') has non-positive/non-finite scale %s" % [json_path, vid, str(scale)])
		# T63/A5-03: the TRS is built in float32. A scale that overflows (1e39 -> inf) or underflows
		# (1e-50 -> 0) there, or whose cubed determinant leaves float32 range, yields an inf/NaN/singular
		# basis. Refuse using the actual float32 basis the spawn pass will build.
		var chk_basis := Basis(Vector3.UP, 0.0).scaled(Vector3(scale, scale, scale))
		var chk_det := chk_basis.determinant()
		if not is_finite(chk_det) or chk_det <= 0.0 or not is_finite(chk_basis.x.x) or chk_basis.x.x <= 0.0:
			return _err("%s: instance (variant '%s') scale %s overflows/underflows float32 (degenerate basis, det=%s)" % [json_path, vid, str(scale), str(chk_det)])

		# THE conversion, applied here and nowhere else (file header FRAME block). It runs
		# AFTER validation because validation is frame-independent (M is an axis
		# permutation with one sign flip: it preserves finiteness, and yaw/scale bounds are
		# unchanged) and because the rejection messages should quote the doc's own numbers.
		if convert_frame:
			origin = blender_to_godot_pos(origin)
			yaw = blender_yaw_to_godot(yaw)

		# First-seen unique-resource registration MUST mirror the registry: append the
		# resource the FIRST time an instance uses it, in spawn (= instance) order.
		var rid: int = res.get_instance_id()
		if not seen.has(rid):
			seen[rid] = true
			ordered_resources.append(res)

		plan.append({"res": res, "origin": origin, "yaw": yaw, "scale": scale, "vid": vid})

	# ---- SPAWN PASS: every instance validated, so this cannot fail partway. ----
	# A zero-instance carpet is LOADABLE (see the STRICTNESS block) but it OVERWRITES the
	# single global RelightPass material buffer with nothing, so every previously bound
	# material goes away. Warned HERE, not at the `instances` type check: up there the doc
	# could still be REFUSED below (a duplicate variant id), and the warning would then have
	# claimed a clearing that never happened. Past this line the load is committed.
	#
	# Provenance is deliberately NOT asserted. An earlier wording said "both producers refuse
	# to emit a zero-instance carpet, so this doc was hand-authored" — false: Splat Studio's
	# own autosave emits one whenever a committed op list expands to zero instances
	# (commit_fill -> _rebuild -> build_doc -> load_carpet), which is a normal editing state.
	if (instances as Array).is_empty():
		push_warning(("[carpet] %s: 'instances' is EMPTY — loading it CLEARS the global "
				+ "RelightPass material buffer, so every material bound by a previous carpet "
				+ "goes away") % json_path)

	var nodes: Array = []
	var node_variant: Array = []
	for e in plan:
		var node := GaussianSplatNode.new()
		node.gaussian = e["res"]
		parent.add_child(node)
		# D3: set the transform AFTER add_child so it overrides GDGS's conditional -PI Z
		# default flip (fires in _enter_tree only when transform ~= identity). TRS-only:
		# uniform scale * Y-yaw rotation, then origin. Rotation-only basis keeps
		# relight.glsl's mat3(model) normal transform valid.
		var s: float = e["scale"]
		var basis := Basis(Vector3.UP, float(e["yaw"])).scaled(Vector3(s, s, s))
		var origin: Vector3 = e["origin"]
		node.transform = Transform3D(basis, origin)
		nodes.append(node)
		node_variant.append(e["vid"])

	# Materials are per UNIQUE resource (one region per VRAM upload), concatenated in
	# first-seen order so materials[si.y] lands in the correct variant's region. Resources
	# were all validated above, so this should not fail; belt-and-suspenders, if it does we
	# free the just-spawned nodes to preserve the all-or-nothing guarantee.
	if not RelightPass.set_materials_multi(ordered_resources):
		for n in nodes:
			parent.remove_child(n)
			n.free()
		return _err("%s: set_materials_multi rejected the resource list" % json_path)

	return {
		"ok": true,
		"error": "",
		"nodes": nodes,
		"ordered_resources": ordered_resources,
		"node_variant": node_variant,
	}


# ─── the ONE Blender(Z-up, −Y fwd) → Godot(Y-up, −Z fwd) conversion ─────────────────
# Full derivation + the det(M)=+1 / yaw-sign argument is in the FRAME block of the file
# header. Public (not underscore-private) so the headless gate can assert them directly.
# Applied ONLY from load_carpet's validation pass, ONLY when frame=="blender_zup".

# p_godot = M · p_blender with M = [[−1,0,0],[0,0,1],[0,1,0]] (det +1, 180° about (0,1,1)).
static func blender_to_godot_pos(p: Vector3) -> Vector3:
	return Vector3(-p.x, p.z, p.y)


# A Blender yaw (about +Z_b) IS the Godot yaw (about +Y_g): conjugation by the proper
# rotation M carries the axis (+Z_b → +Y_g) and preserves the angle, so the sign is +1.
# This identity function is the conversion — kept named and called (rather than dropped)
# so the site is explicit, greppable, and mutation-testable.
static func blender_yaw_to_godot(yaw: float) -> float:
	return yaw


# Returns `v` as a float iff it is a JSON NUMBER (int/float); null otherwise. Rejects
# strings/bools/arrays/objects/null so raw float() never throws (array/object) or silently
# coerces ("foo"->0.0, true->1.0). TYPE_BOOL is deliberately NOT in the allow-list.
static func _as_number(v) -> Variant:
	if typeof(v) != TYPE_FLOAT and typeof(v) != TYPE_INT:
		return null
	return float(v)


# Returns a Vector3 iff `v` is a 3-element array whose every element is a finite JSON
# NUMBER. Rejects strings/bools/null (float("foo")==0.0 would otherwise silently coerce a
# non-numeric pos to the origin). Returns null on any violation.
static func _to_vec3(v) -> Variant:
	if not (v is Array) or (v as Array).size() != 3:
		return null
	var a: Array = v
	var comp := PackedFloat32Array()
	comp.resize(3)
	for i in 3:
		var n = _as_number(a[i])
		if n == null or not is_finite(float(n)):
			return null
		comp[i] = float(n)
		# T63/A5-03: finite as float64 is not enough — 1e39 stores as inf in float32 (Vector3/GPU
		# precision). Check the value AFTER the float32 cast (same idea as the env-SH guard).
		if not is_finite(comp[i]):
			return null
	return Vector3(comp[0], comp[1], comp[2])


static func _err(msg: String) -> Dictionary:
	push_error("[carpet] %s" % msg)
	return {"ok": false, "error": msg, "nodes": [], "ordered_resources": [], "node_variant": []}


# ─── resync_materials (M4 task 4 — 4a-e) ───────────────────────────────────────────
# Incremental material re-bind for an EDITED carpet. Walks `carpet_parent`'s children
# in TREE order, collects the first-seen unique GaussianSplatNode resources (the SAME
# order the GDGS GaussianSceneRegistry builds its global si.y index in), and re-calls
# RelightPass.set_materials_multi with that ordered list. This is the cheap path that
# KILLS the per-stroke teardown hitch: most edits (add/remove an instance of an
# already-placed variant) leave the unique set + order unchanged, in which case this
# is a NO-OP (set_materials_multi is skipped, _material_version does not bump).
#
# Behaviour vs. the task spec (4a-e):
#   - add an instance of an ALREADY-PLACED variant → unique set unchanged → no
#     material work, just the caller's add_child + transform. Returns true.
#   - add a NEW variant → its resource appends at the END of the ordered list →
#     existing si.y don't shift → ONE set_materials_multi call. Returns true.
#   - erase the LAST instance of a variant → re-walk, drop it from the ordered
#     uniques, ONE set_materials_multi call (no node respawn). Returns true.
#   - erase ALL instances → ordered list empties → set_materials_multi([]) clears
#     the material buffer. Returns true.
#   - Full node teardown stays the caller's job for "Regenerate from scratch" — this
#     touches materials ONLY, never nodes.
#
# OWNERSHIP PRECONDITION (same as load_carpet): `carpet_parent` MUST own every
# registered GaussianSplatNode. A foreign splat node registered before this carpet
# prepends a unique-resource entry to the registry's first-seen order that this walk
# will miss → every si.y shifts → the scene mis-shades. D9 (mixed-scene material
# offsets) is explicitly OUT OF SCOPE here; this is single-carpet only.
#
# Returns false ONLY on a set_materials_multi rejection (a resource with bad
# attr/count); in that case RelightPass state is unchanged (fail-closed) and the
# caller's nodes are LEFT IN PLACE (this does not free them — full teardown is the
# "Regenerate" path).
static func resync_materials(carpet_parent: Node) -> bool:
	if carpet_parent == null:
		push_error("[carpet] resync_materials: parent is null")
		return false

	# Tree-order walk collecting first-seen unique resources. Mirrors load_carpet's
	# spawn-pass unique tracking (instance_id() == object identity) so the ordered
	# list lands in the SAME order the registry built si.y in.
	var ordered: Array = []
	var ordered_ids: Array = []
	var seen: Dictionary = {}
	for n in carpet_parent.get_children():
		if not (n is GaussianSplatNode):
			continue
		# Skip a node already queue_free()'d: it lingers in get_children() until frame-end,
		# but its resource must NOT enter the ordered unique set. A future deferred
		# Nudge/Delete doing queue_free(); resync_materials() in one frame would otherwise
		# bind a stale material buffer and mis-shade for >=1 frame.
		if n.is_queued_for_deletion():
			continue
		var g = (n as GaussianSplatNode).gaussian
		if g == null:
			continue
		var rid: int = g.get_instance_id()
		if seen.has(rid):
			continue
		seen[rid] = true
		ordered.append(g)
		ordered_ids.append(rid)

	# Skip if the unique set AND order is unchanged since the last resync for THIS
	# parent. This is the "no material work" path: add/remove an instance of an
	# already-placed variant → the unique set is identical → set_materials_multi is
	# NOT called → _material_version / _material_count are unchanged.
	var key: int = carpet_parent.get_instance_id()
	var prev_ids: Array = _resync_state.get(key, [])

	# An EMPTY carpet MUST clear the material buffer. The no-op short-circuit below is
	# only valid for a NON-empty unchanged set: load_carpet binds materials directly
	# WITHOUT priming _resync_state, so a parent whose nodes were all removed AFTER a
	# load (or right after forget_resync) has prev_ids == [] while materials are STILL
	# bound — the naive `[] == []` short-circuit would skip the clear and leave stale
	# materials referencing freed resources. Always clear on empty (set_materials_multi([])
	# is idempotent — re-calling an already-empty buffer just re-bumps the version).
	if ordered.is_empty():
		if not RelightPass.set_materials_multi(ordered):
			return false
		_resync_state[key] = ordered_ids
		return true

	# Non-empty no-op: the unique set AND order is unchanged since the last resync for
	# THIS parent → skip set_materials_multi entirely (add/remove an instance of an
	# already-placed variant). This is the "no material work" path.
	if _ids_equal(prev_ids, ordered_ids):
		return true

	# set_materials_multi is fail-closed: returns false + mutates nothing if any
	# resource has a bad attr/count. On success, persist the new ordered IDs so the
	# next no-op resync skips (and so a foreign parent doesn't get this parent's
	# cached order). On REJECTION do NOT persist — a later no-op resync must not skip
	# a change that was never applied.
	if not RelightPass.set_materials_multi(ordered):
		return false
	_resync_state[key] = ordered_ids
	return true


# Drop the per-parent resync cache. Call after a FULL teardown (free the parent) so the
# static map doesn't keep stale keys. NB: NOT strictly harmless to skip — Godot recycles
# instance_ids, so if a freed parent's id is reused by a new parent whose ordered-resource
# set happens to match the stale entry, the no-op short-circuit would skip a needed rebind
# (theoretical — not reproduced in practice; requires the freed parent's RelightGaussianResource
# objects to stay alive AND the new parent to reference exactly them — but call this on
# teardown to close that window). Keyed by instance_id (NOT a weakref) for O(1) lookup.
static func forget_resync(carpet_parent: Node) -> void:
	if carpet_parent == null:
		return
	_resync_state.erase(carpet_parent.get_instance_id())


# Array-of-int identity compare (resource instance_ids). Returns true iff same length
# and same elements in the same order.
static func _ids_equal(a: Array, b: Array) -> bool:
	if a.size() != b.size():
		return false
	for i in a.size():
		if int(a[i]) != int(b[i]):
			return false
	return true
