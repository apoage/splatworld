@tool
extends RefCounted
class_name RelightPlyLoader

# Loads an extended `splat_relight_schema` PLY (v1 or v2) into a RelightGaussianResource.
# v2 adds per-Gaussian emission_r/g/b; v1 files carry no emission columns and load with
# emission = 0 (BOTH versions accepted so pre-v2 mirrors keep loading).
#
# REUSES the vendored GDGS BinaryPlyReader + GaussianResourceBuilder verbatim so
# the standard geometry (centering / covariance / std430 packing) is byte-identical
# to a GDGS import. The stock StandardPlyDecoder is NOT usable here (it requires
# f_dc_* which our schema does not carry), so this owns its per-property read loop.
#
# Our PLY stores RAW 3DGS fields (log-scale, logit-opacity, quat w,x,y,z) exactly
# as gsplat/export emit them — VERIFIED against precompute/core/{schema,ply_io}.py
# and stages/export.py (2026-07-12): export writes g["scale"]/g["opacity"] with no
# activation. So exp()/sigmoid() are applied HERE, matching StandardPlyDecoder.
#
# NO coordinate re-conversion: COLMAP->Godot happened once in export (ply_io).

const BinaryPlyReader = preload("res://addons/gdgs/importers/parsers/binary_ply_reader.gd")
const GaussianResourceBuilder = preload("res://addons/gdgs/importers/builders/gaussian_resource_builder.gd")
const RelightGaussianResourceScript = preload("res://relight/relight_gaussian_resource.gd")

const SH_C0 := 0.28209479177387814          # matches precompute gaussmath.SH_C0
# Current schema version; the reader stays back-compatible with v1 (see SUPPORTED_VERSIONS).
const SCHEMA_VERSION := 2
const SUPPORTED_VERSIONS := [1, 2]           # v1 (no emission) + v2 (emission) both load
const SH_FLOAT_COUNT := 48
# Per-splat material buffer: 4 vec4 = 16 floats = 64 bytes/splat (v2 grew it by one vec4
# for emission; v1 was 3 vec4 / 48 B). MUST match Material in relight.glsl + MATERIAL_BYTES
# in relight_pass.gd / relight_smoke.gd.
const MATERIAL_FLOATS := 16

# Fields required by the splat_relight schema (all float except label = uchar).
const REQUIRED_FLOATS := [
	"x", "y", "z",
	"scale_0", "scale_1", "scale_2",
	"rot_0", "rot_1", "rot_2", "rot_3",
	"opacity",
	"albedo_r", "albedo_g", "albedo_b",
	"nx", "ny", "nz",
	"rough", "trans",
]

