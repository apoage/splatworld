extends SceneTree
# T8/T11 gate: file-controlled values must never reach the String()/float() constructors.
# Crafted hostile env-SH sidecars (non-string `frame`, non-numeric / malformed `ambient_sh`
# coeffs, each must be REJECTED to empty) + PLY loader bad-header refusal; a counting
# Logger (OS.add_logger) fails on any SCRIPT ERROR, since an aborted typed leaf returns
# its default, indistinguishable from a correct skip.
#   ~/godot/godot --path godot --headless --script res://relight/tools/string_guard_gate.gd

const RelightEnvSH = preload("res://relight/relight_env_sh.gd")
const RelightPlyLoader = preload("res://relight/relight_ply_loader.gd")
const RelightPass = preload("res://relight/relight_pass.gd")

class _ScriptErrCounter extends Logger:
	var count := 0
	var last := ""
	var fmt_count := 0   # engine "String formatting error" (generic ERROR_TYPE_ERROR, not SCRIPT)
	var fmt_last := ""
	var warnings: Array[String] = []   # push_warning texts, in order
	func _log_error(function: String, file: String, line: int, code: String, rationale: String, editor_notify: bool, error_type: int, script_backtraces: Array) -> void:
		if error_type == Logger.ERROR_TYPE_WARNING:
			warnings.append(rationale if rationale != "" else code)
		if "formatting" in code or "formatting" in rationale:
			fmt_count += 1
			fmt_last = "%s %s" % [code, rationale]
		if error_type == Logger.ERROR_TYPE_SCRIPT:
			count += 1
			last = "%s:%d %s %s" % [file, line, code, rationale]

var _logger: _ScriptErrCounter
# `user://` is ONE directory shared by every Godot process on the machine (see carpet_smoke.gd): fixed scratch
# names let two concurrent gate runs delete each other's fixture. Scratch paths carry the PID (T50/A3-06).
var _pid: int = OS.get_process_id()

func _write(path: String, text: String) -> void:
	var f := FileAccess.open(path, FileAccess.WRITE)
	f.store_string(text)
	f.close()

func _initialize() -> void:
	var problems: Array[String] = []
	var logger := _ScriptErrCounter.new()
	OS.add_logger(logger)
	_logger = logger
	_body(problems)
	OS.remove_logger(logger)
	if logger.fmt_count != 0:
		problems.append("%d engine 'formatting' error(s) (bad %% specifier in a warning/error template) — last: %s" % [logger.fmt_count, logger.fmt_last])
	if logger.count != 0:
		problems.append("%d SCRIPT ERROR(s) — last: %s" % [logger.count, logger.last])
	for p in problems:
		printerr("[string_guard_gate] FAIL: ", p)
	if problems.is_empty():
		print("[string_guard_gate] OK: hostile frame + coeffs rejected (not accepted), bad PLY header refused, 0 SCRIPT ERROR")
	quit(1 if not problems.is_empty() else 0)

