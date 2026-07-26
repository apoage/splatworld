@tool
extends GaussianResource
class_name RelightGaussianResource

# Extended relightable Gaussian resource (schema `splat_relight_schema`, v1 or v2).
#
# is-a GaussianResource so it drops straight into GaussianSplatNode.gaussian and
# flows through the UNTOUCHED GDGS render path (the standard 60-float/240-byte
# point_data_byte is populated exactly as GDGS builds it). The relight compute
# pass consumes `attr_data_byte` — a per-splat std430 material buffer packed as
# four vec4 (64 bytes/splat), SAME splat order as point_data_byte:
#     vec4(albedo.rgb, rough)
#     vec4(nx, ny, nz, trans)
#     vec4(pos_obj.xyz, label)   # object-space CENTERED position (point/spot light L)
#     vec4(emission.rgb, pad)    # schema v2 unlit additive emission (0 for v1 assets)
#
# The raw per-property arrays are kept for the headless data gate (range / unit /
# label checks); they are not consumed at render time.

@export var attr_data_byte: PackedByteArray          # per-splat material buffer, 64 B/splat
@export var relight_schema_version: int = 0

# Raw material attributes (data-gate only; render reads attr_data_byte).
@export var albedo_rgb: PackedFloat32Array           # count * 3
@export var normal_xyz: PackedFloat32Array           # count * 3
@export var rough: PackedFloat32Array                # count
@export var trans: PackedFloat32Array                # count
@export var emission_rgb: PackedFloat32Array         # count * 3 (schema v2; 0 for v1)
@export var label: PackedByteArray                   # count
