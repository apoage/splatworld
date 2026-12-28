extends SceneTree
# M2a data gate (headless). Loads the extended asset through RelightPlyLoader and
# asserts the importer produced well-formed GPU + material buffers. No rendering
# (headless = dummy driver); the shading/relight proof is relight_render_gate.gd.
#   ~/godot/godot --path godot --headless --script res://relight/tools/relight_smoke.gd
#
# Overridable via env: SMOKE_ASSET, SMOKE_MIN_COUNT.

const RelightPlyLoader = preload("res://relight/relight_ply_loader.gd")
const RelightEnvSH = preload("res://relight/relight_env_sh.gd")
const RelightPass = preload("res://relight/relight_pass.gd")

const DEFAULT_ASSET := "res://gs_assets/pxl_144634.vply"
const DEFAULT_MIN_COUNT := 1000000    # pxl_144634 has 2,394,584 splats

# Real degree-2 SH basis (mirrors relight.glsl / core.sh_env; comment-locked by the
# pytest data gate). Used by the env-SH DC-normalization check below to evaluate
# ambient_sh(N) on the CPU. Rec.709 luma weights match relight.glsl / set_env_sh.
const SH_C0 := 0.28209479177387814
const SH_C1 := 0.4886025119029199
const SH_C2a := 1.0925484305920792
const SH_C2b := 0.31539156525252005
const SH_C2c := 0.5462742152960396
const LUMA_R := 0.2126
const LUMA_G := 0.7152
const LUMA_B := 0.0722
const NORM_TOL := 1e-4                # unit sphere-mean luma tolerance

const FLOATS_PER_SPLAT := 60          # GDGS std430 struct
const BYTES_PER_SPLAT := 240
const MATERIAL_BYTES := 64            # 4 x vec4 (albedo_rough, normal_trans, pos_label, emission)
# Geometry sanity (A5-02). The importer keeps only the packed covariance (floats 4..9 of the
# GDGS struct: upper triangle xx,xy,xz,yy,yz,zz), derived from exp(log-scale) and the
# normalised quaternion. NaN/Inf xyz/rot, a +Inf scale, or a zero-norm quaternion (normalised -> NaN),
# surface as non-finite pos/cov; an absurd scale surfaces as a huge cov diagonal. Linear scale
# bound 1e3 scene units (real assets are << 10) => cov diagonal bound 1e6.
# The vendored builder sanitises some inputs before this gate sees them (scale: maxf(s, 1e-6) turns a
# NaN / -Inf log-scale into 1e-6; opacity: clampf passes NaN straight through to GPU slot 10). Since T63/A5-14
# RelightPlyLoader refuses non-finite values in EVERY float column and non-finite derived geometry, so those
# inputs never reach here (test_smoke_judging.py pins nan_scale / -inf scale / nan_opacity / inf_scale / nan_x
# as loader refusals). The opacity slot is also checked below, as defence in depth.
const MAX_LINEAR_SCALE := 1000.0
const MAX_COV_DIAG := MAX_LINEAR_SCALE * MAX_LINEAR_SCALE
const SUPPORTED_VERSIONS := [1, 2]    # v1 (no emission) + v2 (emission) both load; emission=0 on v1


func _asset() -> String:
	var a := OS.get_environment("SMOKE_ASSET")
	return a if not a.is_empty() else DEFAULT_ASSET


func _min_count() -> int:
	var m := OS.get_environment("SMOKE_MIN_COUNT")
	return int(m) if m.is_valid_int() else DEFAULT_MIN_COUNT


