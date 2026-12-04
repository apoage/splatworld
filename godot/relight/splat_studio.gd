@tool
extends Node
class_name SplatStudio

# M4 task 4 — Splat Studio interactive tool belt (4b). Owns the op-model editing
# session on top of ScatterCore (4a) and rebuilds the carpet via CarpetLoader +
# resync_materials when an op commits. Self-contained: builds its own CanvasLayer +
# panel in _ready() so it instantiates headless cleanly without forcing a viewer
# edit. The factory gate is "constructs headless" (check 11) + Fill/Stamp wired;
# Paint-drag and Nudge mouse ergonomics are a clean follow-up slice (functional
# via commit_* methods, but no interactive drag loop in this build).
#
# Lifecycle: caller parents this Node into a scene that has a viewport, then calls
# set_carpet_parent() with the Node3D that owns the spawned GaussianSplatNodes,
# set_variants() with the palette, and the commit_* methods to author strokes.
# save_to()/load_from() round-trip the doc (with the embedded `studio` block).

const ScatterCore = preload("res://relight/scatter_core.gd")
const CarpetLoader = preload("res://relight/carpet_loader.gd")
const RelightPlyLoader = preload("res://relight/relight_ply_loader.gd")

const TOOLS := ["fill", "stamp", "paint", "nudge", "delete"]

# Studio session state (the editable source of truth).
var _master_seed: int = 7
var _ops: Array = []                       # ordered op list (the strokes)
var _variants: Array = []                  # palette: [{id, path, point_count, weight}]
var _region: Dictionary = {}               # optional region metadata
var _ground_y: float = 0.0
var _doc_path: String = ""
var _carpet_parent: Node = null            # Node3D that owns the GaussianSplatNodes

# `user://` is ONE directory shared by every Godot process on the machine. This is PRODUCT
# code (not a test harness), so a fixed scratch name under it is a real cross-instance
# collision, not just a test-fixture race: two Splat Studio sessions running concurrently
# (e.g. `splat_studio_smoke.gd` launched twice, or a user session alongside a gate run) wrote
# through the SAME `user://splat_studio_autosave.json`, and `_rebuild` would then load back
# whichever process wrote last (or a partial write) — observed as `[carpet] user://
# splat_studio_autosave.json: not a JSON object` failures inside `_rebuild`'s own load_carpet
# call. PID-suffixing makes that structurally impossible; see `_rebuild` below.
var _pid: int = OS.get_process_id()

# Tool state.
var _active_tool: String = "fill"

# UI refs (built lazily in _ready; safe no-op if there's no viewport).
var _panel_root: Control
var _ui: Dictionary = {}


func _ready() -> void:
	_build_panel()


func _exit_tree() -> void:
	# Close the theoretical CarpetLoader._resync_state instance_id-reuse window on
	# teardown: free this studio's cache entry so a recycled id can't cache-hit a stale
	# ordered-resource order. (The window is latent — _rebuild already forget_resyncs on
	# every commit — but this makes a studio queue_free() self-cleaning too.)
	if _carpet_parent != null:
		CarpetLoader.forget_resync(_carpet_parent)


# ─── session wiring ───────────────────────────────────────────────────────────────

# The Node3D that owns spawned GaussianSplatNodes. _rebuild frees + respawns its
# GaussianSplatNode children on each commit; non-splat children are left untouched.
func set_carpet_parent(p: Node) -> void:
	_carpet_parent = p


# `ground_y` is a fill/paint convention; stamp may set any finite pos.y.
func set_ground_y(y: float) -> void:
	_ground_y = y


func set_region(region: Dictionary) -> void:
	_region = region.duplicate(true)


# Palette: [{id, path, point_count?, weight?}]. point_count is loaded lazily if absent
# (cached so the budget meter doesn't reload multi-million-splat plys per tick); weight
# defaults to 1.0. Rejects duplicate ids (the loader resolves dup ids last-write-wins,
# silently mis-binding materials) and guards a missing `path` (used to raise on direct
# key access). See _normalize_variants for the @tool editor-load guard.
func set_variants(variants: Array) -> void:
	_variants = _normalize_variants(variants.duplicate(true))


