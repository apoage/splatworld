extends SceneTree
# M4 carpet data gate (headless). Proves the material-concat coupling of CarpetLoader +
# RelightPass.set_materials_multi at the DATA level (no GPU needed), and covers the
# fail-closed / atomicity paths.
#
# Runs FAST on self-generated tiny synthetic .vply fixtures (seconds), then repeats
# the happy-path coupling on the two real hero assets when present (skipped cleanly if the
# gitignored gs_assets are absent — the synthetic + failure coverage still runs and gates).
#
# Coupling assertions (synthetic AND hero when present):
#   1. VRAM dedup: unique upload points (point_data_byte/240) == Σ point_count over the
#      2 UNIQUE resources (one upload per resource, NOT per instance).
#   2. concat material size == Σ attr_data_byte over unique resources == unique_pts * 48;
#      _material_count == unique_pts.
#   3. total rendered points (get_point_count) == Σ point_count over INSTANCES.
#   4. every instance node LOCAL basis == its intended yaw+uniform-scale basis (D3:
#      transform set after add_child; not identity, not the GDGS -PI Z flip). LOCAL, not
#      global: a bare SceneTree._initialize() node reports is_inside_tree()==false so
#      global_transform is unusable here.
#   5. per-variant offset alignment (THE point): a splat known to belong to variant B has
#      si.y in B's concatenated material region, and materials[si.y] byte-equals variant
#      B's own material for that local index -> materials[si.y] resolves to the right
#      variant WITHOUT a GPU.
#
# Failure / atomicity assertions (synthetic):
#   (a) a bad instance mid-list -> ok:false, parent.get_child_count()==0, and RelightPass
#       _material_count UNCHANGED from before the call (all-or-nothing, no orphan nodes,
#       no stale material buffer).
#   (b) non-numeric pos (["foo",...]) rejected (not silently coerced to origin).
#   (c) non-finite yaw (1e999 -> inf) rejected.
#   (d) set_materials_multi([res, null]) returns false and mutates nothing; a valid
#       single-element array is byte-identical to set_materials (regression).
#
# FRAME assertions (task 6 — the ONE blender_zup→godot conversion; see the FRAME block
# in carpet_loader.gd for the derivation):
#   (e) frame math: the conversion helpers match a HARDCODED mapping table (+X_b→−X_g,
#       +Z_b→+Y_g, −Y_b→−Z_g), det(M)==+1 (a proper rotation — relight.glsl's rotation-only
#       mat3(model) normal transform requires it), and the yaw sign is checked against an
#       INDEPENDENT direction argument (rotate a known local direction in the Blender
#       frame, convert it, compare with the Godot yaw basis applied to the converted local
#       direction) so flipping the yaw sign turns this RED.
#   (f) a frame=="blender_zup" carpet lands at hardcoded expected GODOT positions/bases
#       (literals, not recomputed via the helper under test).
#   (g) REGRESSION: the same numbers with frame=="godot" are loaded UNCONVERTED
#       (positions verbatim, yaw basis unchanged) — an unconditional conversion goes RED.
#   (h) an unknown frame string is still rejected loudly and atomically.
#   (i) OPTIONAL, env-driven: `CARPET_SMOKE_EMITTED_JSON` points at a carpet emitted by
#       blender/splat_carpet_export.py -> it must load, be tagged blender_zup, and land
#       where the conversion says. `CARPET_SMOKE_EXPECT_GODOT_POS="x,y,z"` (optional) is
#       an EXTERNALLY computed expected world position for instance 0 — this is the
#       double-conversion catcher: if the producer pre-converted, the loader's second
#       conversion moves the instance away from that independent ground truth. Both are
#       set by precompute/tests/test_blender_carpet_export.py; unset -> printed SKIP.
#
#   ~/godot/godot --path godot --headless --script res://relight/tools/carpet_smoke.gd

const CarpetLoader = preload("res://relight/carpet_loader.gd")
const RelightPass = preload("res://relight/relight_pass.gd")
const RelightPlyLoader = preload("res://relight/relight_ply_loader.gd")
const GaussianSceneRegistry = preload("res://addons/gdgs/runtime/render/gaussian_scene_registry.gd")

const HERO_A := "res://gs_assets/pxl_144634.vply"
const HERO_B := "res://gs_assets/pxl_131945.vply"

# ---- per-RUN scratch fixtures (concurrency) ---------------------------------
# `user://` is ONE directory shared by every Godot process on the machine, and this gate is
# launched two ways (by hand and by precompute/tests/test_blender_carpet_export.py). With
# fixed fixture names, two concurrent runs overwrite each other's fixtures/JSON mid-parse —
# reproduced as a RED run with "Parse JSON failed" / "not a JSON object". Suffixing every
# scratch path with the PID makes collision structurally impossible; `_scratch` records them
# so the run cleans up after itself instead of accumulating files.
var _pid: int = OS.get_process_id()
var _scratch: Array[String] = []
var TINY_A: String = "user://carpet_smoke_%d_tiny_a.vply" % _pid
var TINY_B: String = "user://carpet_smoke_%d_tiny_b.vply" % _pid
const BYTES_PER_SPLAT := 240
const MATERIAL_BYTES := 64            # 4 x vec4 (schema v2: albedo_rough, normal_trans, pos_label, emission)

# Fixed instance transforms authored by every happy-path (A, B, A order). Non-identity so
# the D3 check is meaningful.
const INST_YAW := [0.3, 1.1, -0.7]
const INST_SCALE := [1.2, 0.8, 1.5]
const TINY_NA := 5
const TINY_NB := 4

# ---- frame-gate fixtures (task 6) -------------------------------------------
# Blender-frame TRS authored into a frame=="blender_zup" carpet, and the GODOT-frame
# positions it MUST land at. The expectations are LITERALS derived by hand from
# M = [[−1,0,0],[0,0,1],[0,1,0]] (p_godot = (−x_b, z_b, y_b)) — deliberately NOT recomputed
# with CarpetLoader.blender_to_godot_pos, so this table is an independent check of it.
const BZ_POS := [Vector3(1.0, 2.0, 3.0), Vector3(-4.0, 0.5, 0.0), Vector3(0.0, -2.0, 1.5)]
const BZ_POS_GODOT := [Vector3(-1.0, 3.0, 2.0), Vector3(4.0, 0.0, 0.5), Vector3(0.0, 1.5, -2.0)]
const BZ_YAW := [0.7, -1.9, 0.4]        # all sin(yaw) != 0 so a flipped sign is detectable
const BZ_SCALE := [1.0, 0.8, 1.25]


func _initialize() -> void:
	var problems: Array[String] = []

	# --- tiny synthetic fixtures (distinct albedo so A/B materials differ) ---
	_write_tiny_relightply(TINY_A, TINY_NA, 0.20)
	_write_tiny_relightply(TINY_B, TINY_NB, 0.70)

	# 1) fast synthetic happy-path coupling (proves the coupling with no gitignored assets)
	_run_coupling(problems, "synthetic", TINY_A, TINY_B)

	# 2) failure / atomicity paths (fast, synthetic)
	_test_atomic_partial(problems)
	_test_bad_pos(problems)
	_test_bad_yaw(problems)
	_test_float32_overflow(problems)    # T63/A5-03: finite-as-float64 but inf/0 as float32
	_test_yaw_float32_overflow(problems) # T63-rework-1 MAJ-1: yaw 1e39 -> float32 inf -> NaN basis
	_test_bad_yaw_scale_types(problems)
	_test_missing_yaw_scale(problems)   # item 2: REQUIRED, never defaulted
	_test_duplicate_variant_ids(problems)  # item 2: refused, not last-write-wins
	_test_empty_instances(problems)     # item 2: loadable, but it LOGS + clears materials
	_test_null_material(problems)
	_test_wrong_typed_header(problems)  # item A: String()->str() crash hazard (schema/frame/variant)
	_test_wrong_typed_identity(problems)  # MINOR-2: type guard on id/variant (str() divergence)

	# 3) frame gates (task 6): the ONE blender_zup→godot conversion + the godot regression
	_test_frame_math(problems)
	_test_blender_frame_load(problems)
	_test_frame_godot_unchanged(problems)
	_test_unknown_frame(problems)
	_test_emitted_carpet(problems)

	# 4) real-scale hero happy-path (skipped cleanly if gitignored assets absent)
	if FileAccess.file_exists(HERO_A) and FileAccess.file_exists(HERO_B):
		print("[carpet-smoke] hero assets present -> running real-scale coupling")
		_run_coupling(problems, "hero", HERO_A, HERO_B)
	else:
		print("[carpet-smoke] hero assets absent -> hero coupling SKIPPED (synthetic + failure paths still gate)")

	if not problems.is_empty():
		for p in problems:
			push_error("[carpet-smoke] FAIL: %s" % p)
	_finish(problems.is_empty())