func _initialize() -> void:
	var problems: Array[String] = []

	# relit-energy data gate: set_env_sh must DC-normalize the env so ambient_sh(N)
	# has UNIT sphere-mean luma. Pure-CPU; runs first (independent of the asset).
	_check_env_sh_norm(problems)
	_check_env_sh_dc_guard(problems)

	var asset := _asset()
	var min_count := _min_count()

	var res: RelightGaussianResource = RelightPlyLoader.load(asset)
	if res == null:
		push_error("[relight-smoke] load returned null for %s" % asset)
		_finish(false)
		return

	var is_gs := res is GaussianResource
	if not is_gs:
		problems.append("not a GaussianResource")
	if not SUPPORTED_VERSIONS.has(res.relight_schema_version):
		problems.append("schema_version=%d (want one of %s)" % [res.relight_schema_version, SUPPORTED_VERSIONS])

	var count: int = res.point_count
	print("[relight-smoke] point_count=%d  is_gs=%s  schema=%d" % [count, is_gs, res.relight_schema_version])
	if count <= min_count:
		problems.append("point_count %d <= min %d" % [count, min_count])

	# Buffer sizes.
	if res.point_data_byte.size() != count * BYTES_PER_SPLAT:
		problems.append("point_data_byte=%d (want %d)" % [res.point_data_byte.size(), count * BYTES_PER_SPLAT])
	if res.point_data_float.size() != count * FLOATS_PER_SPLAT:
		problems.append("point_data_float=%d (want %d)" % [res.point_data_float.size(), count * FLOATS_PER_SPLAT])
	if res.attr_data_byte.size() != count * MATERIAL_BYTES:
		problems.append("attr_data_byte=%d (want %d)" % [res.attr_data_byte.size(), count * MATERIAL_BYTES])
	if res.xyz.size() != count:
		problems.append("xyz=%d (want %d)" % [res.xyz.size(), count])
	if res.albedo_rgb.size() != count * 3:
		problems.append("albedo_rgb=%d (want %d)" % [res.albedo_rgb.size(), count * 3])
	if res.normal_xyz.size() != count * 3:
		problems.append("normal_xyz=%d (want %d)" % [res.normal_xyz.size(), count * 3])
	if res.rough.size() != count:
		problems.append("rough=%d (want %d)" % [res.rough.size(), count])
	if res.trans.size() != count:
		problems.append("trans=%d (want %d)" % [res.trans.size(), count])
	if res.emission_rgb.size() != count * 3:
		problems.append("emission_rgb=%d (want %d)" % [res.emission_rgb.size(), count * 3])
	if res.label.size() != count:
		problems.append("label=%d (want %d)" % [res.label.size(), count])

	# Material-buffer position slot (vec4 #3, floats 8-10) MUST equal the builder's
	# centered geometry (res.xyz) — the point/spot light transforms it to world. A
	# mismatch means the flashlight would light the wrong point in space.
	if problems.is_empty() and count > 0:
		var pos_err := 0.0
		for idx in [0, int(count / 2), count - 1]:
			var mo := int(idx) * MATERIAL_BYTES + 32 # 3rd vec4 byte offset
			var px := res.attr_data_byte.decode_float(mo + 0)
			var py := res.attr_data_byte.decode_float(mo + 4)
			var pz := res.attr_data_byte.decode_float(mo + 8)
			var xyz: Vector3 = res.xyz[int(idx)]
			pos_err = maxf(pos_err, (Vector3(px, py, pz) - xyz).length())
		print("[relight-smoke] material pos-slot vs xyz max_err=%.9f" % pos_err)
		# NaN-proof: `pos_err > 1e-5` is false for NaN, so test the negation.
		if not (pos_err <= 1e-5):
			problems.append("material pos slot != centered xyz (err %.9f)" % pos_err)

	# Ranges + finiteness over every splat (single pass).
	var albedo_min := INF
	var albedo_max := -INF
	var rough_min := INF
	var rough_max := -INF
	var trans_min := INF
	var trans_max := -INF
	var emission_min := INF
	var emission_max := -INF
	var normal_err_max := 0.0
	var label_max := 0
	var bad := 0
	var geom_nonfinite := 0
	var geom_absurd := 0

	if problems.is_empty():
		var pdf := res.point_data_float
		var alb := res.albedo_rgb
		var nrm := res.normal_xyz
		var rgh := res.rough
		var trn := res.trans
		var emi := res.emission_rgb
		var lbl := res.label
		for i in count:
			var pb := i * FLOATS_PER_SPLAT
			var cxx := pdf[pb + 4]
			var cyy := pdf[pb + 7]
			var czz := pdf[pb + 9]
			if not (is_finite(pdf[pb]) and is_finite(pdf[pb + 1]) and is_finite(pdf[pb + 2]) \
					and is_finite(cxx) and is_finite(pdf[pb + 5]) and is_finite(pdf[pb + 6]) \
					and is_finite(cyy) and is_finite(pdf[pb + 8]) and is_finite(czz) \
					and is_finite(pdf[pb + 10])):
				geom_nonfinite += 1
			elif cxx > MAX_COV_DIAG or cyy > MAX_COV_DIAG or czz > MAX_COV_DIAG:
				geom_absurd += 1
			var a3 := i * 3
			var ar := alb[a3 + 0]
			var ag := alb[a3 + 1]
			var ab := alb[a3 + 2]
			var nx := nrm[a3 + 0]
			var ny := nrm[a3 + 1]
			var nz := nrm[a3 + 2]
			var ro := rgh[i]
			var tr := trn[i]
			var er := emi[a3 + 0]
			var eg := emi[a3 + 1]
			var eb := emi[a3 + 2]
			if not (is_finite(ar) and is_finite(ag) and is_finite(ab) \
					and is_finite(nx) and is_finite(ny) and is_finite(nz) \
					and is_finite(ro) and is_finite(tr) \
					and is_finite(er) and is_finite(eg) and is_finite(eb)):
				bad += 1
				continue
			emission_min = minf(emission_min, minf(er, minf(eg, eb)))
			emission_max = maxf(emission_max, maxf(er, maxf(eg, eb)))
			albedo_min = minf(albedo_min, minf(ar, minf(ag, ab)))
			albedo_max = maxf(albedo_max, maxf(ar, maxf(ag, ab)))
			rough_min = minf(rough_min, ro)
			rough_max = maxf(rough_max, ro)
			trans_min = minf(trans_min, tr)
			trans_max = maxf(trans_max, tr)
			var nlen := sqrt(nx * nx + ny * ny + nz * nz)
			normal_err_max = maxf(normal_err_max, absf(nlen - 1.0))
			var l := int(lbl[i])
			label_max = maxi(label_max, l)
			# MAX_VALID_LABEL tracks the max id in schema.LABELS (Python). GDScript cannot
			# import the Python enum, so this constant and schema.LABELS MUST move together:
			# any new label VALUE added there widens this bound in the SAME commit
			# (CLAUDE.md cross-language invariant #2). Currently 4 = "opaque".
			if l > 4:
				bad += 1

		print("[relight-smoke] albedo=[%.4f,%.4f]  rough=[%.4f,%.4f]  trans=[%.4f,%.4f]" % [
			albedo_min, albedo_max, rough_min, rough_max, trans_min, trans_max])
		print("[relight-smoke] emission=[%.4f,%.4f]  normal_unit_err_max=%.9f  label_max=%d  nonfinite/bad_label=%d" % [
			emission_min, emission_max, normal_err_max, label_max, bad])

		# albedo bound is GENEROUS [0,4]: pre-decompose placeholder albedo is baked
		# SH-DC appearance (peaks ~1.82), not reflectance (schema.py FIELD_RANGES).
		if albedo_min < 0.0 or albedo_max > 4.0:
			problems.append("albedo out of [0,4]")
		if rough_min < 0.0 or rough_max > 1.0:
			problems.append("rough out of [0,1]")
		if trans_min < 0.0 or trans_max > 1.0:
			problems.append("trans out of [0,1]")
		# emission is unlit additive radiance: lower-bounded 0, UPPER UNBOUNDED (can exceed
		# 1). Only negatives / non-finites are violations (finiteness caught in `bad`).
		if emission_min < 0.0:
			problems.append("emission negative (min %.4f)" % emission_min)
		# v1 assets carry no emission columns -> the loader MUST default them to 0.
		if res.relight_schema_version == 1 and emission_max != 0.0:
			problems.append("v1 asset emission not defaulted to 0 (max %.4f)" % emission_max)
		if normal_err_max > 1e-3:
			problems.append("normals not unit (err %.9f)" % normal_err_max)
		if label_max > 4:
			problems.append("label > 4")
		if bad > 0:
			problems.append("%d non-finite / bad-label splats" % bad)
		if geom_nonfinite > 0:
			problems.append("%d splats with non-finite position/covariance/opacity (non-finite xyz/scale/rot/opacity or zero-norm quaternion)" % geom_nonfinite)
		if geom_absurd > 0:
			problems.append("%d splats with absurd scale (covariance diagonal > %.0f, linear scale > %.0f)" % [geom_absurd, MAX_COV_DIAG, MAX_LINEAR_SCALE])

	# Deterministic checksum over first / mid / last splat (material + geometry).
	var checksum := 0.0
	if problems.is_empty() and count > 0:
		for idx in [0, int(count / 2), count - 1]:
			var si := int(idx)
			var a3 := si * 3
			checksum += res.albedo_rgb[a3] + res.albedo_rgb[a3 + 1] + res.albedo_rgb[a3 + 2]
			checksum += res.normal_xyz[a3] + res.normal_xyz[a3 + 1] + res.normal_xyz[a3 + 2]
			checksum += res.rough[si] + res.trans[si] + float(res.label[si])
			checksum += res.point_data_float[si * FLOATS_PER_SPLAT] # centered pos.x
	print("[relight-smoke] checksum=%.6f" % checksum)

	# --- ambient env-SH sidecar (env-runtime data gate) ---------------------
	# A sidecar next to the asset MUST parse to 9x3 finite coeffs; its ABSENCE is
	# a valid flat-ambient fallback (placeholder assets), not a failure. The
	# runtime shader evaluates ambient_sh(N) from exactly these coeffs — the
	# constant/basis-order match against core.sh_env is checked by the pytest
	# data gate (precompute/tests/test_godot_env_sh_constants.py).
	if OS.get_environment(RelightEnvSH.DISABLE_ENV_VAR) == "1":
		print("[relight-smoke] %s=1 -> env-SH sidecar check skipped" % RelightEnvSH.DISABLE_ENV_VAR)
	else:
		var sidecar := RelightEnvSH.sidecar_path(asset)
		if FileAccess.file_exists(sidecar):
			var coeffs := RelightEnvSH.load_coeffs(asset)
			var want := RelightEnvSH.N_COEFFS * 3
			if coeffs.size() != want:
				problems.append("env-SH sidecar %s present but did not parse to %d finite coeffs" % [sidecar, want])
			else:
				print("[relight-smoke] env-SH sidecar OK: %d coeffs finite, DC=(%.4f,%.4f,%.4f)" % [
					coeffs.size(), coeffs[0], coeffs[1], coeffs[2]])
		else:
			print("[relight-smoke] no env-SH sidecar (%s) -> flat ambient fallback (OK)" % sidecar)

	if not problems.is_empty():
		for p in problems:
			push_error("[relight-smoke] FAIL: %s" % p)
	_finish(problems.is_empty())