static func load(path: String) -> RelightGaussianResource:
	# (1a) provenance: header must carry `comment splat_relight_schema N`.
	var ver := _read_schema_version(path)
	if ver < 0:
		push_error("[relight] %s: missing 'comment splat_relight_schema N' header" % path)
		return null
	if not SUPPORTED_VERSIONS.has(ver):
		push_error("[relight] %s: unsupported schema version (file v%d, loader reads %s)" % [path, ver, SUPPORTED_VERSIONS])
		return null

	# (1b) parse + require binary_little_endian (BinaryPlyReader enforces this).
	var ply := BinaryPlyReader.read(path, true)
	if not ply.get("ok", false):
		push_error("[relight] %s: %s" % [path, ply.get("message", "PLY read failed")])
		return null
	var fmt: Variant = ply.get("format", "")
	if typeof(fmt) != TYPE_STRING or fmt != "binary_little_endian":
		push_error("[relight] %s: only binary_little_endian PLY supported" % path)
		return null

	# T63/A5-14: the vendored reader keeps the LAST of a duplicated property name (and still
	# advances the stride) and ignores bytes after the declared data. Re-scan the header here
	# (vendored code is read-only) and refuse both.
	var hdr := _scan_header(path)
	if hdr.get("dup", "") != "":
		push_error("[relight] %s: duplicate property '%s' in header" % [path, hdr["dup"]])
		return null
	var declared_bytes := 0
	for el in ply.get("elements", []):
		declared_bytes += int(el.get("count", 0)) * int(el.get("stride", 0))
	var trailing := int(hdr.get("file_len", 0)) - int(hdr.get("data_start", 0)) - declared_bytes
	if trailing != 0:
		push_error("[relight] %s: %d trailing/unaccounted byte(s) after the declared vertex data" % [path, trailing])
		return null

	var vertex := BinaryPlyReader.get_element(ply, "vertex")
	if vertex.is_empty():
		push_error("[relight] %s: no vertex element" % path)
		return null

	var property_map: Dictionary = vertex.get("property_map", {})
	for name in REQUIRED_FLOATS:
		if not property_map.has(name):
			push_error("[relight] %s: missing required property '%s'" % [path, name])
			return null
	# Declared property types: every float column MUST be declared `float` (decode_float
	# would silently mis-decode double/uchar/...); label MUST be present and `uchar`.
	for name in REQUIRED_FLOATS:
		var t := str(property_map[name].get("type", ""))
		if t != "float":
			push_error("[relight] %s: property '%s' declared '%s', expected 'float'" % [path, name, t])
			return null
	# `label` is required in BOTH v1 and v2 (schema.py LABEL_FIELD); absent -> refuse, never default 0.
	if not property_map.has("label"):
		push_error("[relight] %s: missing required property 'label'" % path)
		return null
	var label_t := str(property_map["label"].get("type", ""))
	if label_t != "uchar":
		push_error("[relight] %s: property 'label' declared '%s', expected 'uchar'" % [path, label_t])
		return null
	# v2 emission columns are all-or-none: absent entirely (v1) -> 0; PARTIAL -> refuse.
	var emission_cols := ["emission_r", "emission_g", "emission_b"]
	var n_emis := 0
	for name in emission_cols:
		if property_map.has(name):
			n_emis += 1
	if n_emis != 0 and n_emis != 3:
		for name in emission_cols:
			if not property_map.has(name):
				push_error("[relight] %s: partial emission columns, missing '%s'" % [path, name])
				return null
	var has_emission: bool = n_emis == 3
	if has_emission:
		for name in emission_cols:
			var et := str(property_map[name].get("type", ""))
			if et != "float":
				push_error("[relight] %s: property '%s' declared '%s', expected 'float'" % [path, name, et])
				return null

	var count := int(vertex.get("count", 0))
	var stride := int(vertex.get("stride", 0))
	var data: PackedByteArray = vertex.get("data", PackedByteArray())
	if count <= 0:
		push_error("[relight] %s: file has 0 vertices" % path)
		return null
	if data.size() != count * stride:
		push_error("[relight] %s: vertex data size mismatch" % path)
		return null

	# Hoist byte offsets out of the hot loop (millions of splats).
	var o_x := int(property_map["x"]["offset"])
	var o_y := int(property_map["y"]["offset"])
	var o_z := int(property_map["z"]["offset"])
	var o_s0 := int(property_map["scale_0"]["offset"])
	var o_s1 := int(property_map["scale_1"]["offset"])
	var o_s2 := int(property_map["scale_2"]["offset"])
	var o_r0 := int(property_map["rot_0"]["offset"])
	var o_r1 := int(property_map["rot_1"]["offset"])
	var o_r2 := int(property_map["rot_2"]["offset"])
	var o_r3 := int(property_map["rot_3"]["offset"])
	var o_op := int(property_map["opacity"]["offset"])
	var o_ar := int(property_map["albedo_r"]["offset"])
	var o_ag := int(property_map["albedo_g"]["offset"])
	var o_ab := int(property_map["albedo_b"]["offset"])
	var o_nx := int(property_map["nx"]["offset"])
	var o_ny := int(property_map["ny"]["offset"])
	var o_nz := int(property_map["nz"]["offset"])
	var o_rough := int(property_map["rough"]["offset"])
	var o_trans := int(property_map["trans"]["offset"])
	var o_label := int(property_map["label"]["offset"])
	var o_er := int(property_map["emission_r"]["offset"]) if has_emission else -1
	var o_eg := int(property_map["emission_g"]["offset"]) if has_emission else -1
	var o_eb := int(property_map["emission_b"]["offset"]) if has_emission else -1

	var finite_cols: Array = REQUIRED_FLOATS.duplicate()
	if has_emission:
		finite_cols.append_array(emission_cols)
	var finite_offs := PackedInt32Array()
	for name in finite_cols:
		finite_offs.append(int(property_map[name]["offset"]))

	# Canonical arrays that GDGS's builder centers + packs.
	var canonical := GaussianResourceBuilder.create_canonical(count)
	var positions: PackedVector3Array = canonical["positions"]
	var scales_linear: PackedVector3Array = canonical["scales_linear"]
	var rotations: Array = canonical["rotations"]
	var opacities: PackedFloat32Array = canonical["opacities"]
	var sh_coeffs: PackedFloat32Array = canonical["sh_coeffs"]

	# Our per-splat material buffer (4 vec4 = 16 floats = 64 bytes) + raw arrays for the gate.
	# Layout (std430, MUST match Material in relight.glsl):
	#   vec4 albedo_rough : rgb = albedo, w = rough        (floats 0..3,   bytes 0..15)
	#   vec4 normal_trans : xyz = object-space normal, w = trans (floats 4..7, bytes 16..31)
	#   vec4 pos_label    : xyz = object-space CENTERED position, w = label (floats 8..11, bytes 32..47)
	#   vec4 emission     : rgb = emissive radiance (schema v2), w = pad (floats 12..15, bytes 48..63)
	# The position slot is filled AFTER GaussianResourceBuilder.build() so it carries
	# the SAME centered object-space position the GDGS render path uses (the builder
	# subtracts the per-asset centroid); the flashlight/point-light pass transforms it
	# to world with the same instance matrix already used for the normal. Emission was
	# appended as the 4th vec4 so the pos_label slot's byte offset (32) is UNCHANGED. This
	# is our GPU buffer layout; the .vply schema version (2) tracks the on-disk columns.
	var attr := PackedFloat32Array()
	attr.resize(count * MATERIAL_FLOATS)
	var albedo_rgb := PackedFloat32Array()
	albedo_rgb.resize(count * 3)
	var normal_xyz := PackedFloat32Array()
	normal_xyz.resize(count * 3)
	var rough_arr := PackedFloat32Array()
	rough_arr.resize(count)
	var trans_arr := PackedFloat32Array()
	trans_arr.resize(count)
	var emission_rgb := PackedFloat32Array()
	emission_rgb.resize(count * 3)
	var label_arr := PackedByteArray()
	label_arr.resize(count)

	for i in count:
		var base := i * stride

		# Decode every float column ONCE into locals (T63-rework-1 / R70 MIN-1: the finiteness check reuses
		# them instead of re-decoding 19-22 floats per row through a helper call).
		var px := data.decode_float(base + o_x)
		var py := data.decode_float(base + o_y)
		var pz := data.decode_float(base + o_z)
		var s0 := data.decode_float(base + o_s0)
		var s1 := data.decode_float(base + o_s1)
		var s2 := data.decode_float(base + o_s2)
		var op := data.decode_float(base + o_op)
		var q0 := data.decode_float(base + o_r0)
		var q1 := data.decode_float(base + o_r1)
		var q2 := data.decode_float(base + o_r2)
		var q3 := data.decode_float(base + o_r3)
		var ar := data.decode_float(base + o_ar)
		var ag := data.decode_float(base + o_ag)
		var ab := data.decode_float(base + o_ab)
		var nx := data.decode_float(base + o_nx)
		var ny := data.decode_float(base + o_ny)
		var nz := data.decode_float(base + o_nz)
		var ro := data.decode_float(base + o_rough)
		var tr := data.decode_float(base + o_trans)
		# v2 emission (0 for v1 files / when the columns are absent).
		var er := data.decode_float(base + o_er) if has_emission else 0.0
		var eg := data.decode_float(base + o_eg) if has_emission else 0.0
		var eb := data.decode_float(base + o_eb) if has_emission else 0.0

		# T63/A5-14: refuse NaN/Inf in every float column (the importer contract is strict). The sum is
		# exact for this purpose: float32 values summed in float64 cannot overflow, and NaN/Inf propagate
		# (inf + -inf = NaN), so a non-finite sum <=> some column is non-finite. Only then name the column.
		if not is_finite(px + py + pz + s0 + s1 + s2 + op + q0 + q1 + q2 + q3 + ar + ag + ab + nx + ny + nz
				+ ro + tr + er + eg + eb):
			var bad_col := _first_nonfinite(data, base, finite_cols, finite_offs)
			push_error("[relight] %s: non-finite '%s' at vertex %d" % [path, bad_col, i])
			return null

		positions[i] = Vector3(px, py, pz)
		scales_linear[i] = Vector3(exp(s0), exp(s1), exp(s2))
		opacities[i] = 1.0 / (1.0 + exp(-op))
		# stored (w,x,y,z) -> Godot Quaternion(x,y,z,w)
		rotations[i] = Quaternion(q1, q2, q3, q0).normalized()

		# SH-DC slot so the UNTOUCHED GDGS get_color() (0.5 + sh0*SH_C0) reproduces
		# raw albedo for RAW display; higher SH orders left at zero.
		var sh_base := i * SH_FLOAT_COUNT
		sh_coeffs[sh_base + 0] = (ar - 0.5) / SH_C0
		sh_coeffs[sh_base + 1] = (ag - 0.5) / SH_C0
		sh_coeffs[sh_base + 2] = (ab - 0.5) / SH_C0

		var a3 := i * 3
		albedo_rgb[a3 + 0] = ar
		albedo_rgb[a3 + 1] = ag
		albedo_rgb[a3 + 2] = ab
		normal_xyz[a3 + 0] = nx
		normal_xyz[a3 + 1] = ny
		normal_xyz[a3 + 2] = nz
		rough_arr[i] = ro
		trans_arr[i] = tr
		emission_rgb[a3 + 0] = er
		emission_rgb[a3 + 1] = eg
		emission_rgb[a3 + 2] = eb
		label_arr[i] = data[base + o_label]

		var m := i * MATERIAL_FLOATS
		attr[m + 0] = ar
		attr[m + 1] = ag
		attr[m + 2] = ab
		attr[m + 3] = ro
		attr[m + 4] = nx
		attr[m + 5] = ny
		attr[m + 6] = nz
		attr[m + 7] = tr
		# m+8..11 (object-space position + label) filled after build (below), so the
		# packed position matches the builder's CENTERED geometry.
		attr[m + 12] = er
		attr[m + 13] = eg
		attr[m + 14] = eb
		attr[m + 15] = 0.0           # pad (vec4.w)

	# Byte-identical GDGS build (centering / covariance / std430 packing).
	var build_result := GaussianResourceBuilder.build(canonical)
	if not build_result.get("ok", false):
		push_error("[relight] %s: %s" % [path, build_result.get("message", "build failed")])
		return null
	var base_res: GaussianResource = build_result["resource"]

	# T63-rework-1 (R70 MAJ-2): finite RAW values can still derive non-finite GPU geometry (exp(scale) overflow,
	# zero quaternion -> NaN, huge x -> centroid overflow). One sweep over the built buffer (struct floats
	# 0..2 position, 4..9 covariance, 10 opacity); ~0.25 s per 1.4 M points. Same exact-sum trick as above.
	var bad_v := _first_nonfinite_geometry(base_res.point_data_float, count)
	if bad_v >= 0:
		push_error("[relight] %s: non-finite derived geometry (scale/rot/pos overflow) at vertex %d (field '%s')"
				% [path, bad_v, _geometry_bad_field(base_res.point_data_float, bad_v)])
		return null

	# Fill the material buffer's object-space position slot from the builder's CENTERED
	# positions (base_res.xyz) so it matches exactly what the GDGS render path / instance
	# matrix consume; w carries the label for possible future per-light masking.
	var centered: PackedVector3Array = base_res.xyz
	for i in count:
		var m := i * MATERIAL_FLOATS
		attr[m + 8] = centered[i].x
		attr[m + 9] = centered[i].y
		attr[m + 10] = centered[i].z
		attr[m + 11] = float(label_arr[i])

	var res := RelightGaussianResourceScript.new()
	res.point_count = base_res.point_count
	res.point_data_float = base_res.point_data_float
	res.point_data_byte = base_res.point_data_byte
	res.xyz = base_res.xyz
	res.aabb = base_res.aabb
	res.attr_data_byte = attr.to_byte_array()
	res.relight_schema_version = ver
	res.albedo_rgb = albedo_rgb
	res.normal_xyz = normal_xyz
	res.rough = rough_arr
	res.trans = trans_arr
	res.emission_rgb = emission_rgb
	res.label = label_arr
	return res