func _body(problems: Array[String]) -> void:
	var asset := "user://t8_hostile_%d.vply" % _pid
	var side := RelightEnvSH.sidecar_path(asset)
	var rows := "[" + ",".join(range(9).map(func(_i): return "[0.1,0.1,0.1]")) + "]"
	var hostile := ["5", "[\"godot_post_flip\"]", "{}", "null", "true", "1.5"]
	for h in hostile:
		_write(side, '{"frame": %s, "ambient_sh": %s}' % [h, rows])
		var out := RelightEnvSH.load_coeffs(asset)
		if not out.is_empty():
			problems.append("frame=%s was accepted (must fail closed to empty)" % h)
	# T11 F2: hostile coeffs. Each must come back EMPTY (rejected -> flat ambient); an accepted
	# sidecar (abc/true silently coerce via float()) or an abort both fail the gate.
	var good_row := "[0.1,0.1,0.1]"
	var bad_cells := ["[]", "{}", "null", "\"abc\"", "true", "false"]
	for b in bad_cells:
		var bad_rows := "[" + ",".join(range(9).map(func(i): return ("[%s,0.1,0.1]" % b) if i == 3 else good_row)) + "]"
		_write(side, '{"frame": "godot_post_flip", "ambient_sh": %s}' % bad_rows)
		if not RelightEnvSH.load_coeffs(asset).is_empty():
			problems.append("coeff cell %s was accepted (must be rejected to empty)" % b)
	# T14: finite-as-float64 but float32-overflowing / absurd magnitudes must be rejected to empty
	# (else PackedFloat32Array stores inf -> NaN ambient scene-wide, no error).
	for big in ["1e39", "-1e39", "3.4e38", "-3.4e38", "1e7", "-1e7", "1e300"]:
		var big_rows := "[" + ",".join(range(9).map(func(i): return ("[%s,0.1,0.1]" % big) if i == 4 else good_row)) + "]"
		_write(side, '{"frame": "godot_post_flip", "ambient_sh": %s}' % big_rows)
		_logger.warnings.clear()
		if not RelightEnvSH.load_coeffs(asset).is_empty():
			problems.append("oversized coeff %s was accepted (must be rejected to empty)" % big)
		# the rejection warning must be a FORMATTED message naming sidecar path, cell index, bound
		# (1e39/1e300 hit the bound check too: the bound is tested before float32 storage)
		var wtxt := "\n".join(_logger.warnings)
		for need in [side, "[4][0]", "1000000"]:
			if not (need in wtxt):
				problems.append("oversized coeff %s: rejection warning lacks '%s' (got: %s)" % [big, need, wtxt])
	# boundary: exactly the documented bound still loads
	var edge_rows := "[" + ",".join(range(9).map(func(i): return "[1e6,-1e6,0.1]" if i == 0 else good_row)) + "]"
	_write(side, '{"frame": "godot_post_flip", "ambient_sh": %s}' % edge_rows)
	if RelightEnvSH.load_coeffs(asset).size() != 27:
		problems.append("coeff at the documented bound (1e6) no longer loads")
	_check_set_env_sh(problems)
	var shape_bad := {
		"8 rows": "[" + ",".join(range(8).map(func(_i): return good_row)) + "]",
		"10 rows": "[" + ",".join(range(10).map(func(_i): return good_row)) + "]",
		"short row": "[" + ",".join(range(9).map(func(i): return "[0.1,0.1]" if i == 0 else good_row)) + "]",
		"long row": "[" + ",".join(range(9).map(func(i): return "[0.1,0.1,0.1,0.1]" if i == 0 else good_row)) + "]",
		"row is scalar": "[" + ",".join(range(9).map(func(i): return "0.5" if i == 0 else good_row)) + "]",
		"not array": "\"abc\"",
	}
	for k in shape_bad:
		_write(side, '{"frame": "godot_post_flip", "ambient_sh": %s}' % shape_bad[k])
		if not RelightEnvSH.load_coeffs(asset).is_empty():
			problems.append("malformed coeffs (%s) were accepted" % k)
	# mixed int/float numbers are valid JSON numbers and must still load
	_write(side, '{"frame": "godot_post_flip", "ambient_sh": %s}' % ("[" + ",".join(range(9).map(func(_i): return "[1,0.5,2]")) + "]"))
	if RelightEnvSH.load_coeffs(asset).size() != 27:
		problems.append("int/float coeffs no longer load")
	# control: well-formed sidecar still loads
	_write(side, '{"frame": "godot_post_flip", "ambient_sh": %s}' % rows)
	if RelightEnvSH.load_coeffs(asset).size() != 27:
		problems.append("valid sidecar no longer loads 27 floats")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(side))
	# PLY loader: header without schema comment -> null, no abort
	var ply := "user://t8_bad_%d.ply" % _pid
	_write(ply, "ply\nformat ascii 1.0\nend_header\n")
	if RelightPlyLoader.load(ply) != null:
		problems.append("bad PLY loaded")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(ply))


# T14: set_env_sh must check finiteness AFTER the normalisation scale (and after float32 storage)
# and fall back to flat ambient (cleared env) instead of uploading NaN/inf.
func _check_set_env_sh(problems: Array[String]) -> void:
	var cases := {}
	var a := PackedFloat32Array(); a.resize(27); a[0] = 1.0; a[3] = 3.4e38; cases["3.4e38 x scale"] = a
	var b := PackedFloat32Array(); b.resize(27); b[0] = 1.0; b[3] = 1e39; cases["1e39 -> inf f32"] = b
	var c := PackedFloat32Array(); c.resize(27); c[3] = 1e31; cases["tiny DC, scale 1e8 overflow"] = c
	var d := PackedFloat32Array(); d.resize(27); d[0] = 1.0; d[3] = NAN; cases["nan"] = d
	for k in cases:
		var ok := PackedFloat32Array(); ok.resize(27); ok.fill(0.1)
		RelightPass.set_env_sh(ok)
		if RelightPass._env_active != 1:
			problems.append("set_env_sh valid control did not activate")
		RelightPass.set_env_sh(cases[k])
		if RelightPass._env_active != 0 or not RelightPass._env_bytes.is_empty():
			problems.append("set_env_sh(%s) did not fall back to flat ambient" % k)
	var good := PackedFloat32Array(); good.resize(27); good.fill(0.1)
	RelightPass.set_env_sh(good)
	if RelightPass._env_active != 1:
		problems.append("set_env_sh valid coeffs no longer activate")
	RelightPass.clear_env_sh()
