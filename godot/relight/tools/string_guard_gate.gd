extends SceneTree
# T8 gate: file-controlled values must never reach the String() constructor.
# Crafted hostile env-SH sidecars (non-string `frame`) + PLY loader guard; a counting
# Logger (OS.add_logger) fails on any SCRIPT ERROR, since an aborted typed leaf returns
# its default, indistinguishable from a correct skip.
#   ~/godot/godot --path godot --headless --script res://relight/tools/string_guard_gate.gd

const RelightEnvSH = preload("res://relight/relight_env_sh.gd")
const RelightPlyLoader = preload("res://relight/relight_ply_loader.gd")

class _ScriptErrCounter extends Logger:
	var count := 0
	var last := ""
	func _log_error(function: String, file: String, line: int, code: String, rationale: String, editor_notify: bool, error_type: int, script_backtraces: Array) -> void:
		if error_type == Logger.ERROR_TYPE_SCRIPT:
			count += 1
			last = "%s:%d %s %s" % [file, line, code, rationale]

func _write(path: String, text: String) -> void:
	var f := FileAccess.open(path, FileAccess.WRITE)
	f.store_string(text)
	f.close()

func _initialize() -> void:
	var problems: Array[String] = []
	var logger := _ScriptErrCounter.new()
	OS.add_logger(logger)
	_body(problems)
	OS.remove_logger(logger)
	if logger.count != 0:
		problems.append("%d SCRIPT ERROR(s) — last: %s" % [logger.count, logger.last])
	for p in problems:
		printerr("[string_guard_gate] FAIL: ", p)
	if problems.is_empty():
		print("[string_guard_gate] OK: hostile frame/format fail closed, 0 SCRIPT ERROR")
	quit(1 if not problems.is_empty() else 0)

func _body(problems: Array[String]) -> void:
	var asset := "user://t8_hostile.vply"
	var side := RelightEnvSH.sidecar_path(asset)
	var rows := "[" + ",".join(range(9).map(func(_i): return "[0.1,0.1,0.1]")) + "]"
	var hostile := ["5", "[\"godot_post_flip\"]", "{}", "null", "true", "1.5"]
	for h in hostile:
		_write(side, '{"frame": %s, "ambient_sh": %s}' % [h, rows])
		var out := RelightEnvSH.load_coeffs(asset)
		if not out.is_empty():
			problems.append("frame=%s was accepted (must fail closed to empty)" % h)
	# control: well-formed sidecar still loads
	_write(side, '{"frame": "godot_post_flip", "ambient_sh": %s}' % rows)
	if RelightEnvSH.load_coeffs(asset).size() != 27:
		problems.append("valid sidecar no longer loads 27 floats")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(side))
	# PLY loader: header without schema comment -> null, no abort
	var ply := "user://t8_bad.ply"
	_write(ply, "ply\nformat ascii 1.0\nend_header\n")
	if RelightPlyLoader.load(ply) != null:
		problems.append("bad PLY loaded")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(ply))
