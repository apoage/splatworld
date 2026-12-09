extends SceneTree
# T37 gate: RelightPlyLoader must REFUSE (null + push_error naming the column), not silently
# mis-decode, on crafted PLYs: wrong declared property type, absent `label`, partial emission.
# Valid v2 and v1 (no emission, must load with emission 0) are controls that must still load.
# A counting Logger (OS.add_logger) fails on any SCRIPT ERROR / 'formatting' error so a refusal
# is distinguishable from an abort.
#   ~/godot/godot --path godot --headless --script res://relight/tools/ply_loader_gate.gd

const RelightPlyLoader = preload("res://relight/relight_ply_loader.gd")

class _Logger extends Logger:
	var script_count := 0
	var fmt_count := 0
	var last := ""
	var errors: Array[String] = []   # push_error texts, in order
	func _log_error(function: String, file: String, line: int, code: String, rationale: String, editor_notify: bool, error_type: int, script_backtraces: Array) -> void:
		var txt := rationale if rationale != "" else code
		if error_type == Logger.ERROR_TYPE_SCRIPT:
			script_count += 1
			last = "%s:%d %s %s" % [file, line, code, rationale]
		elif "formatting" in code or "formatting" in rationale:
			fmt_count += 1
			last = txt
		elif error_type == Logger.ERROR_TYPE_ERROR:
			errors.append(txt)

const FLOAT_COLS := [
	"x", "y", "z", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3",
	"opacity", "albedo_r", "albedo_g", "albedo_b", "nx", "ny", "nz", "rough", "trans",
]
const N := 3
# `user://` is ONE directory shared by every Godot process on the machine (see carpet_smoke.gd): fixed scratch
# names let two concurrent gate runs delete each other's fixture. Scratch paths carry the PID (T50/A3-06).
var _pid: int = OS.get_process_id()

# cols: Array of [name, type]. Writes N rows; float-typed cols get a distinct value, double 8B, uchar 1B.
# xopts (T63): "declared" = header vertex count (default n; > n => header count larger than data),
# "trail" = extra bytes appended after the vertex data, "bad" = {colname: float} written into row 1
# ("bad_all": true = every row; T63-rework-1).
func _make(path: String, version: int, cols: Array, n: int = N, xopts: Dictionary = {}) -> void:
	var declared: int = xopts.get("declared", n)
	var bad: Dictionary = xopts.get("bad", {})
	var h := "ply\nformat binary_little_endian 1.0\ncomment splat_relight_schema %d\nelement vertex %d\n" % [version, declared]
	for c in cols:
		h += "property %s %s\n" % [c[1], c[0]]
	h += "end_header\n"
	var b := PackedByteArray()
	b.append_array(h.to_ascii_buffer())
	for i in n:
		for c in cols:
			var t: String = c[1]
			var v := 0.25 * float(i + 1)
			if c[0] == "rot_0":
				v = 1.0
			if (i == 1 or xopts.get("bad_all", false)) and bad.has(c[0]):
				v = bad[c[0]]
			var tmp := PackedByteArray()
			match t:
				"float":
					tmp.resize(4); tmp.encode_float(0, v)
				"double":
					tmp.resize(8); tmp.encode_double(0, v)
				"uchar":
					tmp.resize(1); tmp[0] = 1
			b.append_array(tmp)
	b.append_array(xopts.get("trail", PackedByteArray()))
	var f := FileAccess.open(path, FileAccess.WRITE)
	f.store_buffer(b)
	f.close()

func _cols(opts: Dictionary) -> Array:
	var out: Array = []
	var retype: Dictionary = opts.get("retype", {})
	var skip: Array = opts.get("skip", [])
	for n in FLOAT_COLS:
		if not skip.has(n):
			out.append([n, retype.get(n, "float")])
	if not skip.has("label"):
		out.append(["label", retype.get("label", "uchar")])
	for e in opts.get("emission", []):
		out.append([e, retype.get(e, "float")])
	return out