# --- relit-energy: env-SH DC-normalization gate -----------------------------
# set_env_sh must scale the recovered env so ambient_sh(N) has UNIT sphere-mean luma
# (the shader then multiplies by the ambient slider, matching the flat fallback's
# energy budget instead of applying the full capture illumination at weight 1.0 —
# the "bloom with extra saturation" bug). Checks the coeffs AS BOUND
# (RelightPass._env_padded -> exactly the bytes shipped to the GPU) for a
# representative synthetic env AND the asset's real sidecar when present.
func _check_env_sh_norm(problems: Array[String]) -> void:
	# representative env: bright warm-ish DC + nonzero l=1/l=2 directional lobes.
	var rep := PackedFloat32Array([
		0.80, 0.70, 0.50,
		0.20, 0.15, 0.10,
		-0.10, -0.05, 0.02,
		0.05, 0.10, 0.15,
		0.03, 0.01, -0.03,
		-0.02, 0.02, 0.01,
		-0.04, 0.01, 0.02,
		0.01, -0.02, 0.00,
		0.02, 0.00, -0.01,
	])
	_assert_unit_sphere_mean(rep, "synthetic", problems)

	# the asset's real sidecar too (if present) -> proves real capture coeffs normalize.
	var side := RelightEnvSH.load_coeffs(_asset())
	if side.size() == RelightEnvSH.N_COEFFS * 3:
		_assert_unit_sphere_mean(side, "sidecar", problems)
	else:
		print("[relight-smoke] env-SH norm: no usable sidecar coeffs -> synthetic-only")


