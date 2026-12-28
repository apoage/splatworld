extends SceneTree
# T67b gate (R84 MIN-2): behaviour test of the perf harness render-path liveness DECISION.
# Drives carpet_perf.gd's pure static judge_liveness() with a healthy input (must be live) and one
# input per check (each must be refused with that check's message). Headless, no display.
#   ~/godot/godot --path godot --headless --script res://relight/tools/perf_liveness_gate.gd
const CarpetPerf = preload("res://relight/tools/carpet_perf.gd")

var _fails := 0


func _case(name: String, args: Array, want: String) -> void:
	var bad: Array[String] = _call(args)
	if want == "":
		if not bad.is_empty():
			_fails += 1
			print("FAIL %s: expected live, got %s" % [name, str(bad)])
		return
	var hit := 0
	for b in bad:
		if want in b:
			hit += 1
	if bad.size() != 1 or hit != 1:
		_fails += 1
		print("FAIL %s: expected exactly one refusal containing '%s', got %s" % [name, want, str(bad)])


func _call(a: Array) -> Array[String]:
	return CarpetPerf.judge_liveness(a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], a[8])


func _initialize() -> void:
	# (effect_ok, dispatch_delta, n_states, orbit_frames, gpu_n, gpu_sum, total_count, max_frame_ms, max_ok)
	var ok := [true, 180, 1, 180, 180, 180 * 3.5, 1452203, 5.0, 1000.0]
	_case("healthy", ok, "")
	_case("healthy 3 states", _with(ok, {1: 540, 2: 3}), "")
	_case("effect invalid", _with(ok, {0: false}), "compositor effect")
	_case("never dispatched", _with(ok, {1: 0, 2: 0}), "never dispatched")
	_case("starved (delta < frames)", _with(ok, {1: 179}), "need >= 180")
	_case("starved one of 3 states", _with(ok, {1: 400, 2: 3}), "need >= 540")
	_case("no gpu samples", _with(ok, {4: 0, 5: 0.0}), "no viewport GPU time samples")
	_case("below ms/Msplat floor", _with(ok, {5: 180 * 0.069}), "ms/Msplat")
	_case("frame stall", _with(ok, {7: 1706.6}), "max single-frame time")
	if _fails > 0:
		print("PERF_LIVENESS_RESULT FAIL n=%d" % _fails)
		quit(1)
		return
	print("PERF_LIVENESS_RESULT PASS")
	quit(0)


func _with(base: Array, over: Dictionary) -> Array:
	var a := base.duplicate()
	for k in over:
		a[k] = over[k]
	return a