# ---- happy-path coupling (shared by synthetic + hero) ------------------------
func _run_coupling(problems: Array[String], tag: String, path_a: String, path_b: String) -> void:
	# instances.json: A, B, A -> first-seen unique order [A, B]; A shares data across 2 nodes.
	var doc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"region": {"min": [-4, -4], "max": [4, 4], "ground_y": 0.0},
		"variants": [
			{"id": "a", "path": path_a},
			{"id": "b", "path": path_b},
		],
		"instances": [
			{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": INST_YAW[0], "scale": INST_SCALE[0], "seed": 1},
			{"variant": "b", "pos": [2.0, 0.0, 0.0], "yaw": INST_YAW[1], "scale": INST_SCALE[1], "seed": 2},
			{"variant": "a", "pos": [-2.0, 0.0, 1.0], "yaw": INST_YAW[2], "scale": INST_SCALE[2], "seed": 3},
		],
	}
	var json_path := _scratch_json("%s.json" % tag)
	if not _write_json(json_path, JSON.stringify(doc)):
		problems.append("[%s] cannot write %s" % [tag, json_path])
		return

	var parent := Node3D.new()
	root.add_child(parent)

	var result := CarpetLoader.load_carpet(json_path, parent)
	if not result.get("ok", false):
		problems.append("[%s] load_carpet failed: %s" % [tag, result.get("error", "?")])
		parent.free()
		return

	var nodes: Array = result["nodes"]
	var ordered: Array = result["ordered_resources"]
	var node_variant: Array = result["node_variant"]

	var registry: GaussianSceneRegistry = GaussianSceneRegistry.new()
	for n in nodes:
		registry.register_splat_node(n)

	if ordered.size() != 2:
		problems.append("[%s] ordered_resources size=%d (want 2)" % [tag, ordered.size()])
		parent.free()
		return
	var res_a = ordered[0]
	var res_b = ordered[1]
	var count_a: int = int(res_a.point_count)
	var count_b: int = int(res_b.point_count)
	var unique_pts := count_a + count_b
	var instance_pts := 2 * count_a + count_b

	print("[carpet-smoke][%s] count_a=%d count_b=%d unique_pts=%d instance_pts=%d nodes=%d" % [
		tag, count_a, count_b, unique_pts, instance_pts, nodes.size()])

	# assert 1: VRAM dedup
	var upload_pts: int = registry.get_point_data_byte().size() / BYTES_PER_SPLAT
	if upload_pts != unique_pts:
		problems.append("[%s] VRAM upload_pts=%d != unique_pts=%d (dedup broken)" % [tag, upload_pts, unique_pts])

	# assert 2: concat material size / count
	var concat_size: int = RelightPass._material_bytes.size()
	var sum_attr: int = res_a.attr_data_byte.size() + res_b.attr_data_byte.size()
	print("[carpet-smoke][%s] upload_pts=%d concat_material=%d sum_attr=%d material_count=%d" % [
		tag, upload_pts, concat_size, sum_attr, RelightPass._material_count])
	if concat_size != sum_attr:
		problems.append("[%s] concat material %d != Σ attr_data_byte %d" % [tag, concat_size, sum_attr])
	if concat_size != unique_pts * MATERIAL_BYTES:
		problems.append("[%s] concat material %d != unique_pts*%d %d" % [tag, concat_size, MATERIAL_BYTES, unique_pts * MATERIAL_BYTES])
	if RelightPass._material_count != unique_pts:
		problems.append("[%s] _material_count %d != unique_pts %d" % [tag, RelightPass._material_count, unique_pts])

	# assert 3: total rendered points == Σ over instances
	var rendered: int = registry.get_point_count()
	if rendered != instance_pts:
		problems.append("[%s] rendered_pts=%d != Σ instances %d" % [tag, rendered, instance_pts])

	# assert 4: local basis == intended yaw+scale (D3); not identity, not the GDGS flip
	var flip := GaussianSplatNode.get_model_orientation_correction().basis
	for i in nodes.size():
		var b: Basis = (nodes[i] as Node3D).transform.basis
		if b.is_equal_approx(Basis.IDENTITY):
			problems.append("[%s] node %d (variant %s) basis == identity (D3 violated)" % [tag, i, node_variant[i]])
		if b.is_equal_approx(flip):
			problems.append("[%s] node %d (variant %s) basis == GDGS -PI Z flip (D3 flip NOT suppressed)" % [tag, i, node_variant[i]])
		var want := Basis(Vector3.UP, float(INST_YAW[i])).scaled(Vector3.ONE * float(INST_SCALE[i]))
		if not b.is_equal_approx(want):
			problems.append("[%s] node %d (variant %s) basis != intended yaw/scale" % [tag, i, node_variant[i]])

	# assert 5: per-variant offset alignment (the highest-value coupling proof)
	# instance_ids are int32 pairs [transform_idx, unique_data_idx] laid out per node in
	# spawn order: node0(A)=count_a pairs, node1(B)=count_b pairs, node2(A)=count_a pairs.
	# node1's (variant B) pairs begin at pair index count_a; resource_start_B == count_a.
	var ids: PackedInt32Array = registry.get_splat_instance_ids_byte().to_int32_array()
	if ids.size() != rendered * 2:
		problems.append("[%s] instance_ids pairs=%d != rendered*2=%d" % [tag, ids.size(), rendered * 2])
	else:
		var local_b: int = mini(10, count_b - 1)
		var pair_index := count_a + local_b
		var x_idx := ids[pair_index * 2]
		var y_idx := ids[pair_index * 2 + 1]
		var expect_y := count_a + local_b
		print("[carpet-smoke][%s] B-splat local=%d pair@%d -> x=%d y=%d (expect y=%d)" % [
			tag, local_b, pair_index, x_idx, y_idx, expect_y])
		if y_idx != expect_y:
			problems.append("[%s] variant-B splat si.y=%d != expected %d (offset mis-aligned)" % [tag, y_idx, expect_y])
		if y_idx < count_a or y_idx >= count_a + count_b:
			problems.append("[%s] variant-B splat si.y=%d outside B region [%d,%d)" % [tag, y_idx, count_a, count_a + count_b])
		var concat_slice: PackedByteArray = RelightPass._material_bytes.slice(y_idx * MATERIAL_BYTES, y_idx * MATERIAL_BYTES + MATERIAL_BYTES)
		var b_slice: PackedByteArray = res_b.attr_data_byte.slice(local_b * MATERIAL_BYTES, local_b * MATERIAL_BYTES + MATERIAL_BYTES)
		if concat_slice != b_slice:
			problems.append("[%s] materials[si.y=%d] != variant B material[local=%d] (WRONG variant would shade)" % [tag, y_idx, local_b])
		else:
			print("[carpet-smoke][%s] materials[si.y] byte-matches variant B's own material (coupling OK)" % tag)
		# node2 (variant A, 2nd instance) must reuse A's region -> first pair y == 0.
		var a2_pair := count_a + count_b
		if a2_pair * 2 + 1 < ids.size():
			var a2_y := ids[a2_pair * 2 + 1]
			if a2_y != 0:
				problems.append("[%s] variant-A 2nd instance si.y=%d != 0 (dedup region reuse broken)" % [tag, a2_y])
			else:
				print("[carpet-smoke][%s] variant-A 2nd instance reuses A region (si.y=0) OK" % tag)

	parent.free()