# Normalize a variants[] list: drop non-objects, reject duplicate ids (loader resolves
# dup ids last-write-wins -> silent material mis-bind), guard a missing `path` (a direct
# v["path"] used to raise "Invalid access to key"), cache point_count, default weight.
# Under @tool / in the editor, do NOT parse multi-million-splat .vply on the editor
# thread (hangs the editor) — point_count stays 0 there, which is correct (no live carpet
# in the editor). Returns a fresh clean list (caller's array is not mutated in place).
func _normalize_variants(vs: Array) -> Array:
	var out: Array = []
	var seen: Dictionary = {}
	for v in vs:
		if not (v is Dictionary):
			continue
		# Non-string id/path (hostile set_variants / palette): drop the entry, never coerce.
		if (v.has("id") and not (v["id"] is String)) or (v.has("path") and not (v["path"] is String)):
			push_warning("[splat-studio] variant dropped: 'id'/'path' must be strings (got %s / %s)" % [
					type_string(typeof(v.get("id", ""))), type_string(typeof(v.get("path", "")))])
			continue
		# Non-numeric / non-finite weight or point_count (T12): float("abc")/int(true) would
		# coerce or raise. Same convention as id/path above: drop the entry, never coerce.
		if (v.has("weight") and not _is_finite_num(v["weight"])) \
				or (v.has("point_count") and not _is_finite_num(v["point_count"])):
			push_warning("[splat-studio] variant dropped: 'weight'/'point_count' must be finite numbers (got %s / %s)" % [
					type_string(typeof(v.get("weight", 0))), type_string(typeof(v.get("point_count", 0)))])
			continue
		var vid := ScatterCore._sf(v, "id")
		if not vid.is_empty() and seen.has(vid):
			push_warning("[splat-studio] duplicate variant id '%s' ignored" % vid)
			continue
		if not vid.is_empty():
			seen[vid] = true
		var p := ScatterCore._sf(v, "path")
		if not v.has("point_count"):
			if not Engine.is_editor_hint() and not p.is_empty():
				var res = RelightPlyLoader.load(p)
				v["point_count"] = int(res.point_count) if res != null else 0
			else:
				v["point_count"] = 0
		v["weight"] = float(v.get("weight", 1.0))
		out.append(v)
	return out


# True iff x is a TYPE_INT / TYPE_FLOAT (bool, String, Array, Dictionary, null all rejected) and finite.
static func _is_finite_num(x) -> bool:
	var t := typeof(x)
	if t == TYPE_INT:
		return true
	return t == TYPE_FLOAT and is_finite(x)


func select_tool(name: String) -> void:
	if TOOLS.has(name):
		_active_tool = name


func reseed(new_seed: int) -> void:
	_master_seed = new_seed
	_rebuild()


# ─── op commits (the tool belt; each is one stroke on the undo stack) ─────────────

# Fill (drag-rect Poisson). `rect_min`/`rect_max` are XZ; `cfg` carries count,
# min_dist, variants+weights, yaw/scale ranges. ground_y is folded in here.
func commit_fill(rect_min: Vector2, rect_max: Vector2, cfg: Dictionary) -> void:
	if not (is_finite(rect_min.x) and is_finite(rect_min.y) \
			and is_finite(rect_max.x) and is_finite(rect_max.y)):
		push_error("[splat-studio] commit_fill rejected non-finite rect")
		return
	var c: Dictionary = cfg.duplicate(true)
	c["min"] = [rect_min.x, rect_min.y]
	c["max"] = [rect_max.x, rect_max.y]
	c["ground_y"] = _ground_y
	_ops.append({"tool": "fill", "cfg": c})
	_rebuild()


# Stamp (single click). `pos` is full 3D — caller decides y (ground_y snap is the
# UI layer's job, not the op's). variant_id defaults to the palette's first entry.
func commit_stamp(pos: Vector3, variant_id: String = "", yaw: float = 0.0,
		scale: float = 1.0) -> void:
	# Reject non-finite values at the entry point: JSON.stringify writes `null` for NaN
	# and `1e99999` for Inf, so a non-finite value would brick the saved doc on reload
	# (apply_ops' _num rejects them, but the WRITE must never produce them either).
	if not (is_finite(pos.x) and is_finite(pos.y) and is_finite(pos.z)) \
			or not is_finite(yaw) or not is_finite(scale):
		push_error("[splat-studio] commit_stamp rejected non-finite pos/yaw/scale")
		return
	var vid := variant_id
	if vid.is_empty() and not _variants.is_empty():
		vid = ScatterCore._sf(_variants[0], "id")
	_ops.append({
		"tool": "stamp",
		"pos": [pos.x, pos.y, pos.z],
		"yaw": yaw,
		"scale": scale,
		"variant": vid,
	})
	_rebuild()


