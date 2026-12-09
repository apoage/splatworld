extends SceneTree
# M4 task 4 — Splat Studio headless data gate. Exercises the deterministic placement
# CORE (scatter_core.gd), the op/stroke model, the embedded `studio` block save/load,
# CarpetLoader.resync_materials, and SplatStudio's headless construct (the ONLY UI
# assert). Prints `SPLAT_STUDIO_RESULT PASS/FAIL` and exits nonzero on failure.
#
# Scratch paths are `user://splat_studio_<pid>_*` (distinct from carpet_smoke_* /
# carpet_perf_*, and per-process — see the block below) and the sentinel is
# `SPLAT_STUDIO_RESULT` so this gate never clashes with the other
# harnesses. pytest is unaffected (this is Godot-only; suite count lives in CHANGELOG); carpet_smoke + carpet_perf stay
# PASS (their behavior is unchanged — resync_materials is additive, load_carpet is
# untouched).
#
#   ~/godot/godot --path godot --headless --script res://relight/tools/splat_studio_smoke.gd

const ScatterCore = preload("res://relight/scatter_core.gd")
const CarpetLoader = preload("res://relight/carpet_loader.gd")
const RelightPass = preload("res://relight/relight_pass.gd")
const RelightPlyLoader = preload("res://relight/relight_ply_loader.gd")
const GaussianSceneRegistry = preload("res://addons/gdgs/runtime/render/gaussian_scene_registry.gd")
const SplatStudio = preload("res://relight/splat_studio.gd")

# ---- per-RUN scratch fixtures (concurrency) ---------------------------------
# `user://` is ONE directory shared by every Godot process on the machine. Unlike
# `carpet_smoke.gd` / `carpet_perf.gd`, this harness has exactly ONE real launcher — the
# headless command documented above, run by hand.
# `precompute/tests/test_blender_carpet_export.py` never subprocesses this file; its
# structural gate (`_assert_every_user_path_is_per_process`) reads it as TEXT to check every
# `user://` literal carries the PID, it does not execute it. But ONE launcher run
# concurrently with itself collides on a fixed name exactly as two different launchers would
# — that is how the flakiness below was reproduced (concurrent by-hand runs), and it is also
# how `splat_studio.gd`'s own scratch autosave (PRODUCT code, not this harness — see
# `_rebuild`) was found to still be on a fixed name, surfacing here as spurious failures
# inside the very gates this file added.
#
# This harness had NONE of it, which was worse than an ordinary race: `_check_foreign_frame_
# fail_closed` PROVES its refusal by byte-comparing two saves through a `user://` file, so on
# a fixed name a concurrent clean run could hand the mutant its own bytes and the item-1
# mutation gate would go GREEN with the destroy live. A gate's own fixtures have to be
# per-process or the gate is not evidence. Every scratch path goes through `_scratch_json`
# (or the three fixture vars below); `_finish` removes this run's files so they do not
# accumulate one set per invocation.
var _pid: int = OS.get_process_id()
var _scratch: Array[String] = []
var TINY_A: String = "user://splat_studio_%d_tiny_a.vply" % _pid
var TINY_B: String = "user://splat_studio_%d_tiny_b.vply" % _pid
var TINY_C: String = "user://splat_studio_%d_tiny_c.vply" % _pid
const MATERIAL_BYTES := 64            # 4 x vec4 (schema v2: +emission)
const BYTES_PER_SPLAT := 240


func _initialize() -> void:
	var problems: Array[String] = []

	# Distinct-albedo tiny fixtures so A/B/C materials differ (variants are distinguishable
	# in the material byte stream as well as by id).
	_write_tiny_relightply(TINY_A, 5, 0.20)
	_write_tiny_relightply(TINY_B, 4, 0.55)
	_write_tiny_relightply(TINY_C, 3, 0.85)

	_check_determinism(problems)
	_check_stroke_replay(problems)
	_check_poisson(problems)
	_check_paint_poisson(problems)
	_check_region_trs(problems)
	_check_weighting(problems)
	_check_budget(problems)
	_check_round_trip(problems)
	_check_op_key_alias(problems)      # #2: nudge/delete resolve by 'id' AND 'target'
	await _check_resync(problems)      # async: awaits frames so aux-registry nodes are in-tree (#4b)
	_check_resync_queued_free(problems)  # #3: queue_free()'d node excluded from ordered set
	_check_undo(problems)
	_check_contract_tolerance(problems)
	_check_studio_constructs(problems)
	_check_protected_path(problems)   # BLOCKER 1: save_doc refuses SOURCE roots; _rebuild never writes _doc_path
	_check_hostile_json(problems)     # MAJOR 2: open_doc/apply_ops degrade, never SCRIPT-ERROR
	_check_finite_reject(problems)    # MAJOR 3: commit_* reject NaN/Inf (no bricked saves)
	_check_variant_guards(problems)   # MAJOR 4 + MINOR 5: missing path / dup id
	_check_resync_edges(problems)     # empty-resync clears; bad-resource resync fail-closed
	_check_budget_nan(problems)       # MINOR 6: budget(NaN point_count) -> 0, not INT_MIN
	_check_foreign_frame_fail_closed(problems)  # item 1: blender_zup / bad schema fail CLOSED
	_check_instances_only_fail_closed(problems)  # item 1: godot-frame instances-only too
	_check_drifted_studio_doc_loads_and_warns(problems)  # round-3: drift LOADS+warns, not refused
	_check_string_ctor_guard(problems)  # T1: non-string id/variant/tool/path fail CLOSED, no SCRIPT ERROR
	_check_numeric_ctor_guard(problems)  # T12: hostile weight/point_count dropped, never coerced, 0 SCRIPT ERROR
	_check_absent_instances_clears_session(problems)  # G2: absent `instances` still adopts (behavioral half; the WARNING half is pytest's)

	# Sanity: pytest is run by the orchestrator out-of-band; here we just confirm our
	# scratch + sentinel are distinct from the other harnesses (no clash).
	if "CARPET_SMOKE_RESULT" in "SPLAT_STUDIO_RESULT" or "CARPET_PERF_RESULT" in "SPLAT_STUDIO_RESULT":
		problems.append("sentinel clash: SPLAT_STUDIO_RESULT must differ from carpet sentinels")
	if TINY_A.findn("carpet_smoke") >= 0 or TINY_A.findn("carpet_perf") >= 0:
		problems.append("scratch path clash: %s must not collide with carpet harness paths" % TINY_A)

	if not problems.is_empty():
		for p in problems:
			push_error("[splat-studio] FAIL: %s" % p)
	_finish(problems.is_empty())


# ─── 1. Determinism ───────────────────────────────────────────────────────────────
func _check_determinism(problems: Array[String]) -> void:
	var n0 := problems.size()
	var ops: Array = [
		{"tool": "fill", "cfg": {
			"min": [-2.0, -2.0], "max": [2.0, 2.0], "ground_y": 0.0,
			"count": 12, "min_dist": 0.3,
			"variants": [{"id": "a", "weight": 1.0}, {"id": "b", "weight": 1.0}],
			"yaw": [0.0, 1.0], "scale": [0.8, 1.2]}},
		{"tool": "stamp", "pos": [1.5, 0.0, 1.5], "yaw": 0.4, "scale": 1.1, "variant": "a"},
	]
	var a := ScatterCore.apply_ops(ops, 42)
	var b := ScatterCore.apply_ops(ops, 42)
	if not _instances_equal(a, b):
		problems.append("[determinism] same seed+ops produced different instances")
	var c := ScatterCore.apply_ops(ops, 43)
	if _instances_equal(a, c):
		problems.append("[determinism] different seed produced identical instances (must differ)")
	if a.size() == 0:
		problems.append("[determinism] apply_ops produced 0 instances (cfg wrong?)")
	if problems.size() == n0:
		print("[splat-studio][determinism] %d instances, replay-stable + seed-sensitive OK" % a.size())


# ─── 2. Stroke replay (saved studio.strokes ⇒ byte-identical instances) ───────────
func _check_stroke_replay(problems: Array[String]) -> void:
	var ops: Array = [
		{"tool": "fill", "cfg": {
			"min": [0.0, 0.0], "max": [4.0, 4.0], "ground_y": 0.0,
			"count": 8, "min_dist": 0.2,
			"variants": [{"id": "a", "weight": 2.0}, {"id": "b", "weight": 1.0}],
			"yaw": [0.0, 0.5], "scale": [1.0, 1.0]}},
		{"tool": "stamp", "pos": [2.0, 0.0, 2.0], "yaw": 0.0, "scale": 1.0, "variant": "b"},
	]
	var variants := [{"id": "a", "path": TINY_A}, {"id": "b", "path": TINY_B}]
	var doc := ScatterCore.build_doc(variants, ops, 99)
	var path := _scratch_json("replay.json")
	if not ScatterCore.save_doc(doc, path):
		problems.append("[replay] save_doc failed")
		return
	var opened := ScatterCore.open_doc(path)
	if not bool(opened.get("ok", false)):
		problems.append("[replay] open_doc failed: %s" % opened.get("error", "?"))
		return
	if not bool(opened.get("integrity", false)):
		problems.append("[replay] integrity check failed (replayed != saved instances)")
		return
	# Cross-check: replayed instances match what apply_ops produces directly.
	var direct := ScatterCore.apply_ops(ops, 99)
	if not _instances_equal(direct, opened["replayed"]):
		problems.append("[replay] open_doc replayed != direct apply_ops")
	else:
		print("[splat-studio][replay] %d instances round-trip byte-identical OK" % direct.size())


# ─── 3. Poisson (min_dist>0 ⇒ every accepted pair ≥ min_dist; saturation reported) ─
func _check_poisson(problems: Array[String]) -> void:
	# Tight rect + aggressive count -> guaranteed saturation. min_dist>0 so the rejection
	# gate is active.
	var cfg := {
		"min": [0.0, 0.0], "max": [1.0, 1.0], "ground_y": 0.0,
		"count": 50, "min_dist": 0.4,
		"variants": [{"id": "a", "weight": 1.0}],
		"yaw": [0.0, 0.0], "scale": [1.0, 1.0],
	}
	var placed := ScatterCore.fill_region(cfg, ScatterCore.stroke_seed(123, 0), 0)
	if placed.is_empty():
		problems.append("[poisson] fill_region placed 0 (rejection loop never accepted)")
		return
	# (a) every accepted pair >= min_dist.
	var md := 0.4
	var md2 := md * md
	var min_found := INF
	for i in placed.size():
		for j in range(i + 1, placed.size()):
			var pi: Vector3 = placed[i]["pos"]
			var pj: Vector3 = placed[j]["pos"]
			var dxz := Vector2(pi.x - pj.x, pi.z - pj.z)
			min_found = minf(min_found, dxz.length_squared())
			if dxz.length_squared() < md2 - 1e-6:
				problems.append("[poisson] pair (%d,%d) closer than min_dist %.4f" % [i, j, md])
				return
	# (b) saturation: requested 50 in a 1x1 rect at min_dist=0.4 cannot fit (the rect
	# fits at most ~9 points on a 0.4 grid) -> n_placed < count.
	if placed.size() >= 50:
		problems.append("[poisson] saturation not reported: placed %d of %d (expected fewer)" % [placed.size(), 50])
	else:
		print("[splat-studio][poisson] placed %d of %d (saturated); min pair gap^2=%.4f vs md^2=%.4f OK" % [placed.size(), 50, min_found, md2])