# ---- failure / atomicity paths ----------------------------------------------

# (a) a bad instance MID-LIST must abort with zero nodes parented and RelightPass state
# unchanged (all-or-nothing). Captures _material_count before (nonzero from the synthetic
# happy-path above) and asserts it is unchanged after the failed load.
func _test_atomic_partial(problems: Array[String]) -> void:
	var before_count := RelightPass._material_count
	var before_ver := RelightPass._material_version
	var doc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": "a", "path": TINY_A}, {"id": "b", "path": TINY_B}],
		"instances": [
			{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0},
			{"variant": "b", "pos": [1.0, 0.0, 0.0], "yaw": 0.0, "scale": -1.0}, # BAD scale, mid-list
			{"variant": "a", "pos": [2.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0},
		],
	}
	var json_path := _scratch_json("atomic.json")
	if not _write_json(json_path, JSON.stringify(doc)):
		problems.append("[atomic] cannot write json")
		return
	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(json_path, parent)
	if result.get("ok", true):
		problems.append("[atomic] load_carpet returned ok:true on a bad mid-list instance")
	if parent.get_child_count() != 0:
		problems.append("[atomic] %d orphan node(s) parented after failed load (must be 0)" % parent.get_child_count())
	if RelightPass._material_count != before_count:
		problems.append("[atomic] _material_count changed %d -> %d on failed load (not atomic)" % [before_count, RelightPass._material_count])
	if RelightPass._material_version != before_ver:
		problems.append("[atomic] _material_version bumped on failed load (RelightPass mutated)")
	if parent.get_child_count() == 0 and RelightPass._material_count == before_count:
		print("[carpet-smoke][atomic] failed mid-list load: 0 nodes parented, RelightPass unchanged (count=%d) OK" % before_count)
	parent.free()


# (b) non-numeric pos must be rejected, not coerced to origin.
func _test_bad_pos(problems: Array[String]) -> void:
	var doc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": "a", "path": TINY_A}],
		"instances": [{"variant": "a", "pos": ["foo", "bar", "baz"], "yaw": 0.0, "scale": 1.0}],
	}
	var json_path := _scratch_json("badpos.json")
	if not _write_json(json_path, JSON.stringify(doc)):
		problems.append("[badpos] cannot write json")
		return
	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(json_path, parent)
	if result.get("ok", true):
		problems.append("[badpos] non-numeric pos accepted (must be rejected)")
	elif parent.get_child_count() != 0:
		problems.append("[badpos] node parented despite rejection")
	else:
		print("[carpet-smoke][badpos] non-numeric pos rejected OK")
	parent.free()


# (c) non-finite yaw (raw JSON 1e999 -> inf) must be rejected.
func _test_bad_yaw(problems: Array[String]) -> void:
	# Hand-written JSON so yaw parses to inf (JSON.stringify can't emit inf).
	var raw := '{"schema":"splat_carpet 1","frame":"godot","variants":[{"id":"a","path":"%s"}],"instances":[{"variant":"a","pos":[0,0,0],"yaw":1e999,"scale":1.0}]}' % TINY_A
	var json_path := _scratch_json("badyaw.json")
	if not _write_json(json_path, raw):
		problems.append("[badyaw] cannot write json")
		return
	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(json_path, parent)
	if result.get("ok", true):
		problems.append("[badyaw] non-finite yaw accepted (must be rejected)")
	elif parent.get_child_count() != 0:
		problems.append("[badyaw] node parented despite rejection")
	else:
		print("[carpet-smoke][badyaw] non-finite yaw rejected OK")
	parent.free()


# T63/A5-03: pos 1e39 / scale 1e39 / scale 1e-50 / cubed-scale overflow are finite JSON numbers but
# not finite/non-degenerate as float32 -> refused ({ok:false}, nothing parented); 1e38 pos / 0.001 scale load.
func _test_float32_overflow(problems: Array[String]) -> void:
	var cases := [
		["pos1e39", "[1e39,0,0]", "1.0", "bad 'pos'"],
		["pos-1e39", "[0,-1e39,0]", "1.0", "bad 'pos'"],
		["scale1e39", "[0,0,0]", "1e39", "float32"],
		["scale1e-50", "[0,0,0]", "1e-50", "float32"],
		["scale1e-20", "[0,0,0]", "1e-20", "float32"],
		["scale1e13", "[0,0,0]", "1e13", "float32"],
	]
	for c in cases:
		var raw := '{"schema":"splat_carpet 1","frame":"godot","variants":[{"id":"a","path":"%s"}],"instances":[{"variant":"a","pos":%s,"yaw":0.0,"scale":%s}]}' % [TINY_A, c[1], c[2]]
		var json_path := _scratch_json("f32_%s.json" % c[0])
		if not _write_json(json_path, raw):
			problems.append("[f32:%s] cannot write json" % c[0])
			continue
		var parent := Node3D.new()
		root.add_child(parent)
		var result := CarpetLoader.load_carpet(json_path, parent)
		if result.get("ok", true):
			problems.append("[f32:%s] accepted (must be refused)" % c[0])
		elif not (c[3] in str(result.get("error", ""))):
			problems.append("[f32:%s] refused with wrong message: %s" % [c[0], result.get("error", "")])
		elif parent.get_child_count() != 0:
			problems.append("[f32:%s] node parented despite rejection" % c[0])
		parent.free()
	# controls: large-but-valid pos and ordinary small scale still load
	var ok_raw := '{"schema":"splat_carpet 1","frame":"godot","variants":[{"id":"a","path":"%s"}],"instances":[{"variant":"a","pos":[1e30,0,-1e30],"yaw":0.0,"scale":0.001}]}' % TINY_A
	var ok_path := _scratch_json("f32_ok.json")
	if _write_json(ok_path, ok_raw):
		var par := Node3D.new()
		root.add_child(par)
		var r := CarpetLoader.load_carpet(ok_path, par)
		if not r.get("ok", false) or par.get_child_count() != 1:
			problems.append("[f32:control] valid large-pos/small-scale carpet refused: %s" % r.get("error", ""))
		par.free()
	print("[carpet-smoke][f32] pos/scale float32 overflow/underflow refused, controls load")