# Paint (path of disc stamps). `path` is an Array of Vector2 XZ centers; the op
# expands to Poisson samples per center along the path (the interactive drag loop
# is the follow-up slice; this method is the headless-exercisable commit).
func commit_paint(path: Array, radius: float, cfg: Dictionary) -> void:
	for c2 in path:
		if not (c2 is Vector2) or not (is_finite((c2 as Vector2).x) and is_finite((c2 as Vector2).y)):
			push_error("[splat-studio] commit_paint rejected non-finite / non-Vector2 path point")
			return
	if not is_finite(radius):
		push_error("[splat-studio] commit_paint rejected non-finite radius")
		return
	var c: Dictionary = cfg.duplicate(true)
	c["ground_y"] = _ground_y
	var p2: Array = []
	for c2 in path:
		p2.append([float((c2 as Vector2).x), float((c2 as Vector2).y)])
	_ops.append({"tool": "paint", "radius": radius, "path": p2, "cfg": c})
	_rebuild()


# Nudge one instance (by stable id) to a new pos. Functional via op model; the
# interactive drag + mouse-pick is the follow-up slice.
func commit_nudge(target_id: int, new_pos: Vector3) -> void:
	if not (is_finite(new_pos.x) and is_finite(new_pos.y) and is_finite(new_pos.z)):
		push_error("[splat-studio] commit_nudge rejected non-finite pos")
		return
	_ops.append({"tool": "nudge", "id": target_id,
			"pos": [new_pos.x, new_pos.y, new_pos.z]})
	_rebuild()


# Delete by stable id.
func commit_delete(target_id: int) -> void:
	_ops.append({"tool": "delete", "id": target_id})
	_rebuild()


# Pop the last op (the head of the undo stack). The op model makes this trivial:
# the layout is the deterministic expansion of the op list, so dropping the last
# op and re-expanding restores the prior instances[] byte-identically.
func undo() -> void:
	if not _ops.is_empty():
		_ops.pop_back()
		_rebuild()


func clear_ops() -> void:
	_ops.clear()
	_rebuild()


func op_count() -> int:
	return _ops.size()


func instances() -> Array:
	return ScatterCore.apply_ops(_ops, _master_seed)


func point_counts() -> Dictionary:
	var pc: Dictionary = {}
	for v in _variants:
		var pcv = v.get("point_count", 0)
		pc[ScatterCore._sf(v, "id")] = int(pcv) if _is_finite_num(pcv) else 0
	return pc


func total_points() -> int:
	return ScatterCore.budget(instances(), point_counts())


# ─── doc persistence ──────────────────────────────────────────────────────────────

func save_to(path: String) -> bool:
	var doc := ScatterCore.build_doc(_variants, _ops, _master_seed, _region)
	if not ScatterCore.save_doc(doc, path):
		return false
	_doc_path = path
	return true