# Sphere-mean of ambient_sh is computed EXACTLY (not sampled) via the 6-point
# octahedral quadrature: averaging any degree-<=2 polynomial over the +-x/+-y/+-z
# axes equals its spherical average, so every l=1,2 SH band cancels and only the DC
# (SH_C0*c00) survives — the exact quantity set_env_sh normalizes to unit luma.
func _assert_unit_sphere_mean(coeffs_rgb: PackedFloat32Array, tag: String, problems: Array[String]) -> void:
	RelightPass.set_env_sh(coeffs_rgb)
	var bound := RelightPass._env_padded()
	if bound.size() != RelightPass.ENV_SH_BYTES:
		problems.append("env-SH norm[%s]: bound buffer %d bytes (want %d)" % [tag, bound.size(), RelightPass.ENV_SH_BYTES])
		RelightPass.clear_env_sh()
		return
	var c := PackedFloat32Array()
	c.resize(RelightPass.ENV_SH_COEFFS * 3)
	for i in RelightPass.ENV_SH_COEFFS:
		var o := i * 16
		c[i * 3 + 0] = bound.decode_float(o + 0)
		c[i * 3 + 1] = bound.decode_float(o + 4)
		c[i * 3 + 2] = bound.decode_float(o + 8)
	var axes := [
		Vector3(1, 0, 0), Vector3(-1, 0, 0),
		Vector3(0, 1, 0), Vector3(0, -1, 0),
		Vector3(0, 0, 1), Vector3(0, 0, -1),
	]
	var mean := Vector3.ZERO
	for a in axes:
		mean += _eval_ambient_sh(c, a)
	mean /= float(axes.size())
	var luma := LUMA_R * mean.x + LUMA_G * mean.y + LUMA_B * mean.z
	# analytic cross-check: spherical mean == SH_C0 * bound DC (independent of quadrature).
	var dc_luma := SH_C0 * (LUMA_R * c[0] + LUMA_G * c[1] + LUMA_B * c[2])
	print("[relight-smoke] env-SH norm[%s]: sphere-mean rgb=(%.5f,%.5f,%.5f) luma=%.6f (analytic SH_C0*DC luma=%.6f)" % [
		tag, mean.x, mean.y, mean.z, luma, dc_luma])
	if absf(luma - 1.0) > NORM_TOL:
		problems.append("env-SH norm[%s]: sphere-mean luma=%.6f != 1.0 (set_env_sh DC-normalization broken)" % [tag, luma])
	if absf(luma - dc_luma) > NORM_TOL:
		problems.append("env-SH norm[%s]: numeric mean luma=%.6f != analytic SH_C0*DC luma=%.6f (basis/quadrature drift)" % [tag, luma, dc_luma])
	RelightPass.clear_env_sh()


