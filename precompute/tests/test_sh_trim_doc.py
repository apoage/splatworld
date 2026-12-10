"""Pins every `file:line` cite in docs/2026-12-06-sh-trim-investigation.md (T71-rework-1).

Each cite is DERIVED here by searching the cited file for the cited code text (like
test_docs_truth does), then required to appear verbatim in the doc. A cite shifted by one line
turns this RED; so does a new cite to a known file that is not registered below."""
import os
import re

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOC = "docs/2026-12-06-sh-trim-investigation.md"
G = "godot/addons/gdgs/"
RN = G + "runtime/render/"
R = "godot/relight/"
T = R + "tools/"

FILES = {
    "gaussian_resource_builder.gd": G + "importers/builders/gaussian_resource_builder.gd",
    "gaussian_scene_registry.gd": RN + "gaussian_scene_registry.gd",
    "gaussian_gpu_state_cache.gd": RN + "gaussian_gpu_state_cache.gd",
    "gaussian_renderer.gd": RN + "gaussian_renderer.gd",
    "gsplat_projection.glsl": RN + "shaders/compute/gsplat_projection.glsl",
    "gsplat_render.glsl": RN + "shaders/compute/gsplat_render.glsl",
    "gaussian_resource.gd": G + "runtime/resources/gaussian_resource.gd",
    "gaussian_import_plugin.gd": G + "importers/gaussian_import_plugin.gd",
    "standard_ply_decoder.gd": G + "importers/decoders/standard_ply_decoder.gd",
    "compressed_ply_decoder.gd": G + "importers/decoders/compressed_ply_decoder.gd",
    "sog_decoder.gd": G + "importers/decoders/sog_decoder.gd",
    "splat_decoder.gd": G + "importers/decoders/splat_decoder.gd",
    "relight.glsl": R + "relight.glsl",
    "relight_pass.gd": R + "relight_pass.gd",
    "relight_ply_loader.gd": R + "relight_ply_loader.gd",
    "relight_controller.gd": R + "relight_controller.gd",
    "relight_gaussian_resource.gd": R + "relight_gaussian_resource.gd",
    "relight_smoke.gd": T + "relight_smoke.gd",
    "relight_sign_gate.gd": T + "relight_sign_gate.gd",
    "relight_flashlight_gate.gd": T + "relight_flashlight_gate.gd",
    "2026-07-18-perf-3b-findings.md": "docs/2026-07-18-perf-3b-findings.md",
    "carpet_smoke.gd": T + "carpet_smoke.gd",
    "splat_studio_smoke.gd": T + "splat_studio_smoke.gd",
    "CLAUDE.md": "godot/CLAUDE.md",
    "decisions.md": "docs/decisions.md",
    "test_blender_carpet_export.py": "precompute/tests/test_blender_carpet_export.py",
}