# Adopts a saved doc as this session.
#
# THE STUDIO REFUSES ONLY WHAT LOADING IT WOULD ACTIVELY DESTROY. That is narrower than "a
# doc whose instances[] this editor can REPLAY" — an authored `studio` block is NECESSARY for
# a doc to be replayable at all, but it is NOT SUFFICIENT for `load_from` to refuse on any
# mismatch (round-3 correction: an earlier cut of this function refused on ANY
# `integrity == false`, which caught real drift too and made the guard a hard version-lock —
# see the DRIFT paragraph below). Two independent ways a doc fails the real predicate, both
# refused HERE (return false, mutate nothing — ops / variants / region / _doc_path / the
# spawned carpet all survive), because this is the function where the destruction actually
# happened:
#   1. HEADER (`ScatterCore.doc_header_error`): a `frame:"blender_zup"` carpet (what
#      blender/splat_carpet_export.py emits) used to load ok=true with ALL of its instances
#      dropped and its Blender-frame region adopted, so the next save re-emitted
#      `{"frame":"godot","instances":[]}` over the author's real carpet — a frame-lying
#      empty document. `open_doc` refuses this one outright; the re-check below keeps this
#      entry point fail-closed on its own terms, as the SAME predicate, not a second policy.
#   2. EMPTY REPLAY vs NON-EMPTY saved instances[]: a GODOT-frame INSTANCES-ONLY carpet — the
#      shape `carpet_perf` writes and a human hand-authors — has a flawless header and no
#      `studio` block, so its replay is honestly empty. Reproduced on a real 9-instance
#      `perf_carpet_budget.instances.json`: `load_from` returned true, spawned 0 children,
#      ZEROED the author's live session (ops 2 -> 0, children 5 -> 0, materials 5 -> 0)
#      before any save, and `save_to` over the same path then wrote `instances: []`. THIS is
#      the actual harm — nothing to replay, so every saved instance is dropped and an empty
#      carpet gets written back over the file.
#
# DRIFT IS NOT THIS DESTROY, AND NOW LOADS: a doc this editor itself authored (a real `studio`
# block, replaying to a NON-EMPTY instance list) whose saved `instances[]` was hand-edited
# afterward and now disagrees with the replay (e.g. one `instances[0].pos` nudged in the file)
# used to be refused too — `integrity` is false there, same as case 2 — even though the replay
# is real and `_rebuild()` reconstructs the correct carpet from it; nothing is dropped. That
# over-refusal made every previously-saved studio doc unopenable the day `apply_ops` /
# `fill_region` / the RNG changed. This case now loads (ops/children restored from the
# replay, exactly as at HEAD before the integrity guard existed) but `push_warning`s that the
# saved instances[] disagrees with the strokes and will be REPLACED by the replay next time
# this session saves — HEAD lost that hand-edit silently; this does not.
#
# A THIRD shape passes both refusals above and still clears a live session: a doc with NO
# `studio` block AND NO `instances` key at all (or `instances: []`) — e.g.
# `{"schema":"splat_carpet 1","frame":"godot","variants":[...]}`. There the replay is honestly
# empty (no strokes to replay) and the saved side defaults to `[]` too (`Dictionary.get`'s
# default for an ABSENT key), so `_instances_match([], [])` is true and `integrity` is true —
# correctly, this doc is not lying about anything, unlike case 2. But adopting it still zeros
# whatever session was live (ops/children/materials -> 0, region -> {}), same as loading a
# genuinely empty carpet through `carpet_loader` (which warns on `instances: []` for the same
# reason). This is NOT refused — refusing would also reject a legitimately empty studio
# session (an author who fills, undoes back to nothing, and saves) — but it IS logged below,
# below the header+empty-replay gate, so the loud case stays this function's refusal and the
# quiet-but-real one at least isn't silent.
#
# THIS IS NOT A CAPABILITY REGRESSION relative to HEAD, and it RESTORES a capability the
# integrity-broad cut of this function removed. The studio never could EDIT a foreign
# instances-only carpet (case 2) — it silently destroyed it (nothing in that document
# survives a round-trip through the op model, because there are no ops) — refusing THAT is
# the honest behaviour, and such carpets are still fully usable through
# `carpet_loader.load_carpet` (which also converts a `blender_zup` one, the ONE conversion
# site; nothing is converted here). A doc with a real, replayable `studio` block (the DRIFT
# case) is exactly what this editor authors and re-opens every session — refusing it on any
# byte-level disagreement with a hand-edited `instances[]` was the bug this round fixes.
#
# NOT ATOMIC BEYOND THIS POINT, and deliberately not claimed to be: the two refusals above
# happen before any mutation, but a doc that PASSES them and then fails to rebuild (e.g. an
# unresolvable variant) has already adopted ops/variants/region/_doc_path and returns false.
# That is pre-existing behaviour; the guarantee scoped here is the header+empty-replay refusal.
func load_from(path: String) -> bool:
	var opened := ScatterCore.open_doc(path)
	if not bool(opened.get("ok", false)):
		push_error("[splat-studio] refusing to load %s: %s" % [path, opened.get("error", "?")])
		return false
	var doc: Dictionary = opened["doc"]
	var header_err := ScatterCore.doc_header_error(doc)
	if not header_err.is_empty():
		push_error("[splat-studio] refusing to load %s: %s" % [path, header_err])
		return false
	if not bool(opened.get("integrity", false)):
		# `integrity == false` covers TWO different predicates (see the function header):
		# an EMPTY replay against a NON-EMPTY saved instances[] (the actual destroy — every
		# saved instance would be dropped and an empty carpet written back), and DRIFT (a
		# real, non-empty replay that merely disagrees with a hand-edited instances[] — the
		# replay is real, nothing is dropped). Only the first is refused; the second loads,
		# warned. Hostile-input safe: `instances` may be any Variant, so size it only if it
		# is an Array (-1 = "not even a list", which cannot be a "non-empty instances[]").
		var doc_instances = doc.get("instances", [])
		var n_doc := (doc_instances as Array).size() if (doc_instances is Array) else -1
		var replayed_v = opened.get("replayed", [])
		var replayed_list: Array = replayed_v if (replayed_v is Array) else []
		if replayed_list.is_empty() and n_doc > 0:
			push_error(("[splat-studio] refusing to load %s: its studio block (if any) replays "
					+ "to ZERO strokes but the saved instances[] holds %d — opening it would "
					+ "drop all of them and save an empty carpet back over the file. Load it "
					+ "with carpet_loader.gd instead") % [path, n_doc])
			return false
		# DRIFT: a real, non-empty replay that disagrees with the saved instances[] (this
		# editor's own doc, hand-edited afterward — e.g. one instance's `pos` nudged in the
		# file while the `studio` block was left untouched). Nothing is dropped: _ops below
		# is restored from the replayable strokes and the carpet rebuilds correctly from
		# them. But `_rebuild()`/`save_to()` always re-derive instances[] from _ops, so the
		# saved instances[] the user hand-edited is about to be silently overwritten the next
		# time this session saves — warn so that isn't silent (HEAD lost it without a trace).
		push_warning(("[splat-studio] %s: saved instances[] (%d) disagrees with the replayed "
				+ "studio strokes (%d) — loading proceeds from the strokes; the saved "
				+ "instances[] will be REPLACED by the replay next time this session saves")
				% [path, n_doc, replayed_list.size()])
	# Defensive top-level reads: a hostile/hand-edited doc may have any of these
	# present-but-wrong-typed, and Dictionary.get returns the STORED value (not the
	# default) when the key exists — coerce every one so a typed assign can't SCRIPT-ERROR.
	var studio_v = doc.get("studio", {})
	var studio: Dictionary = studio_v if (studio_v is Dictionary) else {}
	var strokes_v = studio.get("strokes", [])
	var strokes: Array = strokes_v if (strokes_v is Array) else []
	# The third shape from the header comment above: no `studio` block (or an empty
	# `studio.strokes`) passes the integrity check honestly (an empty replay matches a
	# defaulted-empty `instances`), so it is not refused — but adopting it CLEARS whatever
	# session is currently live, and used to do so without a single diagnostic. Only worth
	# logging when it actually clears something (opening an empty doc into an already-empty
	# session is a no-op, not a destructive event).
	var prior_ops := _ops.size()
	var prior_children := _carpet_parent.get_child_count() if _carpet_parent != null else 0
	if strokes.is_empty() and (prior_ops > 0 or prior_children > 0):
		push_warning(("[splat-studio] %s: doc has no editable strokes (no `studio` block, or "
				+ "an empty one) — loading it CLEARS the current session (ops %d -> 0, "
				+ "%d spawned children go away)") % [path, prior_ops, prior_children])
	_ops = strokes
	_master_seed = ScatterCore._int(studio.get("master_seed", _master_seed), _master_seed)
	# Palette is whatever the doc declares; re-cache point_counts (guarded: missing
	# path / dup id / @tool editor load — see _normalize_variants).
	var vs_v = doc.get("variants", [])
	var vs: Array = vs_v if (vs_v is Array) else []
	_variants = _normalize_variants(vs)
	var region_v = doc.get("region", {})
	_region = region_v if (region_v is Dictionary) else {}
	_doc_path = path
	return _rebuild()