# T63-rework-1 (R70 MAJ-1): yaw 1e39 / -1e39 is a finite JSON number but inf as float32, and Basis(UP, inf)
# is NaN. Refused in BOTH frames; ordinary yaws (incl. 1e30 control is NOT one: only |yaw| < float32 max) load.
func _test_yaw_float32_overflow(problems: Array[String]) -> void:
	for frame in ["godot", "blender_zup"]:
		for yw in ["1e39", "-1e39", "3.5e38"]:
			var raw := '{"schema":"splat_carpet 1","frame":"%s","variants":[{"id":"a","path":"%s"}],"instances":[{"variant":"a","pos":[0,0,0],"yaw":%s,"scale":1.0}]}' % [frame, TINY_A, yw]
			var tag := "yaw%s_%s" % [yw, frame]
			var json_path := _scratch_json("f32_%s.json" % tag)
			if not _write_json(json_path, raw):
				problems.append("[f32:%s] cannot write json" % tag)
				continue
			var parent := Node3D.new()
			root.add_child(parent)
			var result := CarpetLoader.load_carpet(json_path, parent)
			if result.get("ok", true):
				problems.append("[f32:%s] accepted (must be refused)" % tag)
			elif not ("'yaw'" in str(result.get("error", "")) and "float32" in str(result.get("error", ""))):
				problems.append("[f32:%s] refused with wrong message: %s" % [tag, result.get("error", "")])
			elif parent.get_child_count() != 0:
				problems.append("[f32:%s] node parented despite rejection" % tag)
			parent.free()
		# control: a large-but-finite float32 yaw loads with a finite transform
		var ok_raw := '{"schema":"splat_carpet 1","frame":"%s","variants":[{"id":"a","path":"%s"}],"instances":[{"variant":"a","pos":[0,0,0],"yaw":1e30,"scale":1.0},{"variant":"a","pos":[1,0,0],"yaw":-2.4,"scale":1.0}]}' % [frame, TINY_A]
		var ok_path := _scratch_json("f32_yawok_%s.json" % frame)
		if _write_json(ok_path, ok_raw):
			var par := Node3D.new()
			root.add_child(par)
			var r := CarpetLoader.load_carpet(ok_path, par)
			if not r.get("ok", false) or par.get_child_count() != 2:
				problems.append("[f32:yawctl_%s] valid yaw carpet refused: %s" % [frame, r.get("error", "")])
			else:
				for ch in par.get_children():
					if not (ch as Node3D).transform.is_finite():
						problems.append("[f32:yawctl_%s] non-finite transform" % frame)
			par.free()
	print("[carpet-smoke][f32] yaw float32 overflow refused in both frames, controls load")


# (c2) yaw/scale that are the WRONG TYPE (array / object / string / bool) must be REJECTED
# with a proper {ok:false} dict (never a raised script error -> null return), and the load
# must stay atomic (0 nodes parented, RelightPass unchanged) even for a bad MID-LIST value.
func _test_bad_yaw_scale_types(problems: Array[String]) -> void:
	# key, bad JSON value, label
	var cases := [
		["yaw", [1, 2, 3], "yaw-array"],
		["scale", [1, 2, 3], "scale-array"],
		["yaw", "foo", "yaw-string"],
		["scale", "1.5", "scale-string"],
	]
	for c in cases:
		var key: String = c[0]
		var bad = c[1]
		var label: String = c[2]
		var mid := {"variant": "a", "pos": [1.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0}
		mid[key] = bad
		var doc := {
			"schema": "splat_carpet 1",
			"frame": "godot",
			"variants": [{"id": "a", "path": TINY_A}],
			"instances": [
				{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0},
				mid,  # bad value, MID-LIST
				{"variant": "a", "pos": [2.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0},
			],
		}
		var json_path := _scratch_json("type_%s.json" % label)
		if not _write_json(json_path, JSON.stringify(doc)):
			problems.append("[%s] cannot write json" % label)
			continue
		var before_count := RelightPass._material_count
		var before_ver := RelightPass._material_version
		var parent := Node3D.new()
		root.add_child(parent)
		var result = CarpetLoader.load_carpet(json_path, parent)  # untyped: assert it's a real dict
		if typeof(result) != TYPE_DICTIONARY:
			problems.append("[%s] load_carpet did not return a Dictionary (raised instead of rejecting?)" % label)
		elif result.get("ok", true):
			problems.append("[%s] wrong-type %s accepted (must be rejected)" % [label, key])
		elif parent.get_child_count() != 0:
			problems.append("[%s] %d node(s) parented despite rejection (not atomic)" % [label, parent.get_child_count()])
		elif RelightPass._material_count != before_count or RelightPass._material_version != before_ver:
			problems.append("[%s] RelightPass mutated on rejected load (not atomic)" % label)
		else:
			print("[carpet-smoke][%s] wrong-type %s rejected cleanly, atomic OK" % [label, key])
		parent.free()


# (c3) A MISSING yaw / scale must be REFUSED, not defaulted (item 2). The loader used to
# read `inst.get("yaw", 0.0)` / `inst.get("scale", 1.0)`, so a hand-edited carpet that lost a
# key rendered a DIFFERENT layout with ok:true and no diagnostic — while BOTH producers
# refuse to emit such a doc. Non-vacuous in a way "ok is false" alone is not: the fixture
# instance carries yaw=2.1 / scale=1.7, so under the old defaulting behaviour the load
# SUCCEEDS and the node lands at yaw 0 / scale 1 — the assertions below then fail on the
# accept, and the values are printed so the silent-substitution is visible in the log.
func _test_missing_yaw_scale(problems: Array[String]) -> void:
	for missing in ["yaw", "scale"]:
		var inst := {"variant": "a", "pos": [1.0, 0.0, 2.0], "yaw": 2.1, "scale": 1.7}
		inst.erase(missing)
		var doc := {
			"schema": "splat_carpet 1",
			"frame": "godot",
			"variants": [{"id": "a", "path": TINY_A}],
			"instances": [inst],
		}
		var json_path := _scratch_json("missing_%s.json" % missing)
		if not _write_json(json_path, JSON.stringify(doc)):
			problems.append("[missing-%s] cannot write json" % missing)
			continue
		var before_count := RelightPass._material_count
		var before_ver := RelightPass._material_version
		var parent := Node3D.new()
		root.add_child(parent)
		var result := CarpetLoader.load_carpet(json_path, parent)
		if result.get("ok", true):
			problems.append(("[missing-%s] a doc with NO '%s' was ACCEPTED — the value was "
					+ "silently defaulted, so the carpet renders a layout the author never wrote")
					% [missing, missing])
		elif not String(result.get("error", "")).contains(missing):
			problems.append("[missing-%s] refusal does not name the missing key: %s" % [
					missing, result.get("error", "")])
		elif parent.get_child_count() != 0:
			problems.append("[missing-%s] %d node(s) parented despite rejection" % [
					missing, parent.get_child_count()])
		elif RelightPass._material_count != before_count or RelightPass._material_version != before_ver:
			problems.append("[missing-%s] RelightPass mutated on a rejected load" % missing)
		else:
			print("[carpet-smoke][missing-%s] absent '%s' refused (never defaulted), atomic OK" % [
					missing, missing])
		parent.free()


# (c4) DUPLICATE variant ids must be REFUSED (item 2). They used to resolve last-write-wins,
# so the doc loaded ok:true and rendered the WRONG variant's splats for that id. Non-vacuous
# by construction: the two entries point at fixtures with DIFFERENT point counts (TINY_NA vs
# TINY_NB), so if the refusal is removed the load succeeds and the node binds TINY_B's
# point_count under id 'a' — which the accept branch reports.
func _test_duplicate_variant_ids(problems: Array[String]) -> void:
	var doc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [
			{"id": "a", "path": TINY_A},
			{"id": "a", "path": TINY_B},        # SAME id, different splats
		],
		"instances": [{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0}],
	}
	var json_path := _scratch_json("dupvariant.json")
	if not _write_json(json_path, JSON.stringify(doc)):
		problems.append("[dupvariant] cannot write json")
		return
	var before_count := RelightPass._material_count
	var before_ver := RelightPass._material_version
	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(json_path, parent)
	if result.get("ok", true):
		var nodes: Array = result.get("nodes", [])
		var bound := -1
		if not nodes.is_empty() and (nodes[0] as GaussianSplatNode).gaussian != null:
			bound = int((nodes[0] as GaussianSplatNode).gaussian.point_count)
		problems.append(("[dupvariant] duplicate variant id ACCEPTED — id 'a' resolved to the "
				+ "LAST entry (bound point_count=%d, TINY_A has %d), so every instance of 'a' "
				+ "renders the wrong variant's splats") % [bound, TINY_NA])
	elif not String(result.get("error", "")).contains("duplicate"):
		problems.append("[dupvariant] refusal does not name the duplicate: %s" % result.get("error", ""))
	elif parent.get_child_count() != 0:
		problems.append("[dupvariant] %d node(s) parented despite rejection" % parent.get_child_count())
	elif RelightPass._material_count != before_count or RelightPass._material_version != before_ver:
		problems.append("[dupvariant] RelightPass mutated on a rejected load")
	else:
		print("[carpet-smoke][dupvariant] duplicate variant id refused (not last-write-wins), atomic OK")
	parent.free()


# (c5) `instances: []` stays LOADABLE (item 2 — it is a meaningful "clear the carpet" state)
# but it OVERWRITES the global material buffer with nothing, so the loader must LOG that.
# The behaviour is asserted here; the WARNING itself is asserted from pytest against this
# gate's stderr (test_blender_carpet_export::test_empty_carpet_load_LOGS_a_warning) because
# GDScript cannot observe its own push_warning.
func _test_empty_instances(problems: Array[String]) -> void:
	var doc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": "a", "path": TINY_A}],
		"instances": [],
	}
	var json_path := _scratch_json("emptyinstances.json")
	if not _write_json(json_path, JSON.stringify(doc)):
		problems.append("[empty] cannot write json")
		return
	# Bind SOMETHING first, so "the empty carpet cleared the buffer" is observable.
	var res_a: RelightGaussianResource = RelightPlyLoader.load(TINY_A)
	if res_a == null or not RelightPass.set_materials_multi([res_a]):
		problems.append("[empty] could not bind a baseline material buffer")
		return
	if RelightPass._material_count <= 0:
		problems.append("[empty] baseline material buffer is empty — the clear check would be vacuous")
		return
	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(json_path, parent)
	if not result.get("ok", false):
		problems.append("[empty] a zero-instance carpet was REJECTED (it must stay loadable): %s"
				% result.get("error", "?"))
	elif parent.get_child_count() != 0:
		problems.append("[empty] %d node(s) parented for a zero-instance carpet" % parent.get_child_count())
	elif RelightPass._material_count != 0:
		problems.append("[empty] zero-instance load left _material_count=%d (it binds an EMPTY "
				% RelightPass._material_count + "unique-resource list, so the buffer must clear)")
	else:
		print("[carpet-smoke][empty] zero-instance carpet loads ok:true, 0 nodes, material buffer cleared (warned) OK")
	parent.free()

	# ...and the warning must NOT fire for an empty-instances doc that is then REFUSED. The
	# warning states that loading CLEARED the global material buffer; when the load is
	# rejected (here by a duplicate variant id, which is checked AFTER `instances`) nothing was
	# cleared, so claiming it would be a false diagnostic pointing at an innocent doc. The
	# assertion is in pytest (same reason as above): no warning may name this path. Its
	# distinctive `emptyrefused` token is what pytest greps for.
	var refused_doc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": "a", "path": TINY_A}, {"id": "a", "path": TINY_B}],
		"instances": [],
	}
	var refused_path := _scratch_json("emptyrefused.json")
	if not _write_json(refused_path, JSON.stringify(refused_doc)):
		problems.append("[empty] cannot write the refused-doc json")
		return
	var rp := Node3D.new()
	root.add_child(rp)
	var refused := CarpetLoader.load_carpet(refused_path, rp)
	if refused.get("ok", true):
		problems.append("[empty] empty-instances + duplicate variant id was ACCEPTED")
	elif not String(refused.get("error", "")).contains("duplicate"):
		problems.append("[empty] refused for the wrong reason: %s" % refused.get("error", ""))
	else:
		print("[carpet-smoke][empty] empty-instances doc with a dup variant id is REFUSED (and must NOT warn about clearing) OK")
	rp.free()