B = "gaussian_resource_builder.gd"
REG = "gaussian_scene_registry.gd"
CACHE = "gaussian_gpu_state_cache.gd"
PROJ = "gsplat_projection.glsl"
# (basename, start anchor text, end anchor text or None); an optional 4th element = nth match of the
# start anchor (1-based, default 1)
CITES = [
    (B, "const STRUCT_SIZE := 60", None),
    (B, "const SH_FLOAT_COUNT := 48", None),
    (B, "sh_coeffs.resize(count * SH_FLOAT_COUNT)", None),
    (B, "if sh_coeffs.size() != count * SH_FLOAT_COUNT:", None),
    ("relight_sign_gate.gd", "var sb := i * 48", None),
    ("relight_flashlight_gate.gd", "var sb := i * 48", None),
    ("standard_ply_decoder.gd", "const SH_COEFF_COUNT := 48", None),
    ("compressed_ply_decoder.gd", "const SH_COEFF_COUNT := 48", None),
    ("splat_decoder.gd", "const SH_COEFF_COUNT := 48", None),
    ("sog_decoder.gd", "const SH_COEFF_COUNT := 48", None),
    ("2026-07-18-perf-3b-findings.md", "CARPET_PERF count=2405519 frame-ms=5.538", None),
    (B, "points.resize(count * STRUCT_SIZE)", None),
    (B, "points[base + 0] = pos.x", "points[base + 2] = pos.z"),
    (B, "points[base + 3] = 0.0", None),
    (B, "points[base + 4] = cov_3d.x[0]", "points[base + 9] = cov_3d.z[2]"),
    (B, "points[base + 10] = clampf", None),
    (B, "points[base + 11] = 0.0", None),
    (B, "var sh_offset := i * SH_FLOAT_COUNT", "points[base + 12 + j] = sh_coeffs"),
    (B, "resource.point_data_float = points", "resource.point_data_byte = points.to_byte_array()"),
    (REG, "const FLOATS_PER_SPLAT := 60", None),
    (REG, "if not unique_resources.has(gaussian):", "resource_start_index = unique_resources[gaussian]"),
    (REG, "resource_start_index = merged_point_data.size() / (FLOATS_PER_SPLAT", None),
    (REG, "merged_point_data.append_array(entry.point_data_byte)", None),
    (REG, "var expected_size := point_count * FLOATS_PER_SPLAT", "push_warning(\"[gdgs] GaussianResource data size mismatch"),
    (CACHE, "const MAX_RENDER_STATES := 4", None),
    (CACHE, "const FLOATS_PER_SPLAT := 60", None),
    (CACHE, 'state.descriptors["splats"] = state.context.create_storage_buffer(unique_data_size)', None),
    (CACHE, 'state.descriptors["uniforms"] = state.context.create_uniform_buffer(8 * 4)', None),
    (CACHE, "var projection_set: RID", 'state.shaders["projection"], 0)'),
    ("gaussian_renderer.gd", 'buffer_update(state.descriptors["uniforms"].rid, 0, 8 * 4', None),
    ("gaussian_renderer.gd", 'state.pipelines["gsplat_projection"].call(', None),
    ("gaussian_renderer.gd", "RelightPass.run(state, point_count)", None),
    (PROJ, "struct Splat {", "};"),
    (PROJ, "Splat splat_buffer[];", None),
    (PROJ, "float is_visible = model_matrix[0][3];", "if (is_visible < 0.5) return;"),
    (PROJ, "layout(push_constant) restrict readonly uniform PushConstants {", None),
    (PROJ, "vec3 get_color(in vec3 view_dir", "SH_COEFFICIENTS(15) * SH_C3_6", 1),
    (PROJ, "const Splat splat = splat_buffer[", None),
    (PROJ, "data.color = vec4(get_color(", None),
    ("gsplat_render.glsl", "data = culled_buffer[sort_buffer[(bounds.x + sort_offset)", None),
    ("gsplat_render.glsl", "RasterizeData target_data = culled_buffer[sort_buffer[", None),
    ("gaussian_resource.gd", "Each splat occupies 60 float32 values", None),
    ("gaussian_import_plugin.gd", "func _get_format_version() -> int:", "return 5"),
    ("standard_ply_decoder.gd", "var coeff_offset := sh_offset + 3 + coeff_idx * 3", '"f_rest_%d" % (coeff_idx + 30)'),
    ("compressed_ply_decoder.gd", "for coeff_idx in range(sh_coeffs_per_channel):", "sh_data[sh_base + coeff_idx + sh_coeffs_per_channel * 2])"),
    ("sog_decoder.gd", "var dst := sh_offset + 3 + coeff_idx * 3", None),
    ("splat_decoder.gd", "sh_coeffs[sh_offset + 0] = (float(data[base + 24])", "sh_coeffs[sh_offset + 2] = (float(data[base + 26])"),
    ("relight.glsl", "Material m = materials[si.y];", None),
    ("relight.glsl", "vec4 prev = culled_buffer[id].color;", None),
    ("relight.glsl", "if (pc.misc.x == MODE_RAW) {", "culled_buffer[id].color = vec4(albedo, prev.a);"),
    ("relight.glsl", "culled_buffer[id].color = vec4(vc, prev.a);", None),
    ("relight.glsl", "culled_buffer[id].color = vec4(color, prev.a);", None),
    ("relight_pass.gd", "if _material_bytes.is_empty() or _material_count <= 0:", None),
    ("relight_pass.gd", "# merged_point_data.size() / 240.", None),
    ("relight_ply_loader.gd", 'var sh_coeffs: PackedFloat32Array = canonical["sh_coeffs"]', None),
    ("relight_ply_loader.gd", "# SH-DC slot so the UNTOUCHED GDGS get_color()", None),
    ("relight_ply_loader.gd", "sh_coeffs[sh_base + 0] = (ar - 0.5) / SH_C0", "sh_coeffs[sh_base + 2] = (ab - 0.5) / SH_C0"),
    ("relight_ply_loader.gd", "const SH_FLOAT_COUNT := 48", None),
    ("relight_ply_loader.gd", "var sh_base := i * SH_FLOAT_COUNT", None),
    ("relight_ply_loader.gd", "var stride: int = GaussianResourceBuilder.STRUCT_SIZE", None),
    ("relight_ply_loader.gd", "var stride: int = GaussianResourceBuilder.STRUCT_SIZE", "return -1"),
    ("relight_ply_loader.gd", 'var names := {0: "pos.x"', '8: "cov_yz", 9: "cov_zz", 10: "opacity"}'),
    ("relight_ply_loader.gd", "pts[vertex * GaussianResourceBuilder.STRUCT_SIZE + k]", None),
    ("relight_controller.gd", 'const ASSET_PATH := "res://gs_assets/pxl_144634.vply"', None),
    ("relight_controller.gd", "RelightPass.set_materials(res.attr_data_byte, res.point_count)", None),
    ("relight_controller.gd", "add_child(_splat)", None),
    ("relight_gaussian_resource.gd", "flows through the UNTOUCHED GDGS render path (the standard 60-float/240-byte", None),
    ("relight_smoke.gd", "const FLOATS_PER_SPLAT := 60", None),
    ("relight_smoke.gd", "const BYTES_PER_SPLAT := 240", None),
    ("relight_smoke.gd", "if res.point_data_byte.size() != count * BYTES_PER_SPLAT:", "problems.append(\"point_data_byte=%d"),
    ("relight_smoke.gd", "if res.point_data_float.size() != count * FLOATS_PER_SPLAT:", "problems.append(\"point_data_float=%d"),
    ("relight_smoke.gd", "var pb := i * FLOATS_PER_SPLAT", None),
    ("relight_smoke.gd", "checksum += res.point_data_float[si * FLOATS_PER_SPLAT]", None),
    ("carpet_smoke.gd", "const BYTES_PER_SPLAT := 240", None),
    ("carpet_smoke.gd", "unique upload points (point_data_byte/240)", None),
    ("carpet_smoke.gd", "var upload_pts: int = registry.get_point_data_byte().size() / BYTES_PER_SPLAT", None),
    ("splat_studio_smoke.gd", "const BYTES_PER_SPLAT := 240", None),
    ("CLAUDE.md", "- **Heavy Gaussian data** (60 floats = **240 B/splat**", None),
    ("test_blender_carpet_export.py", "loads the 2.4M-splat hero pair (~0.75 GB resident", None),
    ("decisions.md", "`shaders/compute/gsplat_projection.glsl` — renamed uniform pad", "safety-net clamp after the atomicAdd"),
]