# ─── carpet rebuild ───────────────────────────────────────────────────────────────

# Commit path: regenerate the carpet from the current op list. This is the
# "Regenerate from scratch" path (full teardown + reload) — correct + simple.
# The cheap interactive path (per-stroke incremental resync_materials without
# teardown) is what the spec reserves for in-progress paint previews; a committed
# op always round-trips through the loader so the spawned tree == the doc.
func _rebuild() -> bool:
	if _carpet_parent == null:
		return false
	for c in _carpet_parent.get_children():
		if c is GaussianSplatNode:
			_carpet_parent.remove_child(c)
			c.free()
	CarpetLoader.forget_resync(_carpet_parent)
	if _ops.is_empty() or _variants.is_empty():
		# Empty session: clear the material buffer via resync_materials on the live
		# parent. load_carpet is NOT involved, so NO file is written.
		CarpetLoader.resync_materials(_carpet_parent)
		_update_panel_info()
		return true
	var doc := ScatterCore.build_doc(_variants, _ops, _master_seed, _region)
	# ALWAYS round-trip the rebuilt doc through a SCRATCH autosave under user:// — NEVER
	# _doc_path. load_from() may have pointed _doc_path at a protected SOURCE file
	# (datasets/ / assets/raw/ / photoscan), and committing a stroke must not overwrite
	# it. (save_doc refuses protected roots regardless, as belt-and-suspenders.) The
	# user's chosen save location is written ONLY by the explicit save_to() call.
	# PID-suffixed (see the `_pid` declaration above): `user://` is shared machine-wide, and
	# every rebuild in every live session funnels through this one line, so a fixed name here
	# was a real concurrent-session collision, not a hypothetical one.
	var path := "user://splat_studio_%d_autosave.json" % _pid
	if not ScatterCore.save_doc(doc, path):
		push_error("[splat-studio] could not save session doc to %s" % path)
		_update_panel_info()
		return false
	var result := CarpetLoader.load_carpet(path, _carpet_parent)
	if not bool(result.get("ok", false)):
		push_error("[splat-studio] load_carpet rejected the rebuilt doc: %s" % result.get("error", "?"))
		_update_panel_info()
		return false
	_update_panel_info()
	return true