# (d) set_materials_multi with a null element must return false and mutate nothing; a valid
# single-element array must be byte-identical to set_materials (regression safety).
func _test_null_material(problems: Array[String]) -> void:
	var res_a: RelightGaussianResource = RelightPlyLoader.load(TINY_A)
	if res_a == null:
		problems.append("[nullmat] could not load tiny fixture")
		return

	# Establish a known state, then attempt the null-bearing call.
	RelightPass.set_materials_multi([res_a])
	var before_bytes := RelightPass._material_bytes.size()
	var before_count := RelightPass._material_count
	var before_ver := RelightPass._material_version
	var ok := RelightPass.set_materials_multi([res_a, null])
	if ok:
		problems.append("[nullmat] set_materials_multi([res, null]) returned true (must reject)")
	if RelightPass._material_bytes.size() != before_bytes or RelightPass._material_count != before_count or RelightPass._material_version != before_ver:
		problems.append("[nullmat] set_materials_multi mutated state on a null element")
	else:
		print("[carpet-smoke][nullmat] null element rejected, state unchanged OK")

	# Regression: single-element multi == static set_materials, byte-for-byte.
	RelightPass.set_materials_multi([res_a])
	var multi_bytes := RelightPass._material_bytes
	var multi_count := RelightPass._material_count
	RelightPass.set_materials(res_a.attr_data_byte, res_a.point_count)
	if RelightPass._material_bytes != multi_bytes or RelightPass._material_count != multi_count:
		problems.append("[nullmat] single-element set_materials_multi != set_materials (regression)")
	else:
		print("[carpet-smoke][nullmat] single-element multi byte-identical to set_materials OK")
	RelightPass.clear_materials()