def _lines(base):
    with open(os.path.join(REPO, FILES[base]), encoding="utf-8") as f:
        return f.read().split("\n")


def _find(base, text, start=0, nth=1):
    seen = 0
    for i, ln in enumerate(_lines(base)[start:], start + 1):
        if text in ln:
            seen += 1
            if seen == nth:
                return i
    raise AssertionError(f"anchor text not found in {FILES[base]}: {text!r}")


def derive(entry):
    base, start_txt, end_txt = entry[0], entry[1], entry[2]
    nth = entry[3] if len(entry) > 3 else 1
    s = _find(base, start_txt, 0, nth)
    if end_txt is None:
        return f"{base}:{s}"
    e = _find(base, end_txt, s - 1)
    if base == PROJ and end_txt.startswith("SH_COEFFICIENTS(15)"):
        e += 1  # closing brace of get_color
    return f"{base}:{s}-{e}"


def _doc():
    with open(os.path.join(REPO, DOC), encoding="utf-8") as f:
        return f.read()


def test_every_registered_cite_matches_the_source_and_appears_in_the_doc():
    doc = _doc()
    for entry in CITES:
        want = derive(entry)
        assert want + "`" in doc or want + " " in doc or want + ")" in doc or want + "," in doc \
            or want + ";" in doc or want + ":" in doc or want + "." in doc, \
            f"doc cite drifted or missing: source says `{want}` (anchor {entry[1]!r})"


def test_no_unregistered_or_stale_cite_in_the_doc():
    allowed = {derive(e) for e in CITES}
    pat = re.compile(r"(?<![\w.-])(" + "|".join(re.escape(b) for b in FILES) + r"):(\d+(?:-\d+)?)\b")
    found = {f"{m.group(1)}:{m.group(2)}" for m in pat.finditer(_doc())}
    assert found, "doc has no file:line cites"
    bad = sorted(found - allowed)
    assert not bad, f"doc cites not matching any registered source anchor (shifted or unregistered): {bad}"
    # a cite to an unknown file:line would dodge the check above
    anyc = re.findall(r"([\w.-]+\.(?:gd|glsl|py|md|sh|json|tscn|yml)):\d+", _doc())
    unknown = sorted({c for c in anyc if c not in FILES})
    assert not unknown, f"doc cites files this test does not know: {unknown}"


def test_doc_states_the_corrected_claims():
    d = _doc()
    assert "4 files" in d and "undercount" in d  # the old estimate is named as wrong
    assert "HYPOTHESIS" in d and "CONFIRMED arithmetic" in d
    assert "max(vec3(0)" in d
    assert "_get_format_version" in d
    assert "T71b" in d and "T71a" in d


def test_bare_claude_md_cite_is_always_godot_claude_md():
    """`CLAUDE.md:N` resolves to godot/CLAUDE.md here; a root CLAUDE.md cite must not hide behind it."""
    d = _doc()
    for m in re.finditer(r"CLAUDE\.md:\d+", d):
        assert d[max(0, m.start() - 6):m.start()] == "godot/", f"ambiguous CLAUDE.md cite at {m.group(0)}"


def test_doc_pins_the_two_stride_warning_and_has_no_refuted_split():
    d = _doc()
    assert "canonical" in d and "GPU pack stride" in d and "naive" in d
    assert "60 % count-bound" not in d and "T67 measured" not in d