# First vertex whose built position/covariance/opacity is NaN/Inf, else -1 (see the call site).
static func _first_nonfinite_geometry(pts: PackedFloat32Array, count: int) -> int:
	var stride: int = GaussianResourceBuilder.STRUCT_SIZE
	for i in count:
		var b := i * stride
		if not is_finite(pts[b] + pts[b + 1] + pts[b + 2] + pts[b + 4] + pts[b + 5] + pts[b + 6]
				+ pts[b + 7] + pts[b + 8] + pts[b + 9] + pts[b + 10]):
			return i
	return -1


# Name of the first non-finite built geometry float of `vertex` (diagnostic only; runs once, on refusal).
static func _geometry_bad_field(pts: PackedFloat32Array, vertex: int) -> String:
	var names := {0: "pos.x", 1: "pos.y", 2: "pos.z", 4: "cov_xx", 5: "cov_xy", 6: "cov_xz", 7: "cov_yy",
			8: "cov_yz", 9: "cov_zz", 10: "opacity"}
	for k in names:
		if not is_finite(pts[vertex * GaussianResourceBuilder.STRUCT_SIZE + k]):
			return names[k]
	return "?"


# Name of the first float column of the row at `base` that is NaN/Inf, else "".
static func _first_nonfinite(data: PackedByteArray, base: int, cols: Array, offs: PackedInt32Array) -> String:
	for k in offs.size():
		if not is_finite(data.decode_float(base + offs[k])):
			return cols[k]
	return ""