# ─── 3b. Paint cross-dab Poisson (min_dist holds across the WHOLE stroke) ─────────
# The gate gap that let the cross-dab bug ship: check 3 asserts the min_dist floor on
# fill_region only. A paint stroke's dabs must share ONE neighbour grid, so every
# accepted pair across the whole stroke is >= min_dist — not just pairs within a dab.
# Repro from the follow-up: radius=1.0, path=[[0,0],[0.2,0]], min_dist=0.4, count=30,
# seed=3 — two heavily-overlapping dabs, so a per-dab hash leaves many too-close pairs.
func _check_paint_poisson(problems: Array[String]) -> void:
	var ops: Array = [
		{"tool": "paint", "radius": 1.0, "path": [[0.0, 0.0], [0.2, 0.0]], "cfg": {
			"count": 30, "min_dist": 0.4, "ground_y": 0.0,
			"variants": [{"id": "a", "weight": 1.0}],
			"yaw": [0.0, 0.0], "scale": [1.0, 1.0]}},
	]
	var placed := ScatterCore.apply_ops(ops, 3)
	if placed.is_empty():
		problems.append("[paint-poisson] multi-dab paint placed 0 (rejection loop never accepted)")
		return
	var md := 0.4
	var md2 := md * md
	var min_found := INF
	var close_pairs := 0
	for i in placed.size():
		for j in range(i + 1, placed.size()):
			var pi: Vector3 = placed[i]["pos"]
			var pj: Vector3 = placed[j]["pos"]
			var dxz := Vector2(pi.x - pj.x, pi.z - pj.z)
			min_found = minf(min_found, dxz.length_squared())
			if dxz.length_squared() < md2 - 1e-6:
				close_pairs += 1
	if close_pairs > 0:
		problems.append("[paint-poisson] %d of %d placed across the stroke violate min_dist (closest gap^2=%.4f vs md^2=%.4f) — dabs must share one SpatialHash" % [close_pairs, placed.size(), min_found, md2])
		return
	# Stroke replay stays byte-identical with the shared grid (determinism contract).
	var replay := ScatterCore.apply_ops(ops, 3)
	if not _instances_equal(placed, replay):
		problems.append("[paint-poisson] multi-dab paint replay not byte-identical")
		return
	print("[splat-studio][paint-poisson] %d instances across 2 dabs; every pair >= min_dist (min gap^2=%.4f vs md^2=%.4f); replay-stable OK" % [placed.size(), min_found, md2])


# ─── 4. Region + TRS ──────────────────────────────────────────────────────────────
func _check_region_trs(problems: Array[String]) -> void:
	var cfg := {
		"min": [-3.0, -3.0], "max": [3.0, 3.0], "ground_y": 0.5,
		"count": 15, "min_dist": 0.0,
		"variants": [{"id": "a", "weight": 1.0}],
		"yaw": [0.3, 0.7], "scale": [0.9, 1.3],
	}
	var placed := ScatterCore.fill_region(cfg, ScatterCore.stroke_seed(7, 0), 0)
	for i in placed.size():
		var p: Vector3 = placed[i]["pos"]
		if p.x < -3.0 - 1e-6 or p.x > 3.0 + 1e-6 or p.z < -3.0 - 1e-6 or p.z > 3.0 + 1e-6:
			problems.append("[region] instance %d out of rect: x=%.3f z=%.3f" % [i, p.x, p.z])
			return
		if absf(p.y - 0.5) > 1e-6:
			problems.append("[region] instance %d pos.y=%.3f != ground_y 0.5" % [i, p.y])
			return
		var yaw: float = placed[i]["yaw"]
		if yaw < 0.3 - 1e-6 or yaw > 0.7 + 1e-6:
			problems.append("[region] instance %d yaw %.3f out of [0.3,0.7]" % [i, yaw])
			return
		var sc: float = placed[i]["scale"]
		if sc <= 0.0:
			problems.append("[region] instance %d scale not positive (%.3f)" % [i, sc])
			return
		if sc < 0.9 - 1e-6 or sc > 1.3 + 1e-6:
			problems.append("[region] instance %d scale %.3f out of [0.9,1.3]" % [i, sc])
			return
	print("[splat-studio][region] %d fill instances all in-rect, ground_y, yaw/scale in range OK" % placed.size())

	# Stamp with arbitrary y (the contract tolerance seam — fill defaults to ground_y,
	# stamp may set any finite pos.y). Stamp should NOT be region-checked.
	var stamped := ScatterCore.apply_ops([
		{"tool": "stamp", "pos": [10.0, 3.2, -7.0], "yaw": 0.0, "scale": 2.0, "variant": "a"},
	], 1)
	if stamped.size() != 1 or absf((stamped[0]["pos"] as Vector3).y - 3.2) > 1e-6:
		problems.append("[region] stamp did not preserve arbitrary y=3.2")
		return
	print("[splat-studio][region] stamp preserves arbitrary y=3.2 OK")


# ─── 5. Weighting ─────────────────────────────────────────────────────────────────
func _check_weighting(problems: Array[String]) -> void:
	# Large sample: 3:1 weighting -> variant 'a' ~75%, variant 'b' ~25%. min_dist=0 so
	# Poisson rejection doesn't bias the variant stream.
	var cfg := {
		"min": [-10.0, -10.0], "max": [10.0, 10.0], "ground_y": 0.0,
		"count": 400, "min_dist": 0.0,
		"variants": [{"id": "a", "weight": 3.0}, {"id": "b", "weight": 1.0}],
		"yaw": [0.0, 0.0], "scale": [1.0, 1.0],
	}
	var placed := ScatterCore.fill_region(cfg, ScatterCore.stroke_seed(2024, 0), 0)
	if placed.size() != 400:
		problems.append("[weighting] expected 400 placements, got %d" % placed.size())
		return
	var na := 0
	var nb := 0
	for inst in placed:
		if String(inst["variant"]) == "a":
			na += 1
		elif String(inst["variant"]) == "b":
			nb += 1
		else:
			problems.append("[weighting] unknown variant '%s'" % inst["variant"])
			return
	if na == 0 or nb == 0:
		problems.append("[weighting] a weight>0 variant missing (a=%d b=%d)" % [na, nb])
		return
	# 3:1 expected -> a/total ~= 0.75. Allow ±8% drift.
	var pa := float(na) / float(placed.size())
	if absf(pa - 0.75) > 0.08:
		problems.append("[weighting] a proportion %.3f drifts >8%% from 0.75 (na=%d nb=%d)" % [pa, na, nb])
		return
	print("[splat-studio][weighting] na=%d nb=%d (pa=%.3f vs target 0.75) OK" % [na, nb, pa])