# T63/A5-04: a non-positive / ~0 DC luma must NOT be amplified by 1/ENV_DC_EPS: the env goes
# INACTIVE (flat ambient fallback). A normal sidecar stays active with the unchanged 1/(SH_C0*luma) scale.
func _check_env_sh_dc_guard(problems: Array[String]) -> void:
	var n_before := problems.size()
	for cs in [["neg", -0.5], ["zero", 0.0], ["tiny", 1e-9], ["at_eps", RelightPass.ENV_DC_EPS / SH_C0]]:
		var c := PackedFloat32Array()
		c.resize(RelightPass.ENV_SH_COEFFS * 3)
		for i in c.size():
			c[i] = 0.1 * float(i % 3 + 1)
		c[0] = cs[1]; c[1] = cs[1]; c[2] = cs[1]   # DC luma == case value (weights sum to 1.0)
		RelightPass.clear_env_sh()
		RelightPass.set_env_sh(c)
		if RelightPass._env_active != 0 or RelightPass._env_bytes.size() != 0:
			problems.append("env-SH dc-guard[%s]: env stayed ACTIVE for DC luma %s (must fall back to flat ambient)" % [cs[0], cs[1]])
		var bound := RelightPass._env_padded()
		for k in bound.size() / 4:
			if bound.decode_float(k * 4) != 0.0:
				problems.append("env-SH dc-guard[%s]: bound buffer not all-zero" % cs[0])
				break
	# normal env: active, and c00 normalised by exactly 1/(SH_C0*luma) (identical to the pre-T63 maths)
	var n := PackedFloat32Array()
	n.resize(RelightPass.ENV_SH_COEFFS * 3)
	for i in n.size():
		n[i] = 0.05 * float(i % 5 + 1)
	n[0] = 0.8; n[1] = 0.7; n[2] = 0.5
	RelightPass.set_env_sh(n)
	var dc := LUMA_R * 0.8 + LUMA_G * 0.7 + LUMA_B * 0.5
	var sc := 1.0 / (SH_C0 * dc)
	var b := RelightPass._env_padded()
	if RelightPass._env_active != 1:
		problems.append("env-SH dc-guard[normal]: env not active")
	elif absf(b.decode_float(0) - 0.8 * sc) > 1e-4 * absf(0.8 * sc) or absf(b.decode_float(16) - n[3] * sc) > 1e-4 * absf(n[3] * sc):
		problems.append("env-SH dc-guard[normal]: normalisation drifted (c00.r=%s want %s)" % [b.decode_float(0), 0.8 * sc])
	elif problems.size() == n_before:
		print("[relight-smoke] env-SH dc-guard: neg/zero/tiny/at-eps -> flat fallback, normal env active+normalised OK")
	# T63-rework-1 (R70 MIN-3): STALE env. Every case above clears first, so a fallback path that forgot its own
	# clear_env_sh() would leave the PREVIOUS env bound after a bad sidecar. Here a normal env is ACTIVE and a bad
	# one is set WITHOUT any clear in between: each must leave the env inactive with an all-zero bound buffer.
	var bad_cases := []
	var neg := n.duplicate()
	neg[0] = -0.5; neg[1] = -0.5; neg[2] = -0.5
	bad_cases.append(["neg-dc", neg])
	var ovf := n.duplicate()          # normal DC, but a band-1 coeff x (1/(SH_C0*luma)) overflows float32
	ovf[3] = 3.0e38
	bad_cases.append(["overflow-after-scale", ovf])
	var nanc := n.duplicate()
	nanc[5] = NAN
	bad_cases.append(["nan-coeff", nanc])
	bad_cases.append(["wrong-size", PackedFloat32Array([1.0, 1.0, 1.0])])
	for bc in bad_cases:
		RelightPass.set_env_sh(n)
		if RelightPass._env_active != 1:
			problems.append("env-SH stale[%s]: setup env not active" % bc[0])
			continue
		RelightPass.set_env_sh(bc[1])    # deliberately NO clear_env_sh() before this call
		if RelightPass._env_active != 0 or RelightPass._env_bytes.size() != 0:
			problems.append("env-SH stale[%s]: previous env stayed bound after a bad sidecar (fallback must clear)" % bc[0])
		var sb := RelightPass._env_padded()
		for k in sb.size() / 4:
			if sb.decode_float(k * 4) != 0.0:
				problems.append("env-SH stale[%s]: bound buffer not all-zero" % bc[0])
				break
	if problems.size() == n_before:
		print("[relight-smoke] env-SH stale-env: bad sidecar after an active env -> inactive, zero buffer OK")
	RelightPass.clear_env_sh()


# GDScript mirror of relight.glsl ambient_sh(N): sum_lm c_lm * Y_lm(N).
func _eval_ambient_sh(c: PackedFloat32Array, n: Vector3) -> Vector3:
	var x := n.x
	var y := n.y
	var z := n.z
	var col := _coeff(c, 0) * SH_C0
	col += _coeff(c, 1) * (SH_C1 * y)
	col += _coeff(c, 2) * (SH_C1 * z)
	col += _coeff(c, 3) * (SH_C1 * x)
	col += _coeff(c, 4) * (SH_C2a * x * y)
	col += _coeff(c, 5) * (SH_C2a * y * z)
	col += _coeff(c, 6) * (SH_C2b * (3.0 * z * z - 1.0))
	col += _coeff(c, 7) * (SH_C2a * x * z)
	col += _coeff(c, 8) * (SH_C2c * (x * x - y * y))
	return col


func _coeff(c: PackedFloat32Array, i: int) -> Vector3:
	return Vector3(c[i * 3 + 0], c[i * 3 + 1], c[i * 3 + 2])


func _finish(ok: bool) -> void:
	print("RELIGHT_SMOKE_RESULT %s" % ("PASS" if ok else "FAIL"))
	quit(0 if ok else 1)