# ─── panel (constructs headless; the ONLY UI assert in the DoD) ───────────────────

func _build_panel() -> void:
	var vp = get_viewport()
	if vp == null:
		return # pure-logic instantiation (e.g. a headless unit test) — no panel
	var layer := CanvasLayer.new()
	add_child(layer)
	_panel_root = PanelContainer.new()
	_panel_root.custom_minimum_size = Vector2(320.0, 0.0)
	layer.add_child(_panel_root)
	var box := VBoxContainer.new()
	_panel_root.add_child(box)
	var title := Label.new()
	title.text = "— Splat Studio —"
	box.add_child(title)
	_ui["tool"] = _add_option(box, "tool", TOOLS, 0, _on_tool_ui)
	_ui["seed"] = _add_spin(box, "master seed", 0, 1000000, 1, _master_seed, _on_seed_ui)
	_ui["info"] = Label.new()
	box.add_child(_ui["info"])
	_update_panel_info()


func _update_panel_info() -> void:
	if _ui.get("info", null) == null:
		return
	var n_inst := instances().size()
	var pts := total_points()
	var flag := " (OVER BUDGET)" if pts > ScatterCore.BUDGET_GREEN else ""
	(_ui["info"] as Label).text = "ops=%d  instances=%d  pts=%d%s" % [_ops.size(), n_inst, pts, flag]


func _on_tool_ui(i: int) -> void:
	_active_tool = TOOLS[i]


func _on_seed_ui(v: float) -> void:
	_master_seed = int(v)
	_rebuild()


func _add_option(parent: Node, text: String, items: Array, selected: int,
		cb: Callable) -> OptionButton:
	var row := HBoxContainer.new()
	var lbl := Label.new()
	lbl.text = text
	lbl.custom_minimum_size = Vector2(90.0, 0.0)
	row.add_child(lbl)
	var o := OptionButton.new()
	for it in items:
		o.add_item(str(it))
	o.selected = selected
	o.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	o.item_selected.connect(cb)
	row.add_child(o)
	parent.add_child(row)
	return o


func _add_spin(parent: Node, text: String, mn: float, mx: float, step: float,
		val: float, cb: Callable) -> SpinBox:
	var row := HBoxContainer.new()
	var lbl := Label.new()
	lbl.text = text
	lbl.custom_minimum_size = Vector2(90.0, 0.0)
	row.add_child(lbl)
	var s := SpinBox.new()
	s.min_value = mn
	s.max_value = mx
	s.step = step
	s.value = val
	s.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	s.value_changed.connect(cb)
	row.add_child(s)
	parent.add_child(row)
	return s