func _initialize() -> void:
	var problems: Array[String] = []
	var logger := _Logger.new()
	OS.add_logger(logger)
	_body(problems, logger)
	OS.remove_logger(logger)
	if logger.fmt_count != 0:
		problems.append("%d 'formatting' error(s) — last: %s" % [logger.fmt_count, logger.last])
	if logger.script_count != 0:
		problems.append("%d SCRIPT ERROR(s) — last: %s" % [logger.script_count, logger.last])
	for p in problems:
		printerr("[ply_loader_gate] FAIL: ", p)
	if problems.is_empty():
		print("[ply_loader_gate] OK: v2/v1 controls load; wrong type, missing label, partial emission, duplicate property, trailing bytes, short data, NaN/Inf, derived-geometry overflow refused; 0 SCRIPT ERROR")
	quit(1 if not problems.is_empty() else 0)

func _expect_refusal(name: String, path: String, needle: String, logger: _Logger, problems: Array[String]) -> void:
	logger.errors.clear()
	var res := RelightPlyLoader.load(path)
	if res != null:
		problems.append("%s: loaded (must be refused)" % name)
		return
	var hit := false
	for e in logger.errors:
		if needle in e:
			hit = true
	if not hit:
		problems.append("%s: refused but no push_error mentioning '%s' (got %s)" % [name, needle, logger.errors])