# Header re-scan for what the vendored reader hides: a duplicated property name within an
# element, the byte offset where data starts, and the total file length.
static func _scan_header(path: String) -> Dictionary:
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return {}
	f.get_line() # magic (already validated by the reader)
	var seen := {}
	var el := ""
	var dup := ""
	while not f.eof_reached():
		var line := f.get_line().strip_edges()
		if line == "end_header":
			break
		var parts := line.split(" ", false)
		if parts.size() >= 2 and parts[0] == "element":
			el = parts[1] + "#" + str(seen.size())
		elif parts.size() >= 3 and parts[0] == "property" and dup == "":
			var key: String = el + "/" + parts[parts.size() - 1]
			if seen.has(key):
				dup = parts[parts.size() - 1]
			seen[key] = true
	return {"dup": dup, "data_start": f.get_position(), "file_len": f.get_length()}


# Scan just the PLY header (cheap) for `comment splat_relight_schema N`.
# Returns N, or -1 if absent / malformed / not a PLY.
static func _read_schema_version(path: String) -> int:
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return -1
	var magic := f.get_line().strip_edges()
	if magic != "ply":
		return -1
	var found := -1
	while not f.eof_reached():
		var line := f.get_line().strip_edges()
		if line == "end_header":
			break
		var parts := line.split(" ", false)
		if parts.size() >= 3 and parts[0] == "comment" and parts[1] == "splat_relight_schema":
			if parts[2].is_valid_int():
				found = int(parts[2])
	return found