# (c6) A wrong-TYPED identity field (`"schema": {}`, `"frame": []`, a dict-valued instance
# variant) must be REFUSED with a clean {ok:false, error:"...names the field..."} dict — NOT
# crash the function and NOT silently str()-coerce. Two layers (see carpet_loader.gd's TYPE
# GUARD block):
#   1. TYPE GUARD (primary): each doc-controlled String field (schema/frame/id/path/variant) is
#      required to be a String; present-but-non-string is refused naming the field + bad type,
#      BEFORE any str() call. This closes the Python-vs-Godot str() divergence (Python str({})==
#      "{}" but Godot str({})=="{  }"; str(True)=="True" vs str(true)=="true"): neither validator
#      ever str()-coerces a non-string, so a hand-authored doc with a non-string id cannot be
#      accepted by Python validate_doc while refused by this loader.
#   2. str() (historical, now a no-op on a known String): `String({})` RAISES `Invalid call
#      'String' constructor` and ABORTS load_carpet (the process idles because quit() never
#      runs); `str()` safely stringifies. With the type guard above it only ever sees a String.
# This gate proves BOTH layers: at HEAD (String()) it script-errors and never reaches
# CARPET_SMOKE_RESULT PASS; with str() alone a dict-valued variant resolves to str({})=="{  }"
# which mismatches every declared id; with the type guard it is refused by TYPE naming 'variant'.
func _test_wrong_typed_header(problems: Array[String]) -> void:
	# schema as a DICT and frame as an ARRAY — the two header values a hand-authored doc might
	# carry non-string. Each must be refused, and the diagnostic must NAME the field.
	var cases := [
		{"key": "schema", "bad": {}, "label": "schema-dict"},
		{"key": "frame", "bad": [], "label": "frame-array"},
	]
	for c in cases:
		var key: String = c["key"]
		var bad = c["bad"]
		var label: String = c["label"]
		var doc := {
			"schema": "splat_carpet 1",
			"frame": "godot",
			"variants": [{"id": "a", "path": TINY_A}],
			"instances": [{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0}],
		}
		doc[key] = bad
		# Hand-written JSON so the bad value round-trips as its real JSON type (JSON.stringify
		# on a Dictionary would re-emit it fine too, but raw makes the type explicit).
		var json_path := _scratch_json("badtype_%s.json" % label)
		if not _write_json(json_path, JSON.stringify(doc)):
			problems.append("[%s] cannot write json" % label)
			continue
		var before_count := RelightPass._material_count
		var before_ver := RelightPass._material_version
		var parent := Node3D.new()
		root.add_child(parent)
		var result = CarpetLoader.load_carpet(json_path, parent)  # untyped: must be a real dict
		if typeof(result) != TYPE_DICTIONARY:
			problems.append("[%s] load_carpet did not return a Dictionary (String() crash? raised instead of rejecting?)" % label)
		elif result.get("ok", true):
			problems.append("[%s] wrong-typed %s accepted (must be rejected)" % [label, key])
		elif not String(result.get("error", "")).contains(key):
			problems.append("[%s] refusal does not name the field '%s': %s" % [label, key, result.get("error", "")])
		elif parent.get_child_count() != 0:
			problems.append("[%s] %d node(s) parented despite rejection (not atomic)" % [label, parent.get_child_count()])
		elif RelightPass._material_count != before_count or RelightPass._material_version != before_ver:
			problems.append("[%s] RelightPass mutated on rejected load (not atomic)" % label)
		else:
			print("[carpet-smoke][%s] wrong-typed %s rejected cleanly (names field), atomic OK" % [label, key])
		parent.free()

	# Downstream correctness: a dict-valued variant REFERENCE is refused by the TYPE GUARD
	# (instance 'variant' must be a string, got Dictionary) — NOT by str()-mismatch, because the
	# guard fires before coercion. Under the OLD str()-only path this resolved to str({})=="{  }"
	# (two spaces — Godot's dict stringification) which mismatched every declared id -> "unknown
	# variant". The type guard is strictly better: it names the actual fault (wrong TYPE, not
	# unknown id). Either way str() never turns a malformed doc into ok:true.
	var vdoc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": "a", "path": TINY_A}],
		"instances": [{"variant": {}, "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0}],
	}
	var vpath := _scratch_json("badvariant_dict.json")
	if not _write_json(vpath, JSON.stringify(vdoc)):
		problems.append("[badvariant-dict] cannot write json")
	else:
		var vp := Node3D.new()
		root.add_child(vp)
		var vres = CarpetLoader.load_carpet(vpath, vp)
		if typeof(vres) != TYPE_DICTIONARY:
			problems.append("[badvariant-dict] load_carpet did not return a Dictionary (String() crash?)")
		elif vres.get("ok", true):
			problems.append("[badvariant-dict] dict-valued variant reference ACCEPTED (must be refused)")
		elif not String(vres.get("error", "")).contains("variant"):
			problems.append("[badvariant-dict] refusal does not name 'variant': %s" % vres.get("error", ""))
		else:
			print("[carpet-smoke][badvariant-dict] dict-valued variant reference -> loud type refusal naming 'variant' OK")
		vp.free()


# (c7) TYPE GUARD on the variant ID and instance VARIANT — the mutation-proof pair. These are
# the cases the str()-divergence gap let through: a non-string id/variant whose Godot str()
# coercion MATCHES a declared variant id, so WITHOUT the type guard the doc loads ok:true while
# Python validate_doc (str()-coercing the same value differently) ALSO accepts it — green
# sidecar, unloadable carpet. With the type guard both are refused by TYPE before coercion.
#
# The proof uses bool (the cleanest DIVERGENT type: Godot str(true)=="true", Python
# str(True)=="True"). Two cases, each mutation-provable:
#   * variant id = true (bool), instance variant = "true" (string that matches Godot str(true)):
#       WITHOUT guard -> decl_id=str(true)="true", variant_path["true"]=path, instance "true"
#       matches -> ok:true (RED). WITH guard -> id refused by TYPE naming 'id'.
#   * variant id = "true" (string), instance variant = true (bool):
#       WITHOUT guard -> instance str(true)="true" matches declared "true" -> ok:true (RED).
#       WITH guard -> instance variant refused by TYPE naming 'variant'.
# Revert either type guard in carpet_loader.gd and the corresponding case here flips to ok:true.
func _test_wrong_typed_identity(problems: Array[String]) -> void:
	# Case 1: non-string (bool) variant ID — would coerce to "true" and match instance "true".
	var doc_id := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": true, "path": TINY_A}],
		"instances": [{"variant": "true", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0}],
	}
	_assert_type_refusal(problems, "id-bool", doc_id, "id", "badtype_idbool.json")

	# Case 2: non-string (bool) instance VARIANT — would coerce to "true" and match declared "true".
	var doc_iv := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": "true", "path": TINY_A}],
		"instances": [{"variant": true, "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0}],
	}
	_assert_type_refusal(problems, "instance-variant-bool", doc_iv, "variant", "badtype_ivbool.json")

	# Breadth: dict-typed id and null-typed instance variant (also divergent types; refused by
	# TYPE naming the field, not silently coerced).
	var doc_id_dict := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": {}, "path": TINY_A}],
		"instances": [{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0}],
	}
	_assert_type_refusal(problems, "id-dict", doc_id_dict, "id", "badtype_iddict.json")

	var doc_iv_null := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": "a", "path": TINY_A}],
		"instances": [{"variant": null, "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0}],
	}
	_assert_type_refusal(problems, "instance-variant-null", doc_iv_null, "variant", "badtype_ivnull.json")


# Shared helper for _test_wrong_typed_identity: writes `doc` to a PID-suffixed scratch JSON,
# loads it, asserts ok:false + the refusal names `field` + 0 nodes parented + RelightPass
# unchanged (atomic).
func _assert_type_refusal(problems: Array[String], label: String, doc: Dictionary,
		field: String, fname: String) -> void:
	var json_path := _scratch_json(fname)
	if not _write_json(json_path, JSON.stringify(doc)):
		problems.append("[%s] cannot write json" % label)
		return
	var before_count := RelightPass._material_count
	var before_ver := RelightPass._material_version
	var parent := Node3D.new()
	root.add_child(parent)
	var result = CarpetLoader.load_carpet(json_path, parent)
	if typeof(result) != TYPE_DICTIONARY:
		problems.append("[%s] load_carpet did not return a Dictionary (raised?)" % label)
	elif result.get("ok", true):
		problems.append(("[%s] non-string %s ACCEPTED — the type guard is missing, so a divergent "
				+ "str()-coercion let this through (Python validate_doc would also accept it)") % [label, field])
	elif not String(result.get("error", "")).contains(field):
		problems.append("[%s] refusal does not name '%s': %s" % [label, field, result.get("error", "")])
	elif parent.get_child_count() != 0:
		problems.append("[%s] %d node(s) parented despite rejection (not atomic)" % [label, parent.get_child_count()])
	elif RelightPass._material_count != before_count or RelightPass._material_version != before_ver:
		problems.append("[%s] RelightPass mutated on rejected load (not atomic)" % label)
	else:
		print("[carpet-smoke][%s] non-string %s refused by TYPE (names field), atomic OK" % [label, field])
	parent.free()


# ---- frame gates (task 6) ---------------------------------------------------
# Expected GODOT-frame world direction of a proxy's local +X_b axis under Blender yaw `t`
# and uniform scale `s`, derived WITHOUT the loader's helpers:
#   local +X_b --R_z(t)--> Blender world (cos t, sin t, 0) --M--> (−cos t, 0, sin t)
# The Godot local axis corresponding to +X_b is M(+X_b) = (−1,0,0), so the instance basis
# applied to (−1,0,0) must be s·(−cos t, 0, sin t). Flipping the yaw sign negates the Z
# component -> mismatch (that is what makes the yaw check non-vacuous).
func _expect_dir_x(t: float, s: float) -> Vector3:
	return Vector3(-cos(t), 0.0, sin(t)) * s


# Same for local +Y_b: Blender world (−sin t, cos t, 0) --M--> (sin t, 0, cos t); the Godot
# local axis corresponding to +Y_b is M(+Y_b) = (0,0,1).
func _expect_dir_y(t: float, s: float) -> Vector3:
	return Vector3(sin(t), 0.0, cos(t)) * s


# (e) the conversion itself: hardcoded axis table, det(M)==+1, independent yaw argument.
func _test_frame_math(problems: Array[String]) -> void:
	var cases := [
		[Vector3(1.0, 0.0, 0.0), Vector3(-1.0, 0.0, 0.0)],   # +X_b → −X_g (forced by det=+1)
		[Vector3(0.0, 1.0, 0.0), Vector3(0.0, 0.0, 1.0)],    # +Y_b → +Z_g (so −Y_b fwd → −Z_g fwd)
		[Vector3(0.0, 0.0, 1.0), Vector3(0.0, 1.0, 0.0)],    # +Z_b up → +Y_g up
		[Vector3(1.0, 2.0, 3.0), Vector3(-1.0, 3.0, 2.0)],
	]
	for c in cases:
		var src: Vector3 = c[0]
		var want: Vector3 = c[1]
		var got: Vector3 = CarpetLoader.blender_to_godot_pos(src)
		if not got.is_equal_approx(want):
			problems.append("[frame] blender_to_godot_pos%s = %s (want %s)" % [str(src), str(got), str(want)])

	# A REFLECTION here would break relight.glsl's rotation-only mat3(model) normal
	# transform, so the conversion must be a proper rotation.
	var m := Basis(CarpetLoader.blender_to_godot_pos(Vector3(1.0, 0.0, 0.0)),
			CarpetLoader.blender_to_godot_pos(Vector3(0.0, 1.0, 0.0)),
			CarpetLoader.blender_to_godot_pos(Vector3(0.0, 0.0, 1.0)))
	var det := m.determinant()
	if absf(det - 1.0) > 1e-5:
		problems.append("[frame] det(M)=%f != +1 (conversion is not a proper rotation)" % det)

	for tv in [0.7, -1.9, 2.5]:
		var t := float(tv)
		var b := Basis(Vector3.UP, CarpetLoader.blender_yaw_to_godot(t))
		var gx: Vector3 = b * Vector3(-1.0, 0.0, 0.0)
		var gy: Vector3 = b * Vector3(0.0, 0.0, 1.0)
		if not gx.is_equal_approx(_expect_dir_x(t, 1.0)):
			problems.append("[frame] yaw %.3f: local +X_b → %s (want %s) — yaw sign/axis wrong" % [
				t, str(gx), str(_expect_dir_x(t, 1.0))])
		if not gy.is_equal_approx(_expect_dir_y(t, 1.0)):
			problems.append("[frame] yaw %.3f: local +Y_b → %s (want %s) — yaw sign/axis wrong" % [
				t, str(gy), str(_expect_dir_y(t, 1.0))])
	print("[carpet-smoke][frame] axis table + det(M)=%.3f + yaw direction argument checked" % det)


# (f) a frame=="blender_zup" carpet must land at the hardcoded expected GODOT transforms.
func _test_blender_frame_load(problems: Array[String]) -> void:
	var result := _load_frame_doc("blender_zup", _scratch_json("blender.json"), problems)
	if result.is_empty():
		return
	var nodes: Array = result["nodes"]
	if (result["ordered_resources"] as Array).size() != 2:
		problems.append("[blender_zup] ordered_resources=%d (want 2)" % (result["ordered_resources"] as Array).size())
	for i in nodes.size():
		var n := nodes[i] as Node3D
		var want_pos: Vector3 = BZ_POS_GODOT[i]
		if not n.transform.origin.is_equal_approx(want_pos):
			problems.append("[blender_zup] node %d origin %s != expected %s (conversion wrong)" % [
				i, str(n.transform.origin), str(want_pos)])
		var t := float(BZ_YAW[i])
		var s := float(BZ_SCALE[i])
		var gx: Vector3 = n.transform.basis * Vector3(-1.0, 0.0, 0.0)
		var gy: Vector3 = n.transform.basis * Vector3(0.0, 0.0, 1.0)
		if not gx.is_equal_approx(_expect_dir_x(t, s)):
			problems.append("[blender_zup] node %d local +X_b → %s (want %s)" % [i, str(gx), str(_expect_dir_x(t, s))])
		if not gy.is_equal_approx(_expect_dir_y(t, s)):
			problems.append("[blender_zup] node %d local +Y_b → %s (want %s)" % [i, str(gy), str(_expect_dir_y(t, s))])
	print("[carpet-smoke][blender_zup] %d instances converted to expected Godot TRS OK" % nodes.size())
	(result["parent"] as Node).free()


# (g) REGRESSION: the SAME numbers tagged frame=="godot" must load UNCONVERTED. An
# unconditional conversion (or one keyed on the wrong branch) turns this RED.
func _test_frame_godot_unchanged(problems: Array[String]) -> void:
	var result := _load_frame_doc("godot", _scratch_json("frame_godot.json"), problems)
	if result.is_empty():
		return
	var nodes: Array = result["nodes"]
	for i in nodes.size():
		var n := nodes[i] as Node3D
		var want_pos: Vector3 = BZ_POS[i]
		if not n.transform.origin.is_equal_approx(want_pos):
			problems.append("[frame-godot] node %d origin %s != verbatim doc pos %s (a conversion leaked into frame=godot)" % [
				i, str(n.transform.origin), str(want_pos)])
		var t := float(BZ_YAW[i])
		var s := float(BZ_SCALE[i])
		# frame=godot: yaw is a Godot Y-yaw already, so local +X_g → s·(cos t, 0, −sin t).
		var want_x := Vector3(cos(t), 0.0, -sin(t)) * s
		var gx: Vector3 = n.transform.basis * Vector3(1.0, 0.0, 0.0)
		if not gx.is_equal_approx(want_x):
			problems.append("[frame-godot] node %d local +X → %s (want %s)" % [i, str(gx), str(want_x)])
	print("[carpet-smoke][frame-godot] same TRS with frame=godot loaded UNCONVERTED OK")
	(result["parent"] as Node).free()


# (h) an unknown frame string must still be rejected loudly + atomically.
func _test_unknown_frame(problems: Array[String]) -> void:
	var doc := {
		"schema": "splat_carpet 1",
		"frame": "blender_yup",             # plausible-looking, still unknown
		"variants": [{"id": "a", "path": TINY_A}],
		"instances": [{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0}],
	}
	var json_path := _scratch_json("badframe.json")
	if not _write_json(json_path, JSON.stringify(doc)):
		problems.append("[badframe] cannot write json")
		return
	var before_count := RelightPass._material_count
	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(json_path, parent)
	if result.get("ok", true):
		problems.append("[badframe] unknown frame accepted (must be rejected)")
	elif parent.get_child_count() != 0 or RelightPass._material_count != before_count:
		problems.append("[badframe] state mutated on a rejected unknown frame")
	else:
		print("[carpet-smoke][badframe] unknown frame rejected cleanly OK")
	parent.free()


# Builds the BZ_* fixture carpet under `frame` and loads it. Returns the load result plus
# the parent (caller frees) or {} if the load/write failed (problem already appended).
func _load_frame_doc(frame: String, json_path: String, problems: Array[String]) -> Dictionary:
	var insts: Array = []
	var vids := ["a", "b", "a"]
	for i in BZ_POS.size():
		var p: Vector3 = BZ_POS[i]
		insts.append({"variant": vids[i], "pos": [p.x, p.y, p.z],
				"yaw": BZ_YAW[i], "scale": BZ_SCALE[i], "seed": i})
	var doc := {
		"schema": "splat_carpet 1",
		"frame": frame,
		"region": {"min": [-4, -4], "max": [4, 4], "ground_y": 0.0},
		"variants": [{"id": "a", "path": TINY_A}, {"id": "b", "path": TINY_B}],
		"instances": insts,
	}
	if not _write_json(json_path, JSON.stringify(doc)):
		problems.append("[%s] cannot write %s" % [frame, json_path])
		return {}
	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(json_path, parent)
	if not result.get("ok", false):
		problems.append("[%s] load_carpet failed: %s" % [frame, result.get("error", "?")])
		parent.free()
		return {}
	var nodes: Array = result["nodes"]
	if nodes.size() != BZ_POS.size():
		problems.append("[%s] %d nodes (want %d)" % [frame, nodes.size(), BZ_POS.size()])
		parent.free()
		return {}
	result["parent"] = parent
	return result


# (i) OPTIONAL: a carpet emitted by blender/splat_carpet_export.py must load and land where
# the conversion says. CARPET_SMOKE_EXPECT_GODOT_POS carries an EXTERNALLY computed world
# position for instance 0 — the double-conversion catcher (a producer that pre-converted
# would be converted a second time here and miss it).
func _test_emitted_carpet(problems: Array[String]) -> void:
	var path := OS.get_environment("CARPET_SMOKE_EMITTED_JSON")
	if path.is_empty():
		print("[carpet-smoke][emitted] CARPET_SMOKE_EMITTED_JSON unset -> emitted-carpet check SKIPPED")
		return
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		problems.append("[emitted] cannot open %s" % path)
		return
	var parsed = JSON.parse_string(f.get_as_text())
	f.close()
	if not (parsed is Dictionary):
		problems.append("[emitted] %s is not a JSON object" % path)
		return
	var doc: Dictionary = parsed
	if String(doc.get("schema", "")) != "splat_carpet 1":
		problems.append("[emitted] schema '%s' != 'splat_carpet 1'" % doc.get("schema", ""))
	if String(doc.get("frame", "")) != CarpetLoader.FRAME_BLENDER:
		problems.append("[emitted] frame '%s' != '%s' (the Blender producer must emit the Blender frame)" % [
			doc.get("frame", ""), CarpetLoader.FRAME_BLENDER])
	var insts: Array = doc.get("instances", [])

	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(path, parent)
	if not result.get("ok", false):
		problems.append("[emitted] load_carpet failed: %s" % result.get("error", "?"))
		parent.free()
		return
	var nodes: Array = result["nodes"]
	if nodes.size() != insts.size():
		problems.append("[emitted] %d nodes != %d instances" % [nodes.size(), insts.size()])
	for i in mini(nodes.size(), insts.size()):
		var inst: Dictionary = insts[i]
		var p: Array = inst["pos"]
		# Literal conversion (−x_b, z_b, y_b) — see carpet_loader's FRAME block.
		var want := Vector3(-float(p[0]), float(p[2]), float(p[1]))
		var got: Vector3 = (nodes[i] as Node3D).transform.origin
		if not got.is_equal_approx(want):
			problems.append("[emitted] node %d origin %s != converted doc pos %s" % [i, str(got), str(want)])
		var t := float(inst.get("yaw", 0.0))
		var s := float(inst.get("scale", 1.0))
		var gx: Vector3 = (nodes[i] as Node3D).transform.basis * Vector3(-1.0, 0.0, 0.0)
		if not gx.is_equal_approx(_expect_dir_x(t, s)):
			problems.append("[emitted] node %d local +X_b → %s (want %s)" % [i, str(gx), str(_expect_dir_x(t, s))])

	var expect := OS.get_environment("CARPET_SMOKE_EXPECT_GODOT_POS")
	if not expect.is_empty():
		var bits := expect.split(",")
		if bits.size() != 3:
			problems.append("[emitted] CARPET_SMOKE_EXPECT_GODOT_POS='%s' is not 'x,y,z'" % expect)
		elif nodes.is_empty():
			problems.append("[emitted] expected-position check requested but the carpet is empty")
		else:
			var want0 := Vector3(float(bits[0]), float(bits[1]), float(bits[2]))
			var got0: Vector3 = (nodes[0] as Node3D).transform.origin
			if (got0 - want0).length() > 1e-3:
				problems.append("[emitted] instance 0 landed at %s, external ground truth says %s (DOUBLE CONVERSION or wrong frame tag)" % [
					str(got0), str(want0)])
			else:
				print("[carpet-smoke][emitted] instance 0 at %s matches external ground truth (one conversion, not two) OK" % str(got0))
	print("[carpet-smoke][emitted] %s: %d instances loaded + converted OK" % [path, nodes.size()])
	parent.free()


# ---- helpers ----------------------------------------------------------------

# A per-RUN `user://` scratch path (see the _pid block at the top). Recorded for cleanup.
func _scratch_json(name: String) -> String:
	var p := "user://carpet_smoke_%d_%s" % [_pid, name]
	if not _scratch.has(p):
		_scratch.append(p)
	return p


func _write_json(path: String, text: String) -> bool:
	var wf := FileAccess.open(path, FileAccess.WRITE)
	if wf == null:
		return false
	wf.store_string(text)
	wf.close()
	return true


# Minimal valid `splat_relight_schema 1` binary_little_endian PLY: 19 float32 props + a
# uchar label per vertex. Values are finite and in-range; albedo_base separates variants.
func _write_tiny_relightply(path: String, n: int, albedo_base: float) -> void:
	var props := [
		"x", "y", "z",
		"scale_0", "scale_1", "scale_2",
		"rot_0", "rot_1", "rot_2", "rot_3",
		"opacity",
		"albedo_r", "albedo_g", "albedo_b",
		"nx", "ny", "nz",
		"rough", "trans",
	]
	var header := "ply\nformat binary_little_endian 1.0\ncomment splat_relight_schema 1\nelement vertex %d\n" % n
	for pn in props:
		header += "property float %s\n" % pn
	header += "property uchar label\nend_header\n"

	var body := StreamPeerBuffer.new()
	body.big_endian = false
	for i in n:
		body.put_float(i * 0.1)   # x
		body.put_float(0.0)       # y
		body.put_float(0.0)       # z
		body.put_float(-3.0)      # scale_0 (log; loader applies exp)
		body.put_float(-3.0)      # scale_1
		body.put_float(-3.0)      # scale_2
		body.put_float(1.0)       # rot_0 (w)
		body.put_float(0.0)       # rot_1 (x)
		body.put_float(0.0)       # rot_2 (y)
		body.put_float(0.0)       # rot_3 (z)
		body.put_float(0.0)       # opacity (logit; loader applies sigmoid -> 0.5)
		var alb := albedo_base + i * 0.01
		body.put_float(alb)       # albedo_r
		body.put_float(alb)       # albedo_g
		body.put_float(alb)       # albedo_b
		body.put_float(0.0)       # nx
		body.put_float(0.0)       # ny
		body.put_float(1.0)       # nz
		body.put_float(0.5)       # rough
		body.put_float(0.0)       # trans
		body.put_u8(1)            # label
	var f := FileAccess.open(path, FileAccess.WRITE)
	f.store_string(header)
	f.store_buffer(body.data_array)
	f.close()


func _finish(ok: bool) -> void:
	# Remove this run's PID-suffixed scratch files (they are per-run now, so leaving them
	# would accumulate one set per invocation). Failures are ignored — cleanup must never
	# change the verdict.
	for p in _scratch:
		DirAccess.remove_absolute(p)
	DirAccess.remove_absolute(TINY_A)
	DirAccess.remove_absolute(TINY_B)
	print("CARPET_SMOKE_RESULT %s" % ("PASS" if ok else "FAIL"))
	quit(0 if ok else 1)