func _body(problems: Array[String], logger: _Logger) -> void:
	var p := "user://t37_%d.vply" % _pid
	var emis := ["emission_r", "emission_g", "emission_b"]

	# controls
	_make(p, 2, _cols({"emission": emis}))
	var r2 := RelightPlyLoader.load(p)
	if r2 == null or r2.point_count != N:
		problems.append("valid v2 control failed to load")
	elif absf(r2.albedo_rgb[0] - 0.25) > 1e-6 or absf(r2.emission_rgb[0] - 0.25) > 1e-6:
		problems.append("valid v2 control decoded wrong values")
	_make(p, 1, _cols({}))
	var r1 := RelightPlyLoader.load(p)
	if r1 == null or r1.point_count != N:
		problems.append("valid v1 control failed to load")
	elif r1.emission_rgb.size() != N * 3 or r1.emission_rgb[0] != 0.0 or r1.label[0] != 1:
		problems.append("v1 control: emission must be 0 and label decoded")

	# (1) wrong declared types
	for col in ["albedo_r", "x", "trans", "opacity"]:
		_make(p, 2, _cols({"emission": emis, "retype": {col: "double"}}))
		# quoted needle: a bare "x" matches "expected" in any type-error text (vacuous)
		_expect_refusal("double " + col, p, "'%s'" % col, logger, problems)
	_make(p, 2, _cols({"emission": emis, "retype": {"albedo_g": "uchar"}}))
	_expect_refusal("uchar albedo_g", p, "'albedo_g'", logger, problems)
	_make(p, 2, _cols({"emission": emis, "retype": {"emission_g": "double"}}))
	_expect_refusal("double emission_g", p, "'emission_g'", logger, problems)
	_make(p, 2, _cols({"emission": emis, "retype": {"label": "float"}}))
	_expect_refusal("float label", p, "'label'", logger, problems)

	# (2) missing label
	_make(p, 2, _cols({"emission": emis, "skip": ["label"]}))
	_expect_refusal("missing label v2", p, "label", logger, problems)
	_make(p, 1, _cols({"skip": ["label"]}))
	_expect_refusal("missing label v1", p, "label", logger, problems)

	# (3) partial emission
	for keep in [["emission_r"], ["emission_g"], ["emission_r", "emission_b"], ["emission_g", "emission_b"]]:
		_make(p, 2, _cols({"emission": keep}))
		var missing := ""
		for e in emis:
			if not keep.has(e):
				missing = e
				break
		_expect_refusal("partial emission " + str(keep), p, missing, logger, problems)

	# (4) zero-vertex file: its own clear refusal, not the generic size-mismatch text
	_make(p, 2, _cols({"emission": emis}), 0)
	_expect_refusal("0-vertex file", p, "0 vertices", logger, problems)

	# (5) T63/A5-14 malformed PLYs: duplicate property, trailing garbage, header count > data, NaN/Inf.
	var dup_cols := _cols({"emission": emis})
	dup_cols.append(["albedo_r", "float"])
	_make(p, 2, dup_cols)
	_expect_refusal("duplicate property albedo_r", p, "duplicate property 'albedo_r'", logger, problems)
	var dup_label := _cols({"emission": emis})
	dup_label.append(["label", "uchar"])
	_make(p, 2, dup_label)
	_expect_refusal("duplicate property label", p, "duplicate property 'label'", logger, problems)
	_make(p, 2, _cols({"emission": emis}), N, {"trail": PackedByteArray([1, 2, 3])})
	_expect_refusal("trailing garbage", p, "trailing", logger, problems)
	_make(p, 2, _cols({"emission": emis}), N, {"declared": N + 2})
	_expect_refusal("header count > data", p, "Unexpected end of PLY data", logger, problems)
	var nanv := NAN
	var infv := INF
	for col in FLOAT_COLS + emis:
		_make(p, 2, _cols({"emission": emis}), N, {"bad": {col: nanv}})
		_expect_refusal("NaN " + col, p, "non-finite '%s'" % col, logger, problems)
	for col in ["x", "scale_1", "opacity", "albedo_b", "nz", "rough", "trans", "emission_g"]:
		_make(p, 2, _cols({"emission": emis}), N, {"bad": {col: infv}})
		_expect_refusal("Inf " + col, p, "non-finite '%s'" % col, logger, problems)
		_make(p, 2, _cols({"emission": emis}), N, {"bad": {col: -infv}})
		_expect_refusal("-Inf " + col, p, "non-finite '%s'" % col, logger, problems)
	# (6) T63-rework-1 (R70 MAJ-2): FINITE raw values whose DERIVED geometry is NaN/Inf. Per-column finiteness
	# (above) cannot see these: exp(scale) overflows, a zero quaternion normalises to NaN, a huge x overflows the
	# centroid. One post-build sweep over the built geometry refuses with a specific message.
	var derived := "non-finite derived geometry"
	for sv in [88.0, 89.0, 100.0]:
		_make(p, 2, _cols({"emission": emis}), N, {"bad": {"scale_0": sv}})
		_expect_refusal("derived scale_0=%s" % sv, p, derived, logger, problems)
	_make(p, 2, _cols({"emission": emis}), N, {"bad": {"rot_0": 0.0, "rot_1": 0.0, "rot_2": 0.0, "rot_3": 0.0}})
	_expect_refusal("zero quaternion", p, derived, logger, problems)
	_make(p, 2, _cols({"emission": emis}), N, {"bad": {"x": 3e38}, "bad_all": true})
	_expect_refusal("x=3e38 every row (centroid overflow)", p, derived, logger, problems)
	# the message names the first offending vertex
	logger.errors.clear()
	_make(p, 2, _cols({"emission": emis}), N, {"bad": {"scale_0": 100.0}})
	RelightPlyLoader.load(p)
	var named := false
	for e in logger.errors:
		if "vertex 1" in e and "scale/rot/pos overflow" in e:
			named = true
	if not named:
		problems.append("derived-geometry refusal does not name vertex 1 / overflow cause: %s" % [logger.errors])
	# legit controls that STAY accepted (R70 verified finite): small/negative scales, extreme opacity
	for okc in [{"scale_0": -0.28}, {"scale_0": -110.0}, {"scale_0": -200.0}, {"opacity": 1e4}, {"opacity": -1e4}]:
		_make(p, 2, _cols({"emission": emis}), N, {"bad": okc})
		var rr := RelightPlyLoader.load(p)
		if rr == null or rr.point_count != N:
			problems.append("control %s must still load" % [okc])
	# controls still load after all the refusals
	_make(p, 2, _cols({"emission": emis}))
	if RelightPlyLoader.load(p) == null:
		problems.append("valid v2 control (post-T63) failed to load")

	# leave no scratch file behind in user:// (accumulates one per run otherwise)
	DirAccess.remove_absolute(p)