# ─── 6. Budget ────────────────────────────────────────────────────────────────────
func _check_budget(problems: Array[String]) -> void:
	# 3 instances of A (5 pts) + 2 of B (4 pts) = 15 + 8 = 23.
	var instances := ScatterCore.apply_ops([
		{"tool": "stamp", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "a"},
		{"tool": "stamp", "pos": [1.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "a"},
		{"tool": "stamp", "pos": [2.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "a"},
		{"tool": "stamp", "pos": [3.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "b"},
		{"tool": "stamp", "pos": [4.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "b"},
	], 0)
	var pc := {"a": 5, "b": 4}
	var total := ScatterCore.budget(instances, pc)
	if total != 23:
		problems.append("[budget] expected 23, got %d" % total)
		return
	# Over-budget flag.
	var big := {"a": 800000, "b": 800000}
	if not (ScatterCore.budget(instances, big) > ScatterCore.BUDGET_GREEN):
		problems.append("[budget] 1.6M config not flagged as over budget")
		return
	print("[splat-studio][budget] sum=23 OK; 1.6M config flagged over %d OK" % ScatterCore.BUDGET_GREEN)


# ─── 7. Round-trip via CarpetLoader ───────────────────────────────────────────────
func _check_round_trip(problems: Array[String]) -> void:
	var n0 := problems.size()
	var variants := [{"id": "a", "path": TINY_A}, {"id": "b", "path": TINY_B}]
	var ops: Array = [
		{"tool": "fill", "cfg": {
			"min": [-2.0, -2.0], "max": [2.0, 2.0], "ground_y": 0.0,
			"count": 6, "min_dist": 0.2,
			"variants": [{"id": "a", "weight": 1.0}, {"id": "b", "weight": 1.0}],
			"yaw": [0.0, 0.3], "scale": [1.0, 1.0]}},
		{"tool": "stamp", "pos": [5.0, 0.0, 5.0], "yaw": 0.0, "scale": 1.0, "variant": "b"},
	]
	var doc := ScatterCore.build_doc(variants, ops, 7)
	var path := _scratch_json("roundtrip.json")
	if not ScatterCore.save_doc(doc, path):
		problems.append("[round-trip] save_doc failed")
		return

	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(path, parent)
	if not bool(result.get("ok", false)):
		problems.append("[round-trip] load_carpet failed: %s" % result.get("error", "?"))
		parent.free()
		return
	var nodes: Array = result["nodes"]
	var ordered: Array = result["ordered_resources"]
	var direct_instances := ScatterCore.apply_ops(ops, 7)
	if nodes.size() != direct_instances.size():
		problems.append("[round-trip] nodes %d != instances %d" % [nodes.size(), direct_instances.size()])
		parent.free()
		return

	# First-seen order check: walk instances, track unique variant in order, compare
	# each ordered resource's point_count against the corresponding variant's.
	var first_seen: Array = []
	var seen: Dictionary = {}
	for inst in direct_instances:
		var vid: String = inst["variant"]
		if not seen.has(vid):
			seen[vid] = true
			first_seen.append(vid)
	# Map variant id -> expected point_count (from the tiny fixtures: A=5, B=4).
	var id_to_pc: Dictionary = {"a": 5, "b": 4}
	if ordered.size() != first_seen.size():
		problems.append("[round-trip] ordered_resources size %d != first-seen %d" % [ordered.size(), first_seen.size()])
	else:
		for i in ordered.size():
			var pc: int = int(ordered[i].point_count)
			var expect_pc: int = int(id_to_pc.get(first_seen[i], -1))
			if pc != expect_pc:
				problems.append("[round-trip] ordered[%d] point_count %d != expected %d for variant '%s'" % [i, pc, expect_pc, first_seen[i]])
	if problems.size() == n0:
		print("[splat-studio][round-trip] load_carpet ok, %d nodes, ordered matches first-seen order %s OK" % [nodes.size(), str(first_seen)])
	parent.free()


# ─── 8. Resync correctness ────────────────────────────────────────────────────────
func _check_resync(problems: Array[String]) -> void:
	var variants_ab := [{"id": "a", "path": TINY_A}, {"id": "b", "path": TINY_B}]
	# Manually-authored doc: A, B, A -> ordered [A, B]; A shares data across 2 nodes.
	var doc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": variants_ab,
		"instances": [
			{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "id": 1},
			{"variant": "b", "pos": [1.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "id": 2},
			{"variant": "a", "pos": [2.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "id": 3},
		],
	}
	var path := _scratch_json("resync.json")
	_write_json(path, JSON.stringify(doc))

	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(path, parent)
	if not bool(result.get("ok", false)):
		problems.append("[resync] baseline load_carpet failed: %s" % result.get("error", "?"))
		parent.free()
		return
	var nodes: Array = result["nodes"]
	var node_variant: Array = result["node_variant"]
	var res_a = result["ordered_resources"][0]
	var res_b = result["ordered_resources"][1]
	var count_a: int = int(res_a.point_count)
	var count_b: int = int(res_b.point_count)
	# The single variant-B node (doc is A,B,A) — the MIDDLE variant erased in stage (c2).
	var b_node: Node = null
	for i in nodes.size():
		if String(node_variant[i]) == "b":
			b_node = nodes[i]
			break

	# Warm-up resync (populates CarpetLoader._resync_state for this parent).
	if not CarpetLoader.resync_materials(parent):
		problems.append("[resync] warm-up resync_materials returned false")
		parent.free()
		return

	# --- (a) add-instance-of-EXISTING-variant -> no material work -----------------
	var na := problems.size()
	var v0 := RelightPass._material_version
	var c0 := RelightPass._material_count
	var a3 := GaussianSplatNode.new()
	a3.gaussian = res_a
	parent.add_child(a3)
	a3.transform = Transform3D(Basis(Vector3.UP, 0.4).scaled(Vector3.ONE * 1.1), Vector3(3, 0, 0))
	if not CarpetLoader.resync_materials(parent):
		problems.append("[resync] add-existing resync returned false")
	if RelightPass._material_version != v0:
		problems.append("[resync] add-existing bumped _material_version (should be no-op)")
	if RelightPass._material_count != c0:
		problems.append("[resync] add-existing changed _material_count (should be unchanged)")
	if problems.size() == na:
		print("[splat-studio][resync] add-instance-of-existing: no material work OK (v=%d c=%d)" % [RelightPass._material_version, RelightPass._material_count])

	# --- (b) add-new-variant C -> appended; prior si.y unshifted -----------------
	var nb := problems.size()
	# The aux registry reads global_transform; the smoke's nodes are not yet is_inside_tree()
	# during _initialize, which spams a benign "!is_inside_tree()" error and returns identity
	# transforms (si.y is transform-independent, so the result is unaffected). Await one frame
	# so the registered nodes are in-tree and the register call is clean (#4b).
	await process_frame
	# Register the post-load tree in a registry to read si.y BEFORE adding C.
	var reg := GaussianSceneRegistry.new()
	for n in nodes:
		reg.register_splat_node(n)
	reg.register_splat_node(a3)
	var ids_before: PackedInt32Array = reg.get_splat_instance_ids_byte().to_int32_array()
	# Find a variant-B splat's si.y (B region starts at count_a).
	var b_si_y_before := -1
	if ids_before.size() >= (count_a + count_b) * 2:
		b_si_y_before = ids_before[count_a * 2 + 1]  # first B splat's si.y

	# Save current material state, then add a C node + resync.
	var v_before_c := RelightPass._material_version
	var c_before_c := RelightPass._material_count
	var res_c = RelightPlyLoader.load(TINY_C)
	if res_c == null:
		problems.append("[resync] could not load TINY_C")
		parent.free()
		return
	var c1 := GaussianSplatNode.new()
	c1.gaussian = res_c
	parent.add_child(c1)
	c1.transform = Transform3D(Basis.IDENTITY, Vector3(4, 0, 0))
	if not CarpetLoader.resync_materials(parent):
		problems.append("[resync] add-new resync returned false")
	# _material_version MUST bump (new unique resource appended).
	if RelightPass._material_version == v_before_c:
		problems.append("[resync] add-new did NOT bump _material_version (must rebuild)")
	# _material_count MUST increase by count_c.
	var count_c: int = int(res_c.point_count)
	if RelightPass._material_count != c_before_c + count_c:
		problems.append("[resync] add-new _material_count %d != %d + %d" % [RelightPass._material_count, c_before_c, count_c])

	# Verify ordered-resources first-seen order is now [A, B, C] via the resync cache.
	var cached_ids: Array = CarpetLoader._resync_state.get(parent.get_instance_id(), [])
	if cached_ids.size() != 3:
		problems.append("[resync] cached ordered size %d != 3 (after add-new)" % cached_ids.size())
	else:
		var want := [res_a.get_instance_id(), res_b.get_instance_id(), res_c.get_instance_id()]
		var ok_order := true
		for i in 3:
			if int(cached_ids[i]) != int(want[i]):
				ok_order = false
				break
		if not ok_order:
			problems.append("[resync] cached order != [A,B,C] (got %s want %s)" % [str(cached_ids), str(want)])

	# Prior si.y must be unshifted: re-register all + read B's first si.y again. C was
	# add_child'd after the stage-(b) frame, so await another frame to bring it in-tree
	# before the registry reads its transform (#4b: keep the register call clean).
	await process_frame
	var reg2 := GaussianSceneRegistry.new()
	for n in parent.get_children():
		if n is GaussianSplatNode:
			reg2.register_splat_node(n)
	var ids_after: PackedInt32Array = reg2.get_splat_instance_ids_byte().to_int32_array()
	if b_si_y_before >= 0 and ids_after.size() >= (count_a + count_b) * 2:
		var b_si_y_after := ids_after[count_a * 2 + 1]
		if b_si_y_after != b_si_y_before:
			problems.append("[resync] variant-B si.y shifted %d -> %d (must be unshifted)" % [b_si_y_before, b_si_y_after])
	if problems.size() == nb:
		print("[splat-studio][resync] add-new-variant appended at end, prior si.y unshifted OK")

	# --- (c) erase-LAST-of-variant -> ordered uniques == tree order ---------------
	# Remove the C node (only C instance) + resync -> ordered should drop to [A, B].
	var nc := problems.size()
	for c in parent.get_children():
		if c == c1:
			parent.remove_child(c)
			c.free()
			break
	if not CarpetLoader.resync_materials(parent):
		problems.append("[resync] erase-last resync returned false")
	var cached_after_erase: Array = CarpetLoader._resync_state.get(parent.get_instance_id(), [])
	if cached_after_erase.size() != 2:
		problems.append("[resync] after erase-last, cached ordered size %d != 2" % cached_after_erase.size())
	else:
		# Expected: [A_id, B_id] in tree order. Tree now has [a1, b1, a2, a3].
		var want2 := [res_a.get_instance_id(), res_b.get_instance_id()]
		if int(cached_after_erase[0]) != int(want2[0]) or int(cached_after_erase[1]) != int(want2[1]):
			problems.append("[resync] after erase-last, cached order != [A,B]")
	if problems.size() == nc:
		print("[splat-studio][resync] erase-last-of-variant -> ordered uniques == tree order OK")

	# --- (c2) erase-MIDDLE-variant [A,B,C] -> [A,C] (#4c) --------------------------
	# Re-add a C node so the set is [A,B,C] again, then erase the MIDDLE variant (the
	# single B node). The ordered uniques must collapse to [A,C] in TREE order, and
	# variant-A (the variant BEFORE the erased B) must keep its si.y region at the front.
	var nm := problems.size()
	var c2 := GaussianSplatNode.new()
	c2.gaussian = res_c
	parent.add_child(c2)
	c2.transform = Transform3D(Basis.IDENTITY, Vector3(5, 0, 0))
	if not CarpetLoader.resync_materials(parent):
		problems.append("[resync] middle-erase setup (re-add C) resync returned false")
	# Erase the middle variant: drop every B node -> tree collapses to [A, C].
	if b_node != null and is_instance_valid(b_node):
		parent.remove_child(b_node)
		b_node.free()
	if not CarpetLoader.resync_materials(parent):
		problems.append("[resync] middle-erase resync returned false")
	var cached_mid: Array = CarpetLoader._resync_state.get(parent.get_instance_id(), [])
	if cached_mid.size() != 2:
		problems.append("[resync] after middle-erase, cached ordered size %d != 2 (want [A,C])" % cached_mid.size())
	else:
		var want_ac := [res_a.get_instance_id(), res_c.get_instance_id()]
		if int(cached_mid[0]) != int(want_ac[0]) or int(cached_mid[1]) != int(want_ac[1]):
			problems.append("[resync] after middle-erase, cached order != [A,C] (got %s want %s)" % [str(cached_mid), str(want_ac)])
	# Prior si.y unshifted: variant-A stays first-seen -> its region starts at index 0.
	await process_frame
	var reg3 := GaussianSceneRegistry.new()
	for n in parent.get_children():
		if n is GaussianSplatNode:
			reg3.register_splat_node(n)
	var ids_ac: PackedInt32Array = reg3.get_splat_instance_ids_byte().to_int32_array()
	if ids_ac.size() >= 2 and ids_ac[1] != 0:
		problems.append("[resync] middle-erase shifted variant-A si.y front (first A si.y=%d, want 0)" % ids_ac[1])
	if problems.size() == nm:
		print("[splat-studio][resync] middle-variant erase [A,B,C]->[A,C]: ordered uniques == tree order, prior si.y unshifted OK")

	CarpetLoader.forget_resync(parent)
	parent.free()


# ─── 8b. Op-key alias: nudge/delete resolve by 'id' AND 'target' (#2) ─────────────
# The producer emits "id"; the task-doc example keyed nudge/delete by "target". Both
# must resolve to the SAME instance so a hand-authored op following the doc doesn't
# silently no-op. Non-vacuous: if the "target" alias is NOT honored, the target-keyed
# op is a no-op and its result diverges from the id-keyed result.
func _check_op_key_alias(problems: Array[String]) -> void:
	var n0 := problems.size()
	# Two stamps so we have a stable, addressable id (the 2nd instance).
	var base_ops: Array = [
		{"tool": "stamp", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "a"},
		{"tool": "stamp", "pos": [1.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "a"},
	]
	var base := ScatterCore.apply_ops(base_ops, 5)
	if base.size() != 2:
		problems.append("[op-key] setup expected 2 instances, got %d" % base.size())
		return
	var target_id := int(base[1]["id"])
	var new_pos := [7.0, 8.0, 9.0]

	# nudge: by "id" vs by "target" — must move the SAME instance identically.
	var by_id_ops := base_ops.duplicate(true)
	by_id_ops.append({"tool": "nudge", "id": target_id, "pos": new_pos})
	var by_id := ScatterCore.apply_ops(by_id_ops, 5)
	var by_tgt_ops := base_ops.duplicate(true)
	by_tgt_ops.append({"tool": "nudge", "target": target_id, "pos": new_pos})
	var by_tgt := ScatterCore.apply_ops(by_tgt_ops, 5)
	# Guard against a vacuous pass (both no-ops): the id-keyed nudge MUST have moved it.
	if by_id.size() == 2 and (by_id[1]["pos"] as Vector3).distance_squared_to(Vector3(7, 8, 9)) > 1e-9:
		problems.append("[op-key] nudge by 'id' did not move the target instance")
	if not _instances_equal(by_id, by_tgt):
		problems.append("[op-key] nudge by 'target' != nudge by 'id' ('target' alias not honored)")

	# delete: by "id" vs by "target" — must remove the SAME instance.
	var del_id_ops := base_ops.duplicate(true)
	del_id_ops.append({"tool": "delete", "id": target_id})
	var del_id := ScatterCore.apply_ops(del_id_ops, 5)
	var del_tgt_ops := base_ops.duplicate(true)
	del_tgt_ops.append({"tool": "delete", "target": target_id})
	var del_tgt := ScatterCore.apply_ops(del_tgt_ops, 5)
	if del_id.size() != 1:
		problems.append("[op-key] delete by 'id' did not remove exactly one instance (size=%d)" % del_id.size())
	if not _instances_equal(del_id, del_tgt):
		problems.append("[op-key] delete by 'target' != delete by 'id' ('target' alias not honored)")

	if problems.size() == n0:
		print("[splat-studio][op-key] nudge/delete resolve identically by 'id' and 'target' OK")


# ─── 8c. queue_free()'d node excluded from resync ordered set (#3) ────────────────
# A node marked queue_free() lingers in get_children() until frame-end; resync_materials
# must skip it (is_queued_for_deletion guard) so its resource never enters the ordered
# unique set. Non-vacuous: without the guard the freed B node stays in the walk (no frame
# processed here) and the ordered set is [A,B] instead of [A].
func _check_resync_queued_free(problems: Array[String]) -> void:
	var n0 := problems.size()
	RelightPass.clear_materials()
	var doc := {
		"schema": "splat_carpet 1", "frame": "godot",
		"variants": [{"id": "a", "path": TINY_A}, {"id": "b", "path": TINY_B}],
		"instances": [
			{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "id": 1},
			{"variant": "b", "pos": [1.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "id": 2},
		],
	}
	var path := _scratch_json("resync_qfree.json")
	_write_json(path, JSON.stringify(doc))
	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(path, parent)
	if not bool(result.get("ok", false)):
		problems.append("[resync-qfree] baseline load failed: %s" % result.get("error", "?"))
		parent.free()
		return
	var nodes: Array = result["nodes"]
	var node_variant: Array = result["node_variant"]
	var res_a = result["ordered_resources"][0]
	var count_a: int = int(res_a.point_count)
	if not CarpetLoader.resync_materials(parent):
		problems.append("[resync-qfree] warm-up resync returned false")

	# queue_free() the B node (stays in get_children() until frame-end) + resync.
	var b_node: Node = null
	for i in nodes.size():
		if String(node_variant[i]) == "b":
			b_node = nodes[i]
			break
	if b_node == null:
		problems.append("[resync-qfree] could not find the variant-B node")
		parent.free()
		return
	b_node.queue_free()
	if not b_node.is_queued_for_deletion():
		problems.append("[resync-qfree] queue_free did not mark node queued (test precondition)")
	if not CarpetLoader.resync_materials(parent):
		problems.append("[resync-qfree] resync after queue_free returned false")
	# Ordered uniques must drop the queued B -> [A] only.
	var cached: Array = CarpetLoader._resync_state.get(parent.get_instance_id(), [])
	if cached.size() != 1 or int(cached[0]) != res_a.get_instance_id():
		problems.append("[resync-qfree] queued node not excluded: cached=%s want [A]" % str(cached))
	if RelightPass._material_count != count_a:
		problems.append("[resync-qfree] material_count %d != count_a %d (queued B leaked into buffer)" % [RelightPass._material_count, count_a])
	if problems.size() == n0:
		print("[splat-studio][resync-qfree] queue_free()'d node excluded from ordered set OK")
	CarpetLoader.forget_resync(parent)
	parent.free()


# ─── 9. Undo round-trip ───────────────────────────────────────────────────────────
func _check_undo(problems: Array[String]) -> void:
	# Seed the session with one fill, snapshot, then add+undo a stamp -> back to snapshot.
	var ops0: Array = [
		{"tool": "fill", "cfg": {
			"min": [0.0, 0.0], "max": [2.0, 2.0], "ground_y": 0.0,
			"count": 5, "min_dist": 0.0,
			"variants": [{"id": "a", "weight": 1.0}],
			"yaw": [0.0, 0.0], "scale": [1.0, 1.0]}},
	]
	var snap := ScatterCore.apply_ops(ops0, 11)
	var ops1: Array = ops0.duplicate(true)
	ops1.append({"tool": "stamp", "pos": [9.0, 0.0, 9.0], "yaw": 0.0, "scale": 1.0, "variant": "a"})
	var with_extra := ScatterCore.apply_ops(ops1, 11)
	if with_extra.size() != snap.size() + 1:
		problems.append("[undo] stamp op did not append exactly one instance (%d -> %d)" % [snap.size(), with_extra.size()])
		return
	# Undo = drop the last op + re-expand.
	var ops_after_undo: Array = ops1.duplicate(true)
	ops_after_undo.pop_back()
	var restored := ScatterCore.apply_ops(ops_after_undo, 11)
	if not _instances_equal(snap, restored):
		problems.append("[undo] restored instances != pre-stamp snapshot")
	else:
		print("[splat-studio][undo] apply+undo a stroke restores the doc OK (%d instances)" % restored.size())


# ─── 10. Contract tolerance (studio block + y != ground_y) ────────────────────────
func _check_contract_tolerance(problems: Array[String]) -> void:
	# A doc WITH a studio block AND a stamped y=3.2 instance must load ok:true through
	# CarpetLoader (the loader only validates finite pos + scale>0; the studio block
	# rides its unknown-key tolerance, ground_y is NOT enforced).
	var doc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"variants": [{"id": "a", "path": TINY_A}],
		"instances": [
			{"variant": "a", "pos": [0.0, 3.2, 0.0], "yaw": 0.0, "scale": 1.0, "id": 1},
		],
		"studio": {
			"master_seed": 1,
			"strokes": [
				{"tool": "stamp", "pos": [0.0, 3.2, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "a"},
			],
		},
	}
	var path := _scratch_json("tolerance.json")
	_write_json(path, JSON.stringify(doc))
	var parent := Node3D.new()
	root.add_child(parent)
	var result := CarpetLoader.load_carpet(path, parent)
	if not bool(result.get("ok", false)):
		problems.append("[tolerance] doc with studio+y!=ground_y rejected by load_carpet: %s" % result.get("error", "?"))
	else:
		var n: Array = result["nodes"]
		if n.size() != 1:
			problems.append("[tolerance] expected 1 node, got %d" % n.size())
		else:
			var p: Vector3 = (n[0] as Node3D).transform.origin
			if absf(p.y - 3.2) > 1e-6:
				problems.append("[tolerance] loaded node y=%.3f != 3.2" % p.y)
			else:
				print("[splat-studio][tolerance] studio block + y=3.2 stamp loads ok:true OK")
	parent.free()


# ─── 11. 4b constructs headless ───────────────────────────────────────────────────
func _check_studio_constructs(problems: Array[String]) -> void:
	var n0 := problems.size()
	# Instantiate SplatStudio, parent it into the scene (so _ready fires + the panel
	# builds). This is the ONLY UI assertion: it must not error.
	var s := SplatStudio.new()
	s.name = "SplatStudioInstance"
	root.add_child(s)

	# Wire Fill + Stamp (the partial-credit boundary's required surface).
	var parent := Node3D.new()
	root.add_child(parent)
	s.set_carpet_parent(parent)
	s.set_ground_y(0.0)
	s.set_variants([
		{"id": "a", "path": TINY_A, "point_count": 5},
		{"id": "b", "path": TINY_B, "point_count": 4},
	])
	s.commit_fill(Vector2(-2.0, -2.0), Vector2(2.0, 2.0), {
		"count": 6, "min_dist": 0.2,
		"variants": [{"id": "a", "weight": 1.0}, {"id": "b", "weight": 1.0}],
		"yaw": [0.0, 0.3], "scale": [1.0, 1.0],
	})
	var splat_count_after_fill := 0
	for c in parent.get_children():
		if c is GaussianSplatNode:
			splat_count_after_fill += 1
	if splat_count_after_fill == 0:
		problems.append("[constructs] Fill produced no splat nodes")

	s.commit_stamp(Vector3(5.0, 0.0, 5.0), "a", 0.5, 1.2)
	var splat_count_after_stamp := 0
	for c in parent.get_children():
		if c is GaussianSplatNode:
			splat_count_after_stamp += 1
	# Fill expanded to N instances, stamp adds exactly 1. So stamp count > fill count.
	if splat_count_after_stamp <= splat_count_after_fill:
		problems.append("[constructs] Stamp did not add a node (fill=%d after_stamp=%d)" % [splat_count_after_fill, splat_count_after_stamp])

	if problems.size() == n0:
		print("[splat-studio][constructs] SplatStudio instantiates headless + Fill/Stamp wired (%d nodes after fill+stamp) OK" % splat_count_after_stamp)

	# Smoke Paint + Nudge too (functional via op-model even if interactive drag is deferred).
	s.commit_paint([Vector2(8.0, 8.0)], 0.7, {
		"count": 3, "min_dist": 0.1,
		"variants": [{"id": "a", "weight": 1.0}],
		"yaw": [0.0, 0.0], "scale": [1.0, 1.0],
	})
	if s.op_count() < 3:
		problems.append("[constructs] Paint op not appended (op_count=%d)" % s.op_count())

	# Undo should drop the last op cleanly.
	var ops_before := s.op_count()
	s.undo()
	if s.op_count() != ops_before - 1:
		problems.append("[constructs] Undo did not drop an op (%d -> %d)" % [ops_before, s.op_count()])

	s.queue_free()
	parent.free()


# ─── 13. Protected-path guard (BLOCKER 1) ────────────────────────────────────────
# save_doc must refuse any path inside a read-only SOURCE root (datasets/ /
# assets/raw/ / photoscan), and _rebuild must NEVER write to _doc_path (so loading a
# doc from a protected location + committing a stroke can't clobber source data).
func _check_protected_path(problems: Array[String]) -> void:
	var n0 := problems.size()
	# (a) the guard logic directly: protected roots flagged, normal paths not.
	for bad in ["/tmp/probe/photoscan/doc.json", "/tmp/probe/datasets/x.json",
			"/tmp/probe/assets/raw/y.json", "res://datasets/z.json",
			"/media/lukas/gg/photoscan/sub/f.json",
			"datasets/x.json", "photoscan/y.json"]:
		if not ScatterCore._is_protected_write(bad):
			problems.append("[protected] path NOT flagged protected: %s" % bad)
	for ok in ["user://carpet/x_%d.json" % _pid, "/tmp/normal.json", "res://carpet/meadow.json"]:
		if ScatterCore._is_protected_write(ok):
			problems.append("[protected] NORMAL path flagged protected: %s" % ok)
	# (b) end-to-end: save_doc refuses a protected path (returns false, writes nothing).
	var doc := ScatterCore.build_doc([{"id": "a", "path": TINY_A}],
			[{"tool": "stamp", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "a"}], 1)
	if ScatterCore.save_doc(doc, "/tmp/probe/photoscan/never.json"):
		problems.append("[protected] save_doc wrote to a protected photoscan path")

	# (b2) T63/A5-17: PIN the wiring. The (b) path above targets a directory that does not exist, so
	# FileAccess.open fails even with the _is_protected_write call removed. Use REAL writable dirs
	# named like protected roots (PID-scoped under user://): only the guard can stop the write.
	var gdir := "user://t63_guard_%d" % _pid
	for sub in ["photoscan", "datasets", "assets/raw"]:
		DirAccess.make_dir_recursive_absolute(gdir + "/" + sub)
	for tgt in [gdir + "/photoscan/never.json", gdir + "/datasets/never.json", gdir + "/assets/raw/never.json",
			gdir + "/assets//raw/never2.json", gdir + "/assets/./raw/never3.json",
			gdir + "/assets/x/../raw/never4.json", gdir + "/x/../datasets//./never5.json"]:
		if ScatterCore.save_doc(doc, tgt):
			problems.append("[protected] save_doc WROTE through a protected path: %s" % tgt)
		if FileAccess.file_exists(tgt):
			problems.append("[protected] file exists under a protected path: %s" % tgt)
	# unnormalised spellings are flagged by the predicate too
	for bad2 in ["assets//raw/x.json", "assets/./raw/x.json", "/a/assets/q/../raw/x.json", "a//datasets/x.json", "./photoscan/x.json"]:
		if not ScatterCore._is_protected_write(bad2):
			problems.append("[protected] unnormalised spelling NOT flagged: %s" % bad2)
	# control: a normal (non-protected) directory in the same scratch tree still saves
	DirAccess.make_dir_recursive_absolute(gdir + "/ok")
	if not ScatterCore.save_doc(doc, gdir + "/ok/fine.json"):
		problems.append("[protected] control save_doc to a normal path failed")
	for sub in ["photoscan", "datasets", "assets/raw", "ok"]:
		var dd := DirAccess.open(gdir + "/" + sub)
		if dd:
			for f in dd.get_files():
				dd.remove(f)
		DirAccess.remove_absolute(gdir + "/" + sub)
	DirAccess.remove_absolute(gdir + "/assets")
	DirAccess.remove_absolute(gdir)

	# (c) _rebuild writes to the SCRATCH autosave, NOT _doc_path. Seed a doc at a known
	# user:// path, load_from it (sets _doc_path), snapshot its bytes, commit a stroke,
	# then assert the loaded file is UNCHANGED (the autosave went elsewhere).
	var load_path := _scratch_json("protected_loaded.json")
	ScatterCore.save_doc(doc, load_path)
	var s := SplatStudio.new()
	root.add_child(s)
	var parent := Node3D.new()
	root.add_child(parent)
	s.set_carpet_parent(parent)
	s.set_ground_y(0.0)
	if not s.load_from(load_path):
		problems.append("[protected] load_from setup failed")
	var before := FileAccess.get_file_as_string(load_path)
	s.commit_stamp(Vector3(2.0, 0.0, 2.0), "a", 0.0, 1.0)
	var after := FileAccess.get_file_as_string(load_path)
	if before != after:
		problems.append("[protected] _rebuild overwrote _doc_path on commit — must use the scratch autosave")
	elif problems.size() == n0:
		print("[splat-studio][protected] save_doc refuses SOURCE roots + _rebuild writes scratch not _doc_path OK")
	s.queue_free()
	parent.queue_free()


# ─── 14. Hostile JSON degrades cleanly (MAJOR 2) ─────────────────────────────────
# open_doc / apply_ops must return {ok:false} or skip the bad op on a malformed doc,
# NEVER raise a GDScript SCRIPT ERROR. Each shape below used to crash (security judge).
func _check_hostile_json(problems: Array[String]) -> void:
	var n0 := problems.size()
	# Structural malformation -> open_doc returns a clean {ok:false} (not a crash/null).
	# Every body here carries a VALID header (schema + frame:"godot") on purpose: open_doc
	# fails closed on the header FIRST (see _check_foreign_frame_fail_closed), so without one
	# these rows would all short-circuit there and the studio/instances paths they exist to
	# exercise — apply_ops on a hostile stroke, _instances_match on a hostile `instances` —
	# would never be reached. `_hdr` prepends the header to each body.
	var cases := [
		[_hdr('"studio":"not_a_dict"'), false],
		[_hdr('"studio":{"strokes":"not_array"}'), false],
		[_hdr('"studio":{"strokes":[{"tool":"stamp","pos":"oops","variant":"a"}]}'), true],
		[_hdr('"studio":{"strokes":[{"tool":"stamp","pos":[1.0],"variant":"a"}]}'), true],
		[_hdr('"studio":{"strokes":[]},"instances":"oops"'), true],
		[_hdr('"studio":{"strokes":[]},"instances":5'), true],
		# ...and the HEADER refusals themselves (item 1): a doc the studio cannot re-emit
		# must never come back ok, whatever else is well-formed about it.
		['{"frame":"godot","studio":{"strokes":[]}}', false],                     # no schema
		['{"schema":"splat_carpet 2","frame":"godot","studio":{"strokes":[]}}', false],
		['{"schema":"splat_carpet 1","studio":{"strokes":[]}}', false],           # no frame
		['{"schema":"splat_carpet 1","frame":"blender_zup","studio":{"strokes":[]}}', false],
		['{"schema":5,"frame":"godot"}', false],                                 # wrong TYPE
		['{"schema":"splat_carpet 1","frame":["godot"]}', false],
	]
	var idx := 0
	for c in cases:
		var p := _scratch_json("hostile_%d.json" % idx)
		idx += 1
		_write_json(p, String(c[0]))
		var r = ScatterCore.open_doc(p)
		if typeof(r) != TYPE_DICTIONARY:
			problems.append("[hostile] open_doc did not return a Dictionary for: %s" % String(c[0]))
			continue
		if bool(r.get("ok", false)) != bool(c[1]):
			problems.append("[hostile] open_doc ok=%s want=%s for: %s" % [str(r.get("ok")), str(c[1]), String(c[0])])

	# Op-level malformation: apply_ops must SKIP the bad op (no crash), returning an
	# Array (possibly empty / shorter). None of these may raise.
	var bad_ops_cases := [
		["not_a_dict"],
		[{"tool": "stamp", "pos": "oops", "variant": "a"}],
		[{"tool": "stamp", "pos": [1.0], "variant": "a"}],
		[{"tool": "stamp", "pos": [1.0, 2.0, 3.0], "yaw": "foo", "scale": 1.0, "variant": "a"}],
		[{"tool": "fill", "cfg": "not_a_dict"}],
		[{"tool": "fill", "cfg": {"min": "x", "count": 5}}],
		[{"tool": "stamp", "pos": [1.0, NAN, 3.0], "scale": 1.0, "variant": "a"}],
		[{"tool": "bogus_tool"}],
		[{"tool": "nudge", "id": "x", "pos": [0, 0, 0]}],
		[{"tool": "delete", "center": "x", "radius": 1.0}],
		[{"tool": "fill", "cfg": {"count": 3, "min_dist": 0.0, "min": [-1.0, -1.0], "max": [1.0, 1.0],
			"variants": [{"id": "a", "weight": null}], "yaw": [0.0, 0.0], "scale": [1.0, 1.0]}}],
		# Non-Dict variants[] entries (fail-closed MAJOR): pick_variant must skip them, no SCRIPT ERROR.
		[{"tool": "fill", "cfg": {"count": 3, "min_dist": 0.0, "min": [-1.0, -1.0], "max": [1.0, 1.0],
			"variants": [5, null, "str"], "yaw": [0.0, 0.0], "scale": [1.0, 1.0]}}],
		[{"tool": "paint", "radius": 1.0, "path": [[0.0, 0.0]],
			"cfg": {"count": 2, "min_dist": 0.0, "variants": [true], "yaw": [0.0, 0.0], "scale": [1.0, 1.0]}}],
	]
	for ops in bad_ops_cases:
		var got = ScatterCore.apply_ops(ops, 1)
		if typeof(got) != TYPE_ARRAY:
			problems.append("[hostile] apply_ops did not return an Array for ops: %s" % str(ops))

	# Hostile TOP-LEVEL saved-doc fields via load_from (studio:null / variants:str /
	# region:str — fail-closed re-verify BLOCKERs): must not SCRIPT-ERROR. Detection is
	# the gate run's stderr (a regression logs SCRIPT ERROR); exercising these paths is
	# the lock, and open_doc's hostile `instances` rows above cover the _instances_match path.
	var s3 := SplatStudio.new()
	root.add_child(s3)
	var p3 := Node3D.new()
	root.add_child(p3)
	s3.set_carpet_parent(p3)
	var tl_idx := 0
	for hostile_fields in [
		{"studio": null, "variants": [{"id": "a", "path": TINY_A}], "instances": []},
		{"studio": {"strokes": []}, "variants": "oops", "instances": []},
		{"studio": {"strokes": []}, "variants": [{"id": "a", "path": TINY_A}], "instances": [], "region": "oops"},
	]:
		var hd := {"schema": "splat_carpet 1", "frame": "godot"}
		hd.merge(hostile_fields, true)
		var hp := _scratch_json("hostile_tl_%d.json" % tl_idx)
		tl_idx += 1
		_write_json(hp, JSON.stringify(hd))
		s3.load_from(hp) # must not abort the gate (no SCRIPT ERROR)
	s3.queue_free()
	p3.queue_free()

	if problems.size() == n0:
		print("[splat-studio][hostile] open_doc + apply_ops + load_from top-level degrade cleanly (no SCRIPT ERROR) OK")


# ─── 15. commit_* reject non-finite (MAJOR 3) ────────────────────────────────────
func _check_finite_reject(problems: Array[String]) -> void:
	var n0 := problems.size()
	var s := SplatStudio.new()
	root.add_child(s)
	var parent := Node3D.new()
	root.add_child(parent)
	s.set_carpet_parent(parent)
	s.set_variants([{"id": "a", "path": TINY_A, "point_count": 5}])
	var before := s.op_count()
	s.commit_stamp(Vector3(NAN, 0.0, 0.0), "a", 0.0, 1.0)
	s.commit_stamp(Vector3(0.0, 0.0, 0.0), "a", INF, 1.0)
	s.commit_stamp(Vector3(0.0, 0.0, 0.0), "a", 0.0, INF)
	s.commit_nudge(1, Vector3(0.0, NAN, 0.0))
	s.commit_fill(Vector2(NAN, 0.0), Vector2(1.0, 1.0), {"count": 1, "min_dist": 0.0,
			"variants": [{"id": "a", "weight": 1.0}], "yaw": [0.0, 0.0], "scale": [1.0, 1.0]})
	s.commit_paint([Vector2(NAN, 0.0)], 0.5, {"count": 1, "min_dist": 0.0,
			"variants": [{"id": "a", "weight": 1.0}], "yaw": [0.0, 0.0], "scale": [1.0, 1.0]})
	if s.op_count() != before:
		problems.append("[finite] a non-finite commit appended an op (%d -> %d); must reject" % [before, s.op_count()])
	elif problems.size() == n0:
		print("[splat-studio][finite] commit_* reject NaN/Inf (no bricked op appended) OK")
	s.queue_free()
	parent.queue_free()


# ─── 16. Variant guards: missing path + dup id (MAJOR 4 + MINOR 5) ───────────────
func _check_variant_guards(problems: Array[String]) -> void:
	var n0 := problems.size()
	var s := SplatStudio.new()
	root.add_child(s)
	# Missing path must not crash (direct v["path"] used to raise); point_count defaults 0.
	s.set_variants([{"id": "a"}])
	if int(s.point_counts().get("a", -1)) != 0:
		problems.append("[variants] missing-path variant should default point_count 0")
	# Duplicate id: second entry dropped (loader resolves dup ids last-write-wins).
	s.set_variants([
		{"id": "a", "path": TINY_A, "point_count": 5},
		{"id": "a", "path": TINY_B, "point_count": 4},
	])
	var pc := s.point_counts()
	if pc.size() != 1 or int(pc.get("a", -1)) != 5:
		problems.append("[variants] duplicate id not dropped (palette=%s, want one 'a'=5)" % str(pc))
	s.queue_free()

	# load_from must return FALSE on an unloadable rebuilt doc (an instance references a
	# variant id not in the palette) — not silently succeed with no carpet spawned.
	var bad_doc := ScatterCore.build_doc(
			[{"id": "a", "path": TINY_A, "point_count": 5}],
			[{"tool": "stamp", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "ghost"}],
			1)
	var bad_path := _scratch_json("loadfrom_bad.json")
	ScatterCore.save_doc(bad_doc, bad_path)
	var s2 := SplatStudio.new()
	root.add_child(s2)
	var bp := Node3D.new()
	root.add_child(bp)
	s2.set_carpet_parent(bp)
	if s2.load_from(bad_path):
		problems.append("[variants] load_from returned true on an unloadable doc (variant 'ghost' absent) — must be false")
	s2.queue_free()
	bp.queue_free()

	if problems.size() == n0:
		print("[splat-studio][variants] missing-path + dup-id + load_from-unloadable OK")


# ─── 17. resync edge paths (empty-clears + bad-resource fail-closed) ─────────────
func _check_resync_edges(problems: Array[String]) -> void:
	# (a) After load_carpet binds materials, removing ALL nodes + resync MUST clear
	# _material_count to 0 (the empty==empty short-circuit used to skip the clear).
	var doc := {
		"schema": "splat_carpet 1", "frame": "godot",
		"variants": [{"id": "a", "path": TINY_A}],
		"instances": [{"variant": "a", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "id": 1}],
	}
	var path := _scratch_json("resync_empty.json")
	_write_json(path, JSON.stringify(doc))
	var parent := Node3D.new()
	root.add_child(parent)
	var r := CarpetLoader.load_carpet(path, parent)
	if not bool(r.get("ok", false)):
		problems.append("[resync-edge] baseline load failed")
		parent.free()
	else:
		var na := problems.size()
		if RelightPass._material_count <= 0:
			problems.append("[resync-edge] baseline did not bind materials (count=%d)" % RelightPass._material_count)
		for c in parent.get_children():
			parent.remove_child(c)
			c.free()
		if not CarpetLoader.resync_materials(parent):
			problems.append("[resync-edge] empty resync returned false")
		if RelightPass._material_count != 0:
			problems.append("[resync-edge] empty resync left _material_count=%d (must clear to 0)" % RelightPass._material_count)
		if problems.size() == na:
			print("[splat-studio][resync-edge] empty carpet resync clears materials OK")
		CarpetLoader.forget_resync(parent)
		parent.free()

	# (b) A resource with a bad attr/point_count -> set_materials_multi rejects ->
	# resync returns false, _material_version UNCHANGED, cache NOT populated.
	RelightPass.clear_materials()
	var nb := problems.size()
	var bad_res := RelightPlyLoader.load(TINY_A)
	bad_res.attr_data_byte = bad_res.attr_data_byte.slice(0, 8)  # truncate -> attr/pc mismatch
	var bad := GaussianSplatNode.new()
	bad.gaussian = bad_res
	var p2 := Node3D.new()
	root.add_child(p2)
	p2.add_child(bad)
	bad.transform = Transform3D.IDENTITY
	var v_before := RelightPass._material_version
	var ok3 := CarpetLoader.resync_materials(p2)
	if ok3:
		problems.append("[resync-edge] bad-resource resync returned true (must reject)")
	if RelightPass._material_version != v_before:
		problems.append("[resync-edge] bad-resource resync bumped _material_version (must leave unchanged)")
	if CarpetLoader._resync_state.has(p2.get_instance_id()):
		problems.append("[resync-edge] bad-resource resync populated the cache (must NOT on rejection)")
	if problems.size() == nb:
		print("[splat-studio][resync-edge] bad-resource resync fail-closed (false, no mutation, no cache) OK")
	CarpetLoader.forget_resync(p2)
	p2.free()


# ─── 18. budget hostile guards (NaN + negative; MINOR 6 + correctness-MINOR-1) ────
func _check_budget_nan(problems: Array[String]) -> void:
	var n0 := problems.size()
	var insts := [{"variant": "a"}, {"variant": "a"}]
	var b := ScatterCore.budget(insts, {"a": NAN})
	if b < 0:
		problems.append("[budget-nan] budget(NaN)=%d < 0 (int(NaN) INT_MIN underflow); must be 0" % b)
	# A negative point_count must clamp to 0 (else it silently bypasses the over-budget flag).
	var bn := ScatterCore.budget(insts, {"a": -100})
	if bn != 0:
		problems.append("[budget-nan] budget(negative=-100)=%d (must clamp to 0)" % bn)
	if problems.size() == n0:
		print("[splat-studio][budget-nan] budget(NaN -> 0) + budget(negative -> 0 clamp) OK")


# ─── 19. FAIL CLOSED on a doc this editor cannot RE-EMIT (item 1, MAJOR) ─────────
# THE reproduced destroy path. A real `frame:"blender_zup"` carpet — the shape
# blender/splat_carpet_export.py emits — handed to Splat Studio loaded `ok=true` with
# `children=0`: every Blender-authored instance silently DROPPED (they live in
# `instances[]`, not in a `studio` block the editor can replay), the BLENDER-frame `region`
# adopted verbatim, and the next save re-emitted
# `{"frame":"godot","instances":[],"region":<blender-frame>}` over the author's real
# carpet — an empty document MISLABELLED as the Godot frame.
#
# Each half below is asserted so that removing the guard reproduces the destroy:
#   (a) open_doc REFUSES it (ok:false) and returns NO doc for anyone to adopt;
#   (b) load_from returns false;
#   (c) the session is UNCHANGED by the refused load — op count, palette and region all
#       survive, proven by comparing the BYTES save_to writes before and after. Without the
#       guard those bytes become the frame-lying empty doc, so this is the assertion the
#       mutation flips;
#   (d) the same doc still loads through CarpetLoader (the ONE conversion site): the refusal
#       is scoped to the EDITOR, it does not make Blender carpets unusable;
#   (e) the sibling header refusals (absent/wrong schema, absent frame) leave the session
#       equally untouched — the whole class fails closed, not just the one reported shape.
func _check_foreign_frame_fail_closed(problems: Array[String]) -> void:
	var n0 := problems.size()

	# A real Blender-producer-shaped carpet: Z-up TRS, a Blender-frame region, 3 instances.
	var bz_doc := {
		"schema": "splat_carpet 1",
		"frame": "blender_zup",
		"region": {"min": [-8.0, -8.0], "max": [8.0, 8.0], "ground_y": 0.0},
		"variants": [{"id": "a", "path": TINY_A}, {"id": "b", "path": TINY_B}],
		"instances": [
			{"variant": "a", "pos": [1.0, 2.0, 0.0], "yaw": 0.7, "scale": 1.0, "seed": 0},
			{"variant": "b", "pos": [-4.0, 0.5, 0.0], "yaw": -1.9, "scale": 0.8, "seed": 1},
			{"variant": "a", "pos": [0.0, -2.0, 0.0], "yaw": 0.4, "scale": 1.25, "seed": 2},
		],
	}
	var bz_path := _scratch_json("foreign_blender.json")
	_write_json(bz_path, JSON.stringify(bz_doc))

	# (a) open_doc fails closed and hands back nothing.
	var opened = ScatterCore.open_doc(bz_path)
	if typeof(opened) != TYPE_DICTIONARY:
		problems.append("[foreign] open_doc did not return a Dictionary for a blender_zup doc")
		return
	if bool(opened.get("ok", false)):
		problems.append("[foreign] open_doc ACCEPTED a frame='blender_zup' doc (must fail closed)")
	if not String(opened.get("error", "")).contains("frame"):
		problems.append("[foreign] open_doc refusal does not name the frame: '%s'" % opened.get("error", ""))
	if not (opened.get("doc", null) is Dictionary) or not (opened["doc"] as Dictionary).is_empty():
		problems.append("[foreign] open_doc returned a non-empty doc on refusal (a caller could adopt it)")

	# A live session with real content: one stamp, a palette, a GODOT-frame region.
	var s := SplatStudio.new()
	root.add_child(s)
	var parent := Node3D.new()
	root.add_child(parent)
	s.set_carpet_parent(parent)
	s.set_variants([{"id": "a", "path": TINY_A, "point_count": 5}])
	s.set_region({"min": [-3.0, -3.0], "max": [3.0, 3.0], "ground_y": 0.0})
	s.commit_stamp(Vector3(1.0, 0.0, 2.0), "a", 0.3, 1.1)
	var ops_before := s.op_count()
	var kids_before := parent.get_child_count()
	if ops_before != 1 or kids_before != 1:
		problems.append("[foreign] fixture session wrong (ops=%d kids=%d, want 1/1)" % [ops_before, kids_before])
	var before_path := _scratch_json("foreign_before.json")
	if not s.save_to(before_path):
		problems.append("[foreign] fixture save_to failed")
	var before := FileAccess.get_file_as_string(before_path)
	if not before.contains('"instances"') or before.contains('"instances": []'):
		problems.append("[foreign] fixture save has no instances — the comparison would be vacuous")

	# (b)+(c)+(e): every unre-emittable header is refused AND changes nothing.
	var refuse_cases := [
		[bz_path, "blender_zup"],
		# Each of these has exactly ONE fault, so the label names what was refused.
		[_write_foreign(bz_doc, {"frame": "godot"}, ["schema"], "foreign_noschema.json"), "no-schema"],
		[_write_foreign(bz_doc, {"schema": "splat_carpet 2", "frame": "godot"}, [],
				"foreign_schema2.json"), "schema-2"],
		[_write_foreign(bz_doc, {}, ["frame"], "foreign_noframe.json"), "no-frame"],
	]
	for c in refuse_cases:
		var p: String = c[0]
		var label: String = c[1]
		if s.load_from(p):
			problems.append("[foreign] load_from ACCEPTED a %s doc (must fail closed)" % label)
		if s.op_count() != ops_before:
			problems.append("[foreign] %s: refused load changed op_count %d -> %d" % [label, ops_before, s.op_count()])
		if parent.get_child_count() != kids_before:
			problems.append("[foreign] %s: refused load changed carpet children %d -> %d (instances destroyed)" % [
					label, kids_before, parent.get_child_count()])
		var after_path := _scratch_json("foreign_after.json")
		if not s.save_to(after_path):
			problems.append("[foreign] %s: save_to after the refused load failed" % label)
		var after := FileAccess.get_file_as_string(after_path)
		if after != before:
			problems.append(("[foreign] %s: save_to after a REFUSED load re-emitted a DIFFERENT "
					+ "doc — the session was corrupted by the refusal:\n%s") % [label, after])
	s.queue_free()
	parent.queue_free()

	# (d) the refusal is EDITOR-scoped: the same blender_zup carpet still loads (and
	# converts) through CarpetLoader, the one documented conversion site.
	var lp := Node3D.new()
	root.add_child(lp)
	var lr := CarpetLoader.load_carpet(bz_path, lp)
	if not bool(lr.get("ok", false)):
		problems.append("[foreign] CarpetLoader REJECTED the blender_zup carpet: %s — the studio "
				% lr.get("error", "?") + "refusal must not make Blender carpets unloadable")
	elif (lr["nodes"] as Array).size() != 3:
		problems.append("[foreign] CarpetLoader loaded %d/3 blender_zup instances" % (lr["nodes"] as Array).size())
	lp.free()
	RelightPass.clear_materials()

	if problems.size() == n0:
		print("[splat-studio][foreign] blender_zup/bad-schema docs refused by open_doc + load_from, "
				+ "session intact, save_to still writes the author's carpet, CarpetLoader still loads it OK")


# ─── 19b. FAIL CLOSED on a GODOT-frame INSTANCES-ONLY carpet (item 1, the other half) ──
# The frame guard above closed one spelling of the destroy and left the majority spelling
# WIDE OPEN: a carpet with a perfect `{"schema":"splat_carpet 1","frame":"godot"}` header and
# no `studio` block. That is what `carpet_perf.gd` writes and what a human hand-authors, and
# `open_doc` used to declare it `integrity:true` ("a hand-authored instances.json is trivially
# integral") — so `load_from` adopted it and reproduced the whole original destroy:
# `load_from` true, 0 children spawned, the AUTHOR'S LIVE SESSION zeroed (ops 2 -> 0,
# children 5 -> 0, materials 5 -> 0) before any save, and `save_to` over the same path then
# writing `instances: []`. Verified victims: `perf_carpet_baseline` 1 -> 0 instances,
# `perf_carpet_budget` 9 -> 0.
#
# The predicate is REPLAYABILITY, not the frame: the studio edits an op list, and a document
# with no ops has nothing for it to edit — every instance would be dropped on the way in and
# an empty carpet written on the way out. Refusing is honest; it is not a capability
# regression, because the studio never could EDIT such a carpet. (d) below pins that they
# remain fully loadable through `carpet_loader`.
func _check_instances_only_fail_closed(problems: Array[String]) -> void:
	var n0 := problems.size()

	# A real godot-frame instances-only carpet, 9 instances — the perf_carpet_budget shape.
	var insts: Array = []
	for i in 9:
		insts.append({"variant": "a" if i % 2 == 0 else "b", "pos": [float(i), 0.0, 1.5],
				"yaw": 0.1 * i, "scale": 1.0 + 0.01 * i})
	var io_doc := {
		"schema": "splat_carpet 1",
		"frame": "godot",
		"region": {"min": [-8.0, -8.0], "max": [8.0, 8.0], "ground_y": 0.0},
		"variants": [{"id": "a", "path": TINY_A}, {"id": "b", "path": TINY_B}],
		"instances": insts,
	}
	var io_path := _scratch_json("instances_only.json")
	_write_json(io_path, JSON.stringify(io_doc))
	var source_before := FileAccess.get_file_as_string(io_path)

	# (a) open_doc stays a READER (ok:true — it is a diagnostic) but must report integrity
	# HONESTLY: an EMPTY replay does not match a 9-element instances[].
	var opened = ScatterCore.open_doc(io_path)
	if not bool(opened.get("ok", false)):
		problems.append("[instances-only] open_doc refused a valid godot-frame carpet: %s"
				% opened.get("error", "?"))
	if bool(opened.get("integrity", false)):
		problems.append(("[instances-only] open_doc claims integrity:true for a doc whose "
				+ "replay is EMPTY and whose instances[] holds %d — that claim is what let "
				+ "load_from destroy it") % (io_doc["instances"] as Array).size())
	if (opened.get("replayed", []) as Array).size() != 0:
		problems.append("[instances-only] open_doc replayed something from a doc with no strokes")

	# A live session with REAL content: 2 ops, several spawned children, bound materials.
	var s := SplatStudio.new()
	root.add_child(s)
	var parent := Node3D.new()
	root.add_child(parent)
	s.set_carpet_parent(parent)
	s.set_ground_y(0.0)
	s.set_variants([{"id": "a", "path": TINY_A, "point_count": 5}])
	s.set_region({"min": [-3.0, -3.0], "max": [3.0, 3.0], "ground_y": 0.0})
	s.commit_stamp(Vector3(1.0, 0.0, 2.0), "a", 0.3, 1.1)
	s.commit_stamp(Vector3(-1.0, 0.0, 0.5), "a", -0.2, 0.9)
	var ops_before := s.op_count()
	var kids_before := parent.get_child_count()
	var mats_before := RelightPass._material_count
	if ops_before != 2 or kids_before != 2 or mats_before <= 0:
		problems.append("[instances-only] fixture session wrong (ops=%d kids=%d mats=%d, want 2/2/>0)"
				% [ops_before, kids_before, mats_before])
	var before_path := _scratch_json("instances_only_before.json")
	if not s.save_to(before_path):
		problems.append("[instances-only] fixture save_to failed")
	var before := FileAccess.get_file_as_string(before_path)
	if not before.contains('"instances"') or before.contains('"instances": []'):
		problems.append("[instances-only] fixture save has no instances — comparison would be vacuous")

	# (b) load_from REFUSES it, and (c) the session is untouched — ops, children, materials
	# and the bytes save_to writes. These four are the assertions the mutation flips.
	if s.load_from(io_path):
		problems.append("[instances-only] load_from ACCEPTED an instances-only carpet (must fail closed)")
	if s.op_count() != ops_before:
		problems.append("[instances-only] refused load changed op_count %d -> %d" % [ops_before, s.op_count()])
	if parent.get_child_count() != kids_before:
		problems.append("[instances-only] refused load changed carpet children %d -> %d (session destroyed)"
				% [kids_before, parent.get_child_count()])
	if RelightPass._material_count != mats_before:
		problems.append("[instances-only] refused load changed _material_count %d -> %d"
				% [mats_before, RelightPass._material_count])
	var after_path := _scratch_json("instances_only_after.json")
	if not s.save_to(after_path):
		problems.append("[instances-only] save_to after the refused load failed")
	if FileAccess.get_file_as_string(after_path) != before:
		problems.append(("[instances-only] save_to after a REFUSED load re-emitted a DIFFERENT "
				+ "doc — the session was corrupted:\n%s") % FileAccess.get_file_as_string(after_path))
	# ...and the foreign carpet itself is byte-unchanged: nothing wrote through _doc_path.
	if FileAccess.get_file_as_string(io_path) != source_before:
		problems.append("[instances-only] the refused carpet file itself was MODIFIED")
	s.queue_free()
	parent.queue_free()

	# (d) editor-scoped, exactly like the blender_zup half: carpet_loader still loads all 9.
	var lp := Node3D.new()
	root.add_child(lp)
	var lr := CarpetLoader.load_carpet(io_path, lp)
	if not bool(lr.get("ok", false)):
		problems.append("[instances-only] CarpetLoader REJECTED it: %s — the studio refusal must "
				% lr.get("error", "?") + "not make instances-only carpets unusable")
	elif (lr["nodes"] as Array).size() != 9:
		problems.append("[instances-only] CarpetLoader loaded %d/9 instances" % (lr["nodes"] as Array).size())
	lp.free()
	RelightPass.clear_materials()

	# (e) OVER-REFUSAL control: the same instances, but WITH the studio block that produced
	# them, must still load. Otherwise "refuse when integrity is false" could be satisfied by
	# refusing everything, and the studio's own save/load round-trip would be broken.
	var own_ops: Array = [
		{"tool": "stamp", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "a"},
		{"tool": "stamp", "pos": [2.0, 0.0, 1.0], "yaw": 0.5, "scale": 1.2, "variant": "a"},
	]
	var own_doc := ScatterCore.build_doc([{"id": "a", "path": TINY_A, "point_count": 5}],
			own_ops, 17, {"min": [-3.0, -3.0], "max": [3.0, 3.0], "ground_y": 0.0})
	var own_path := _scratch_json("instances_only_own.json")
	if not ScatterCore.save_doc(own_doc, own_path):
		problems.append("[instances-only] could not save the studio's own doc")
	var s2 := SplatStudio.new()
	root.add_child(s2)
	var p2 := Node3D.new()
	root.add_child(p2)
	s2.set_carpet_parent(p2)
	s2.set_ground_y(0.0)
	if not s2.load_from(own_path):
		problems.append("[instances-only] load_from REFUSED the studio's OWN saved doc — the "
				+ "integrity guard is over-refusing (it must only refuse UNREPLAYABLE docs)")
	elif s2.op_count() != own_ops.size():
		problems.append("[instances-only] own doc loaded with %d ops, want %d"
				% [s2.op_count(), own_ops.size()])
	s2.queue_free()
	p2.queue_free()
	RelightPass.clear_materials()

	if problems.size() == n0:
		print("[splat-studio][instances-only] godot-frame instances-only carpet: open_doc reports "
				+ "integrity:false, load_from refuses, session + source bytes intact, CarpetLoader "
				+ "still loads all 9, and the studio's own replayable doc still loads OK")


# ─── 19d. DRIFT: a doc THIS EDITOR authored, one saved instance hand-nudged afterward
# (round-3 fix — the over-refusal this task exists to remove) ──────────────────────────────
# Distinct from 19b's instances-only doc: this one carries a REAL `studio` block — the exact
# two stamps that produced it — so its replay is NON-EMPTY. `integrity` is still false (same
# `_instances_match` predicate as 19b: the saved `instances[0].pos` was nudged by hand after
# saving, so it no longer byte-matches the replay), but the harm is NOT the same as 19b: there
# the replay is empty and every instance would be dropped; here the replay IS the carpet, and
# `_rebuild()` reconstructs it correctly. A cut of `load_from` that refuses on ANY
# `integrity == false` (which is what round 1/2 shipped) cannot tell these two apart — it
# refuses this doc too, and every previously-saved studio doc becomes unopenable the day
# `apply_ops`/`fill_region`/the RNG changes, even though nothing here is actually lost. This
# must now LOAD (ops/children restored from the replay); the WARNING half (that the hand-edit
# is being discarded, not silently) is asserted by
# `test_blender_carpet_export::test_splat_studio_drifted_instances_logs_a_warning`, which
# subprocesses this harness and greps its stderr — same split as 19c (GDScript cannot observe
# its own `push_warning`).
func _check_drifted_studio_doc_loads_and_warns(problems: Array[String]) -> void:
	var n0 := problems.size()
	var ops: Array = [
		{"tool": "stamp", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": "a"},
		{"tool": "stamp", "pos": [2.0, 0.0, 1.0], "yaw": 0.5, "scale": 1.2, "variant": "a"},
	]
	var doc := ScatterCore.build_doc([{"id": "a", "path": TINY_A, "point_count": 5}],
			ops, 23, {"min": [-3.0, -3.0], "max": [3.0, 3.0], "ground_y": 0.0})
	# Hand-nudge ONE saved instance's pos. The `studio` block (the strokes) is left
	# untouched, so the replay stays the real 2-stamp carpet; only the flat `instances[]`
	# now disagrees with it — this IS drift, not an empty replay.
	var insts: Array = doc["instances"]
	var nudged: Dictionary = (insts[0] as Dictionary).duplicate(true)
	var pos: Array = (nudged["pos"] as Array).duplicate()
	pos[0] = float(pos[0]) + 5.0
	nudged["pos"] = pos
	insts[0] = nudged
	doc["instances"] = insts
	var drift_path := _scratch_json("drifted_studio.json")
	if not _write_json(drift_path, JSON.stringify(doc)):
		problems.append("[drift] could not write the drifted fixture doc")
		return

	# Sanity on the fixture itself: open_doc must see a NON-EMPTY replay that disagrees with
	# the saved instances[] — otherwise this isn't testing drift, it's testing 19b again.
	var opened = ScatterCore.open_doc(drift_path)
	if not bool(opened.get("ok", false)):
		problems.append("[drift] open_doc refused a valid drifted doc: %s" % opened.get("error", "?"))
	if bool(opened.get("integrity", false)):
		problems.append("[drift] open_doc claims integrity:true for a doc whose instances[0].pos was hand-nudged")
	if (opened.get("replayed", []) as Array).size() != ops.size():
		problems.append(("[drift] open_doc's replay is not the %d-stamp carpet this doc actually "
				+ "authored — the fixture is vacuous") % ops.size())

	var s := SplatStudio.new()
	root.add_child(s)
	var parent := Node3D.new()
	root.add_child(parent)
	s.set_carpet_parent(parent)
	s.set_ground_y(0.0)
	if not s.load_from(drift_path):
		problems.append("[drift] load_from REFUSED a doc with a real, replayable studio block "
				+ "just because its saved instances[] drifted — this is the over-refusal the "
				+ "round-3 fix removes (drift must LOAD, warned, not be refused)")
	elif s.op_count() != ops.size():
		problems.append("[drift] drifted doc loaded with %d ops, want %d" % [s.op_count(), ops.size()])
	elif parent.get_child_count() != ops.size():
		problems.append("[drift] drifted doc loaded %d children, want %d"
				% [parent.get_child_count(), ops.size()])
	s.queue_free()
	parent.queue_free()
	RelightPass.clear_materials()

	if problems.size() == n0:
		print("[splat-studio][drift] a doc this editor authored, with one saved instance "
				+ "hand-nudged afterward, LOADS (ops/children restored from the replay) instead "
				+ "of being refused — see the paired pytest test for the warning")


# ─── 19c. Absent `instances` (G2, round-2 hardening) ──────────────────────────────
# A doc with NO `studio` block AND NO `instances` key at all — not `null`, not `{}`, just
# absent — passes `open_doc`'s integrity check HONESTLY (an empty replay matches the
# defaulted-empty `instances`, per `Dictionary.get`'s default-for-absent-key semantics), so
# `load_from` does NOT refuse it — that is correct, refusing would also break re-opening a
# legitimately empty studio session. What this checks is the BEHAVIORAL half only: adoption
# still proceeds (returns true) and still clears whatever was live. The WARNING half (that
# this is no longer silent) cannot be observed from GDScript — see
# `test_blender_carpet_export.py::test_splat_studio_absent_instances_logs_a_warning`, which
# subprocesses this harness and greps its stderr for the push_warning this scratch path name
# is chosen to make unambiguous.
func _check_absent_instances_clears_session(problems: Array[String]) -> void:
	var n0 := problems.size()
	var absent_path := _scratch_json("absent_instances.json")
	_write_json(absent_path, '{"schema":"splat_carpet 1","frame":"godot","variants":[]}')

	var s := SplatStudio.new()
	root.add_child(s)
	var parent := Node3D.new()
	root.add_child(parent)
	s.set_carpet_parent(parent)
	s.set_variants([{"id": "a", "path": TINY_A, "point_count": 5}])
	s.commit_stamp(Vector3(0.0, 0.0, 0.0), "a", 0.0, 1.0)
	s.commit_stamp(Vector3(1.0, 0.0, 0.0), "a", 0.0, 1.0)
	if s.op_count() != 2 or parent.get_child_count() != 2:
		problems.append("[absent-instances] fixture session wrong (ops=%d kids=%d, want 2/2)"
				% [s.op_count(), parent.get_child_count()])

	if not s.load_from(absent_path):
		problems.append("[absent-instances] load_from returned false for a doc with an absent "
				+ "`instances` key — it should be ACCEPTED (an honest empty replay), just logged")
	if s.op_count() != 0:
		problems.append("[absent-instances] session not cleared: op_count=%d, want 0" % s.op_count())
	if parent.get_child_count() != 0:
		problems.append("[absent-instances] session not cleared: children=%d, want 0" % parent.get_child_count())
	s.queue_free()
	parent.queue_free()

	if problems.size() == n0:
		print("[splat-studio][absent-instances] doc with no `instances` key adopts (not refused) "
				+ "and clears the prior session OK — see the paired pytest test for the warning")


# ─── T1. String()-constructor hazard: hostile non-string id/variant/tool/path ────────
# `String(5)` / `String([])` / `String({})` / `String(null)` RAISE (SCRIPT ERROR, call aborted
# with no diagnostic). Every doc-controlled string read must TYPE-GUARD instead. Contract
# asserted here: open_doc -> {ok:false} naming the field; apply_ops/build_doc/budget/
# pick_variant never abort and never coerce a non-string into a matching id; load_from -> false.
# The "no SCRIPT ERROR" half is enforced by a counting Logger (OS.add_logger): a typed-return leaf
# that aborts hands its caller the typed default (""/[]), indistinguishable from a correct skip, so
# result asserts alone cannot see it. The Logger counts ERROR_TYPE_SCRIPT across the whole block.
class _ScriptErrCounter extends Logger:
	var count := 0
	var last := ""
	func _log_error(function: String, file: String, line: int, code: String, rationale: String, editor_notify: bool, error_type: int, script_backtraces: Array) -> void:
		if error_type == Logger.ERROR_TYPE_SCRIPT:
			count += 1
			last = "%s:%d %s %s" % [file, line, code, rationale]


func _check_string_ctor_guard(problems: Array[String]) -> void:
	var n0 := problems.size()
	var logger := _ScriptErrCounter.new()
	OS.add_logger(logger)
	_check_string_ctor_guard_body(problems)
	OS.remove_logger(logger)
	if logger.count != 0:
		problems.append("[t1] %d SCRIPT ERROR(s) during the String()-guard block (aborted leaf?) — last: %s" % [logger.count, logger.last])
	if problems.size() == n0:
		print("[splat-studio][t1] non-string id/variant/tool/path fail closed, never coerced, 0 SCRIPT ERROR (Logger-counted) OK")


# ─── T12. float()/int() ctor hazard on doc-controlled weight / point_count ───────────
# float("abc") / int(true) coerce silently (or raise for Array/Dict/null). Convention = the
# id/path one: the variant entry is DROPPED (never coerced). Logger-counted, same as T1.
func _check_numeric_ctor_guard(problems: Array[String]) -> void:
	var n0 := problems.size()
	var logger := _ScriptErrCounter.new()
	OS.add_logger(logger)
	var bads := ["\"abc\"", "\"1\"", "true", "false", "[]", "[1]", "{}", "null"]
	for b in bads:
		for key in ["weight", "point_count"]:
			var v = JSON.parse_string('{"id":"h","path":"","%s":%s}' % [key, b])
			var good = {"id": "g", "path": "", "point_count": 3, "weight": 2.0}
			var s := SplatStudio.new()
			s.set_variants([v, good])
			var got: Array = s._variants
			if got.size() != 1 or String(got[0].get("id", "")) != "g":
				problems.append("[t12] hostile %s=%s not dropped (kept %d entries)" % [key, b, got.size()])
			s.free()
	# Direct _variants (bypassing normalize): point_counts() must not coerce/raise.
	var s2 := SplatStudio.new()
	s2._variants = [{"id": "x", "point_count": "abc"}, {"id": "y", "point_count": true}, {"id": "z", "point_count": 7.0}]
	var pc := s2.point_counts()
	if int(pc.get("x", -1)) != 0 or int(pc.get("y", -1)) != 0 or int(pc.get("z", -1)) != 7:
		problems.append("[t12] point_counts() coerced hostile point_count: %s" % str(pc))
	s2.free()
	# Valid JSON-float numbers are kept and weight stays a float.
	var s3 := SplatStudio.new()
	s3.set_variants([JSON.parse_string('{"id":"k","path":"","weight":2,"point_count":5}')])
	if s3._variants.size() != 1 or float(s3._variants[0]["weight"]) != 2.0 or int(s3.point_counts().get("k", -1)) != 5:
		problems.append("[t12] valid numeric weight/point_count rejected or mangled")
	s3.free()
	OS.remove_logger(logger)
	if logger.count != 0:
		problems.append("[t12] %d SCRIPT ERROR(s) during numeric-guard block — last: %s" % [logger.count, logger.last])
	if problems.size() == n0:
		print("[splat-studio][t12] hostile weight/point_count dropped, never coerced, 0 SCRIPT ERROR (Logger-counted) OK")


func _check_string_ctor_guard_body(problems: Array[String]) -> void:
	var bads := ["5", "[]", "{}", "null", "true", "[\"a\"]"]
	# 1. open_doc: hostile id / variant / tool / path anywhere in the doc -> ok:false + diagnostic.
	var bodies := []
	for b in bads:
		bodies.append(['variants id=%s' % b, _hdr('"variants":[{"id":%s,"path":"x"}],"instances":[]' % b)])
		bodies.append(['variants path=%s' % b, _hdr('"variants":[{"id":"a","path":%s}],"instances":[]' % b)])
		bodies.append(['instances variant=%s' % b, _hdr('"instances":[{"variant":%s,"pos":[0,0,0]}]' % b)])
		bodies.append(['stroke tool=%s' % b, _hdr('"studio":{"strokes":[{"tool":%s}]}' % b)])
		bodies.append(['stamp variant=%s' % b, _hdr('"studio":{"strokes":[{"tool":"stamp","pos":[0,0,0],"variant":%s}]}' % b)])
		bodies.append(['fill cfg variants id=%s' % b, _hdr('"studio":{"strokes":[{"tool":"fill","cfg":{"variants":[{"id":%s}]}}]}' % b)])
	var idx := 0
	for c in bodies:
		var p := _scratch_json("t1_open_%d.json" % idx)
		idx += 1
		_write_json(p, String(c[1]))
		var r = ScatterCore.open_doc(p)
		if typeof(r) != TYPE_DICTIONARY:
			problems.append("[t1] open_doc aborted/non-dict for %s" % c[0])
			continue
		if bool(r.get("ok", true)):
			problems.append("[t1] open_doc ok:true on hostile doc (%s) — must fail closed" % c[0])
		elif String(r.get("error", "")).is_empty():
			problems.append("[t1] open_doc failed without a diagnostic (%s)" % c[0])
		var s := SplatStudio.new()
		root.add_child(s)
		if s.load_from(p):
			problems.append("[t1] load_from returned true on hostile doc (%s)" % c[0])
		s.queue_free()

	# 2. apply_ops: hostile tool/variant must SKIP (empty result), never abort or coerce-match.
	for b in bads:
		var v = JSON.parse_string(b)
		var ops_cases := [
			[{"tool": v}],
			[{"tool": "stamp", "pos": [0.0, 0.0, 0.0], "yaw": 0.0, "scale": 1.0, "variant": v}],
		]
		for ops in ops_cases:
			var got = ScatterCore.apply_ops(ops, 1)
			if typeof(got) != TYPE_ARRAY or not (got as Array).is_empty():
				problems.append("[t1] apply_ops did not skip hostile op %s -> %s" % [str(ops), str(got)])
			# Abort sentinel: a SCRIPT ERROR inside apply_ops returns an EMPTY array (indistinguishable
			# from "skipped"), so also require a VALID stamp placed AFTER the hostile op to survive.
			var good := {"tool": "stamp", "pos": [1.0, 0.0, 2.0], "yaw": 0.0, "scale": 1.0, "variant": "ok"}
			var got2 = ScatterCore.apply_ops(ops + [good], 1)
			if typeof(got2) != TYPE_ARRAY or (got2 as Array).size() != 1:
				problems.append("[t1] apply_ops aborted/dropped the valid op after hostile %s -> %s" % [str(ops), str(got2)])
		# pick_variant / build_doc / budget with hostile ids: no abort, no coerced match.
		var rng := RandomNumberGenerator.new()
		rng.seed = 1
		var pv = ScatterCore.pick_variant([{"id": v, "weight": 1.0}], rng)
		if typeof(pv) != TYPE_STRING or pv != "":
			problems.append("[t1] pick_variant coerced hostile id %s -> '%s'" % [b, str(pv)])
		ScatterCore.build_doc([{"id": v, "path": "x"}, "junk"], [], 1)
		var bud = ScatterCore.budget([{"variant": v}], {"5": 7, "": 3})
		if int(bud) != 0:
			problems.append("[t1] budget coerced hostile variant %s -> %s (want 0)" % [b, str(bud)])
	# 3. SplatStudio direct entry points (palette / stamp) with hostile ids.
	var st := SplatStudio.new()
	root.add_child(st)
	for b in bads:
		var v = JSON.parse_string(b)
		st.set_variants([{"id": v, "path": TINY_A}, {"id": "ok", "path": v}, {"id": "good", "path": TINY_A}])
		st.point_counts()
		var kept := []
		for e in st._variants:
			kept.append(e.get("id", ""))
		if not kept.has("good") or kept.size() != 1:
			problems.append("[t1] set_variants with hostile %s: surviving ids %s, want exactly [good]" % [b, str(kept)])
	st.queue_free()
	# _instances_match path: hostile saved variant must be a mismatch, not an abort.
	for b in bads:
		var v = JSON.parse_string(b)
		if ScatterCore._instances_match([{"variant": "5", "id": 0, "pos": Vector3.ZERO}], [{"variant": v, "id": 0, "pos": [0, 0, 0]}]):
			problems.append("[t1] _instances_match coerced hostile variant %s into a match" % b)


# `base` with `patch` merged over it and `erase_keys` removed, written to this run's
# scratch path for `name` (see `_scratch_json`). Returns the path. Used to mint one-fault
# header variants of a valid carpet.
func _write_foreign(base: Dictionary, patch: Dictionary, erase_keys: Array, name: String) -> String:
	var d := base.duplicate(true)
	d.merge(patch, true)
	for k in erase_keys:
		d.erase(k)
	var p := _scratch_json(name)
	_write_json(p, JSON.stringify(d))
	return p


# ─── helpers ──────────────────────────────────────────────────────────────────────

# Deep compare two instance lists on the loader-relevant fields. id is part of the
# contract so identity round-trips too.
func _instances_equal(a: Array, b: Array) -> bool:
	if a.size() != b.size():
		return false
	for i in a.size():
		var x: Dictionary = a[i]
		var y: Dictionary = b[i]
		if String(x.get("variant", "")) != String(y.get("variant", "")):
			return false
		if int(x.get("id", -1)) != int(y.get("id", -1)):
			return false
		var px: Vector3 = x["pos"]
		var py_arr = y.get("pos", null)
		var py: Vector3
		if py_arr is Array:
			py = Vector3(float(py_arr[0]), float(py_arr[1]), float(py_arr[2]))
		else:
			py = py_arr
		if (px - py).length_squared() > 1e-9:
			return false
		if absf(float(x.get("yaw", 0.0)) - float(y.get("yaw", 0.0))) > 1e-9:
			return false
		if absf(float(x.get("scale", 1.0)) - float(y.get("scale", 1.0))) > 1e-9:
			return false
	return true


# A per-RUN `user://` scratch path (see the _pid block at the top). Recorded for cleanup.
# EVERY scratch file in this harness comes from here or from the three TINY_* fixtures, so
# there is one place a fixed name could ever be reintroduced — and
# test_blender_carpet_export::test_splat_studio_user_paths_are_ALL_per_process fails if it is.
func _scratch_json(name: String) -> String:
	var p := "user://splat_studio_%d_%s" % [_pid, name]
	if not _scratch.has(p):
		_scratch.append(p)
	return p


func _write_json(path: String, text: String) -> bool:
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f == null:
		return false
	f.store_string(text)
	f.close()
	return true


# Wraps a raw JSON doc BODY in the valid header open_doc requires, so a hostile-body case
# reaches the studio/instances code it is meant to exercise instead of stopping at the
# header check. `body` is the inner "key":value list, with no braces.
func _hdr(body: String) -> String:
	return '{"schema":"splat_carpet 1","frame":"godot",%s}' % body


# Minimal valid `splat_relight_schema 1` PLY (mirrors carpet_smoke's fixture).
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
		body.put_float(i * 0.1)
		body.put_float(0.0)
		body.put_float(0.0)
		body.put_float(-3.0)
		body.put_float(-3.0)
		body.put_float(-3.0)
		body.put_float(1.0)
		body.put_float(0.0)
		body.put_float(0.0)
		body.put_float(0.0)
		body.put_float(0.0)
		var alb := albedo_base + i * 0.01
		body.put_float(alb)
		body.put_float(alb)
		body.put_float(alb)
		body.put_float(0.0)
		body.put_float(0.0)
		body.put_float(1.0)
		body.put_float(0.5)
		body.put_float(0.0)
		body.put_u8(1)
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
	for p in [TINY_A, TINY_B, TINY_C]:
		DirAccess.remove_absolute(p)
	# splat_studio.gd `_rebuild` writes its scratch autosave under this same PID (product code,
	# one file per process); this smoke is that process, so it owns and removes the file.
	DirAccess.remove_absolute("user://splat_studio_%d_autosave.json" % _pid)
	print("SPLAT_STUDIO_RESULT %s" % ("PASS" if ok else "FAIL"))
	quit(0 if ok else 1)
