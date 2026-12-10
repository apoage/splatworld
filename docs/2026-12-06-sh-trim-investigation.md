# SH-trim investigation (T71, serves G19; corrected by T71-rework-1 after R79)

Question (owner): "if we can cut for free we cut, but is the cut actually free, doesn't it degrade visuals?"
Tags: **CONFIRMED** = read in code or ran here; **PLAUSIBLE** = inferred, not measured; **HYPOTHESIS** = a guess that one named measurement settles.
Probe: `godot/relight/tools/sh_trim_probe.py` (read-only, numpy, headless; R79 re-ran it and hand-checked it against GDGS `get_color` to 1e-16). Raw output was run on main-tree data; no asset/dataset was written.
Cite format: every `file:line` below is pinned by `precompute/tests/test_sh_trim_doc.py`, which derives the line from the cited code text; a drifted cite turns that test RED. Cites are by basename (all unique in the cited trees); GDGS files live under `godot/addons/gdgs/`, ours under `godot/relight/`.

## Short answer
For every asset the relight pipeline ships (`.vply`/`.relightply`) the trim is **already free and already done in content**: those files carry no SH bands 1-3, the loader zero-fills them, and neither MODE_RELIT nor MODE_RAW nor the debug view ever lets them reach a pixel. What is *not* free is the VRAM: the zeros still occupy 180 of the 240 B per splat. Reclaiming that is a runtime layout change (GDGS diff), pixel-identical for relight assets, no PLY schema change. The VRAM saving is **CONFIRMED arithmetic per UNIQUE splat**; a frame-time gain is only a **HYPOTHESIS** (section 6). The only visual loss is for **vanilla 3DGS data shown with no relight material registered**: measured ~30 dB PSNR-like on the hero, ~20.6 dB on the cactus.

## 1. The 240 B/splat buffer (CONFIRMED)
60 floats per splat: `STRUCT_SIZE := 60` (`gaussian_resource_builder.gd:6`) with `SH_FLOAT_COUNT := 48` (`gaussian_resource_builder.gd:7`), `FLOATS_PER_SPLAT := 60` (`gaussian_scene_registry.gd:5`), GLSL `struct Splat` (`gsplat_projection.glsl:33-40`). `FLOATS_PER_SPLAT := 60` at `gaussian_gpu_state_cache.gd:13` is **dead** (nothing reads it; the splats SSBO is sized from the registry's byte count, `gaussian_gpu_state_cache.gd:118`). The earlier draft listed it as a required edit; it is not.

| floats | bytes | content | builder line |
|---|---|---|---|
| 0-2 | 0-11 | position | `gaussian_resource_builder.gd:83-85` |
| 3 | 12 | time (reveal anim) | `gaussian_resource_builder.gd:86` |
| 4-9 | 16-39 | covariance (6) | `gaussian_resource_builder.gd:92-97` |
| 10 | 40 | opacity | `gaussian_resource_builder.gd:99` |
| 11 | 44 | pad | `gaussian_resource_builder.gd:100` |
| 12-14 | 48-59 | **SH deg 0** (DC, RGB) = `sh_coefficients[0..2]` | `gaussian_resource_builder.gd:102-104` |
| 15-59 | 60-239 | **SH deg 1-3** (15 coeffs x 3 -> 45 floats, interleaved RGB per coeff) | same loop |

So 15 floats (60 B) are needed for a DC-only splat; 45 floats = **180 B/splat (75 %)** are bands 1-3. (The first draft cited these builder rows 17-22 lines too high; R79 MIN-5 corrected them and I re-verified each against the vendored file.)

## 2. What the rasterizer consumes (CONFIRMED)
- Only `gsplat_projection.glsl` reads the splat buffer (`gsplat_projection.glsl:52` declares it, `gsplat_projection.glsl:173` loads the whole `Splat` before any culling). Its `get_color()` (`gsplat_projection.glsl:104-131`, SH deg 0-3) result is written to `data.color` at `gsplat_projection.glsl:231`.
- The splats SSBO is bound **only** in the projection descriptor set (`gaussian_gpu_state_cache.gd:132-142`). Sort, boundaries and raster bind other buffers; raster reads `culled_buffer` only (`gsplat_render.glsl:88`, `gsplat_render.glsl:145`).
- Frame order: projection (`gaussian_renderer.gd:75`), then `RelightPass.run` (`gaussian_renderer.gd:78`), then sort. Same frame, synchronous: there is no frame in which projection colour is shown when a material buffer is registered.
- `relight.glsl` overwrites `culled_buffer[id].color.rgb` in every branch and keeps only `.a` (`relight.glsl:175`): RAW at `relight.glsl:177-178`, debug viz at `relight.glsl:219`, RELIT at `relight.glsl:273`. It indexes `materials[si.y]` (`relight.glsl:172`), never SH.
- `RelightPass.run` is a no-op when no materials are registered (`relight_pass.gd:358`). `relight_controller.gd:45` calls `set_materials` before `add_child` (`relight_controller.gd:51`), so the controller path has no unshaded frame.
- The loader writes `sh_dc = (albedo-0.5)/SH_C0` (`relight_ply_loader.gd:249-251`, comment at `relight_ply_loader.gd:246`) so untouched GDGS reproduces albedo; bands 1-3 stay zero (canonical `sh_coeffs` is resize-zero-filled, `gaussian_resource_builder.gd:23`, `relight_ply_loader.gd:173`).

R79 path-by-path result (re-derived from the cites above): bands 1-3 **never reach a pixel** when a relight asset is registered: RELIT, RAW, debug viz, first frame, and MIXED scenes (a vanilla node in a scene with relight materials is overwritten by `materials[si.y]`, which is the known D9 mis-shade, not an SH display). Where `RelightPass.run` early-returns (no materials, shader load failure; `relight_pass.gd:358`), GDGS *does* display projection colour, but for relight assets that colour is `max(0, 0.5 + dc*SH_C0)` over exact-zero bands = albedo, so trimming still cannot change the pixels (ULP-level only: FMA contraction may differ between shader variants). The sole path where a trim changes pixels: **a scene with no relight material registered that renders a vanilla SH asset** (M0 cactus smoke, render tools). More precise wording than the first draft: "only scenes with no relight material registered".

## 3. What our assets contain (CONFIRMED, probe + header reads)
- `assets/built/*/asset.vply`, `godot/gs_assets/*.vply|*.relightply`: header properties are x,y,z,scale,rot,opacity,albedo_rgb,n,rough,trans,label (R79 read all 11 headers; none has `f_rest_*`; the writer defines no such field). Bands 1-3 do not exist on disk; the loader never reads an `f_rest` column even if a file had one. Fraction non-zero = 0 by construction.
- The header comment says `splat_relight_schema 1` in these files while CLAUDE.md says 2. This is not doc drift: the files predate the v2 emission bump and v1 is a supported read version (R79 check 2).
- Vanilla inputs (what the plain GDGS path would render), probe over sampled splats (cactus: all):

| file | splats sampled | f_rest non-zero | energy ratio rest/DC (b1 / b2 / b3) |
|---|---|---|---|
| godot/gs_assets/cactus_142k.ply | 139 410 / 139 410 | 95.8 % | 0.152 (0.025 / 0.051 / 0.076) |
| pxl_144634/train_base.ply (hero, 2.41 M) | 200 000 | 96.8 % | 0.0186 (0.0046 / 0.0068 / 0.0072) |
| pxl_131945/train_base.ply (2.08 M) | 200 000 | 99.0 % | 0.0170 (0.0041 / 0.0061 / 0.0068) |
| pxl_144634/train_base_clean.ply (1.41 M) | 200 000 | 97.3 % | 0.0264 |

## 4. Free or not?
- **RELIT: free, pixel-identical (CONFIRMED by code path).** Final colour = `relight.glsl:273`, from material buffer + lights only; SH never enters.
- **RAW: free for relight assets (CONFIRMED)**: RAW = albedo from the material buffer (`relight.glsl:177-178`); these assets carry no view-dependent colour at all.
- **Only loss: vanilla 3DGS data with no relight material registered.** Probe evaluates the exact GDGS `get_color()` (formula copied from `gsplat_projection.glsl:104-131`) with deg 0-3 vs DC only, 64 uniformly random view directions per splat, colours clamped >=0 as in GDGS, PSNR on [0,1]-clamped colour:

| file | mean abs diff | p95 | p99 | max | PSNR-like |
|---|---|---|---|---|---|
| cactus_142k.ply | 0.069 | 0.202 | 0.296 | 1.06 | 20.6 dB |
| pxl_144634 train_base (hero) | 0.021 | 0.066 | 0.116 | 0.478 | 30.2 dB |
| pxl_131945 train_base | 0.020 | 0.063 | 0.109 | 0.441 | 30.6 dB |
| pxl_144634 train_base_clean | 0.022 | 0.072 | 0.123 | 0.477 | 29.5 dB |

Caveats (honest): per-splat colour error over *uniformly random* directions (a rotation-invariant statistic, so the GDGS world-vs-object view_dir frame does not bias it), not rendered-image error: alpha blending averages some of it away and real viewing directions are a subset, so PLAUSIBLE that image PSNR is higher. The cactus (deliberate close-view object) loses clearly; photogrammetry heroes lose ~2 % energy. Only deg-0-vs-full was run; no per-band PSNR.

## 5. What a layout change really touches (replaces the first draft's "GDGS diff in 4 files")
The first draft undercounted. Every place that assumes 60 floats / 240 B (R79 MIN-1, each cite re-verified here):

**Vendored GDGS (`godot/addons/gdgs/`):**
- `gaussian_resource_builder.gd:6` `STRUCT_SIZE`, `gaussian_resource_builder.gd:7` `SH_FLOAT_COUNT`, the pack loop `gaussian_resource_builder.gd:102-104`, and `points.resize` at `gaussian_resource_builder.gd:56`.
- `gaussian_scene_registry.gd:5` `FLOATS_PER_SPLAT`, used at `gaussian_scene_registry.gd:91` (the `resource_start_index` = `si.y` indirection assumes ONE global stride for the merged buffer) and at `gaussian_scene_registry.gd:180-182` (size check: a mismatched resource is rejected with a warning and renders nothing).
- `gsplat_projection.glsl:33-40` (`struct Splat`), `gsplat_projection.glsl:104-131` (`get_color`, must keep its `max(vec3(0), ...)`), `gsplat_projection.glsl:231` (the call).
- `gaussian_resource.gd:7` (comment only).
- `gaussian_import_plugin.gd:20-21`: `_get_format_version` returns 5. Under (G) (builder output changes) it **must be bumped**: otherwise `.res` files already imported under `godot/.godot/imported` keep 240 B/splat and the registry size check (`gaussian_scene_registry.gd:180-182`) drops them. Under (S) resources stay 240 B: NO bump, and the per-resource size check at `gaussian_scene_registry.gd:180-182` must keep 60. Only vanilla `.ply`/`.splat`/`.sog` resources are imported through this plugin; `.vply`/`.relightply` have no `.import` file and are built by `relight_ply_loader.gd` at load, so the re-import affects vanilla assets only.
- `gaussian_gpu_state_cache.gd:13` is dead (see section 1): no edit needed.

**Ours:**
- `relight_ply_loader.gd:329` and `relight_ply_loader.gd:343` use `STRUCT_SIZE` (follow it automatically if the builder changes globally); the SH write at `relight_ply_loader.gd:249-251` stays valid.
- Gates that assert 240 B and go RED by design: `relight_smoke.gd:29` + `relight_smoke.gd:30` + `relight_smoke.gd:86-87` (the `point_data_byte` size check, BYTES_PER_SPLAT) + `relight_smoke.gd:88-89` (the `point_data_float` size check, FLOATS_PER_SPLAT) + `relight_smoke.gd:236` (the checksum reads `point_data_float[si * FLOATS_PER_SPLAT]`); `carpet_smoke.gd:76` + `carpet_smoke.gd:195` (both RED by design under any option that changes the merged byte count). `splat_studio_smoke.gd:49` is a dead const.
- Not RED but layout-coupled, so a T71b implementer must re-check them: `relight_smoke.gd:148` (the T62 geometry scan, `pb := i * FLOATS_PER_SPLAT`, reads offsets pb+4..10 which survive a 15-float layout, but the stride constant is a layout assumption and must follow the new stride) and the comment at `carpet_smoke.gd:11` (`point_data_byte/240`, comment only; the code at `carpet_smoke.gd:195` is the real use).
- Loader geometry scan: `relight_ply_loader.gd:329-335` (`_first_nonfinite_geometry`, stride = `STRUCT_SIZE`) and `relight_ply_loader.gd:340-341` (`_geometry_bad_field` names offsets 0-2 and 4-10) hard-code float offsets 0-10 of the struct. Those offsets (position, time-pad skipped, covariance, opacity) are identical in a 15-float layout, so they STAY VALID; only the stride follows `STRUCT_SIZE`.
- Comments/docs that cite the figure: `relight_pass.gd:141`, `relight_gaussian_resource.gd:8`, `godot/CLAUDE.md:40`, `test_blender_carpet_export.py:927`, and the plugin-diff log in `docs/decisions.md` (the T-dropout entry at `decisions.md:331-333` already patches the projection shader and renderer: a re-vendor must re-apply it).

Realistic scope for (G): about 5 GDGS files + 3 of ours + 2 gates + docs, plus the import `format_version` bump and a re-import of the cached vanilla GDGS resources. Under (S) the resources and `relight_smoke.gd` stay as they are; the merge stride at `gaussian_scene_registry.gd:91`, the projection shader and `carpet_smoke.gd:195` (merged bytes) change.

### Two different strides share one constant (R83 MINOR-1c): do NOT make the naive edit
`SH_FLOAT_COUNT := 48` (`gaussian_resource_builder.gd:7`) is used for two unrelated strides:
- **Canonical per-splat SH stride (48 floats; STAYS 48).** `gaussian_resource_builder.gd:23` (`sh_coeffs.resize`) and the validation at `gaussian_resource_builder.gd:46` (`sh_coeffs.size() != count * SH_FLOAT_COUNT` rejects the resource). Every decoder fills this canonical array with its own private constant: `standard_ply_decoder.gd:7`, `compressed_ply_decoder.gd:9`, `splat_decoder.gd:7`, `sog_decoder.gd:6` (all `SH_COEFF_COUNT := 48`). Ours: `relight_ply_loader.gd:29` (local `SH_FLOAT_COUNT := 48`, used at `relight_ply_loader.gd:248`), and the canonical writes `i * 48` in `relight_sign_gate.gd:142` and `relight_flashlight_gate.gd:140`.
- **GPU pack stride (60 floats today; THE ONE THAT CHANGES to 15).** `gaussian_resource_builder.gd:102-104` (`sh_offset := i * SH_FLOAT_COUNT` and the `for j in SH_FLOAT_COUNT` copy into `points[base + 12 + j]`).
A naive `SH_FLOAT_COUNT := 3` edit would break the canonical resize/validation (`gaussian_resource_builder.gd:23`, `gaussian_resource_builder.gd:46`) and desynchronise every decoder, `relight_ply_loader.gd:248` and the two gates above (each hard-codes 48). T71b must split the constant (e.g. keep `SH_FLOAT_COUNT` = 48 for canonical use and add a separate GPU-side constant for the pack loop) or copy only `sh_coeffs[0..2]` in the pack loop. The `relight_ply_loader.gd:249-251` SH-DC write stays valid only if the canonical stride stays 48.

### Vanilla and other formats (R79 MIN-2)
A **global** builder change silently drops bands 1-3 for every importer, because all decoders feed the same canonical 48-float `sh_coeffs`: `.ply` (`standard_ply_decoder.gd:72-75` reads `f_rest_*`), `.compressed.ply` (`compressed_ply_decoder.gd:133-137` writes the bands), and `.sog` (`sog_decoder.gd:208`). `.splat` is DC-only by format (`splat_decoder.gd:57-59`), so it loses nothing. Options:

| layout option | VRAM saved | cost / risk |
|---|---|---|
| (G) global 15-float layout | 180 B/unique splat for everything | simplest GDGS diff (list above); all vanilla/compressed/sog assets lose view-dependent colour (cactus 20.6 dB, heroes ~30 dB per section 4); needs the format_version bump |
| (R) per-RESOURCE flag / variable stride | per flagged resource | expensive: the merged SSBO has one stride and one index space and `relight.glsl:172` indexes `materials[si.y]` by that index, so two buffers or variable strides change `si.y` semantics: touches `relight.glsl`, `set_materials_multi` ordering and D9's per-node offset plan. The scene-wide Uniforms block (`gaussian_gpu_state_cache.gd:126` + `gaussian_renderer.gd:70`, an exact 8x4 B block whose pad slot `sort_capacity` already consumed) is NOT the natural home for a per-resource flag; the per-instance mat4 has spare slots instead ([0][3] is already the visibility flag, `gsplat_projection.glsl:177-178`; [1][3]/[2][3] are free), so the flag itself is cheap. The real cost of (R) is the variable stride vs the single `si.y` index space (above). The projection push constant is already the 128 B minimum (`gsplat_projection.glsl:92`, two mat4), so nothing can be added there either. More edits on top of the already-patched T-dropout files = higher re-vendor conflict risk |
| (S) per-SCENE repack | VRAM only (not host RAM) | registry repacks to 15 floats at merge time when every registered resource is SH-free (e.g. all are `RelightGaussianResource`), with a projection shader variant; vanilla-only scenes keep 60. Keeps one stride per scene and needs no format bump. UNQUANTIFIED cost (not measured): a GDScript repack loop is O(unique splats) (a 45-float strip of 2.41 M splats is likely seconds per registry rebuild; PLAUSIBLE, not timed) plus a second projection shader/pipeline to load in the cache. Cheaper variant: the loader emits a 15-float copy for `RelightGaussianResource` up front, so the merge only concatenates |

Interaction with the documented GDGS push-constant re-vendor patch: the Godot 4.7 push-constant fix and the sort-capacity patch (`docs/decisions.md`, plugin-diff log; "re-apply on any re-vendor") already touch `gaussian_renderer.gd`, `gaussian_gpu_state_cache.gd` and `gsplat_projection.glsl`. The union of those patches covers those three files; (G) touches only `gsplat_projection.glsl` among them (`gaussian_gpu_state_cache.gd:13` is dead and the renderer is unaffected), (S) touches all three. Either way the layout diff adds to what must be re-applied on every upstream re-vendor and must be logged there (CLAUDE.md rule).

### Size comparison (R79 MIN-3 correction)
The first draft compared "`.vply` 79 MB hero 131945 vs 160 MB `.ply` for 2.08 M splats". That is misleading: the 160 MB file is `assets/built/pxl_131945/asset.ply`, which uses the relight schema and also has no `f_rest` (2,075,806 splats x 77 B = 159.8 MB), and the 79 MB `.vply` has 1,029,572 splats (x 77 B = 79.3 MB). The 2x gap is splat count from the cleaning pass, **not** SH bands. On-disk size is unaffected by SH either way.

## 6. Benefit, stated honestly (R79 MIN-4, NIT-1)
**VRAM: CONFIRMED arithmetic, per UNIQUE splat.** The registry dedups by resource (`gaussian_scene_registry.gd:90-96`), so the splats SSBO scales with UNIQUE splats, not "1.5 M visible". Saving = 180 B x unique splats:
- budget carpet (2 x s14 variants, 148,272 + 171,823 = 320,095 unique): **~58 MB** (57.6 MB), not 270 MB;
- controller default `pxl_144634.vply` (`relight_controller.gd:14`, 1,406,945 splats): 253 MB;
- the 2.41 M perf hero `pxl_144634.relightply` (2,405,519 splats): 433 MB (577 MB -> 144 MB).
The splats SSBO is allocated once per render state (`gaussian_gpu_state_cache.gd:118`, up to `MAX_RENDER_STATES` = 4 at `gaussian_gpu_state_cache.gd:12`), so the saving multiplies by the number of live viewport sizes. Host RAM: the resource holds `point_data_float` and `point_data_byte` (`gaussian_resource_builder.gd:108-109`) and the registry appends a merged copy (`gaussian_scene_registry.gd:93`); per-scene repack (S) does not shrink the resource copies, a global/resource-level change would (PLAUSIBLE, not measured).

**Frame time: HYPOTHESIS, not a measured gain.** Sort, boundaries and raster never bind the splats buffer (section 2); only the projection pass reads it. Upper bound: projection loads the whole struct before culling (`gsplat_projection.glsl:173`), so hero 2.41 M x 180 B = 433 MB/frame; at the 3090's ~936 GB/s that is at most ~0.46 ms of the measured 5.538 ms hero frame (`docs/2026-07-18-perf-3b-findings.md:19`, 180.6 fps; ~8 %), and less if the driver sinks loads past the frustum cull. How much of the frame is projection (vs sort/raster) is NOT measured on main, so any split is unknown; the 8 % is a bandwidth ceiling, not a prediction. A shader-only skip of `get_color` (option d: branch on a uniform) saves ALU, and bandwidth only if the compiler elides the load. **The single measurement that settles it:** GPU timestamp (or fixed-camera frame time) of the projection pass on the hero at 1080p on the 3090, current 60-float buffer vs a throwaway 15-float prototype (builder + `struct Splat` + `get_color` -> `max(vec3(0), 0.5 + dc*SH_C0)`), run under `orch-res run gpu`. If the delta is < ~0.1 ms, the only reason to do T71b is VRAM headroom.

Replacement text for `get_color` must keep the clamp: `max(vec3(0), vec3(0.5) + dc * SH_C0)`; a bare `0.5 + dc*SH_C0` changes the no-material GDGS path for any albedo < 0 (R79 MIN-6).

## 7. Options (per unique splat)
| option | change | saves VRAM | saves bandwidth/ALU | cost / risk |
|---|---|---|---|---|
| (a) compact 15-float buffer: (G), (R) or (S) from section 5 | file list in section 5 | 180 B/unique splat (CONFIRMED arithmetic) | projection reads 60 B not 240 B per candidate, skips 45 MACs + the deg-3 polynomial per survivor (HYPOTHESIS until section 6 measurement) | ~5 GDGS files + ours + 2 gates; format_version bump for (G) only; log in `docs/decisions.md` |
| (b) zero-fill, keep 60 floats | none | 0 | 0 | the current state |
| (c) PLY schema change | add/remove on-disk fields | 0 (disk already has no bands 1-3) | n/a | owner-gated (CLAUDE.md); not needed |
| (d) shader-only: skip `get_color` when relit | projection.glsl branch on a uniform | 0 | ALU only | still a GDGS diff; weaker than (a) |

## 8. Corrected follow-up plan
Owner decisions already taken: **plugin diffs are allowed when measured**; **SH trim only if visually free** (it is, for relight assets: sections 2 and 4). Still OPEN (owner): **must vanilla-PLY viewing (M0 cactus, scenes with no relight material) keep view-dependent colour?** If no -> (G) is the simple route. If yes -> (S) per-scene repack, not (R).

Ordered plan:
1. **T71a (GPU measurement, no committed GDGS change)**: the one measurement in section 6 (projection-pass GPU time, hero, 3090, 60 vs 15 float) plus the real VRAM numbers (unique splats, per render state). Decides whether frame time or only VRAM motivates T71b.
2. **T71b (implementation, only if T71a or VRAM headroom justifies it)**: layout change per the owner's answer (G or S), using the complete file list in section 5, the `get_color` replacement with its clamp, the `_get_format_version` bump + re-import (G only), the canonical-48 vs GPU-60 constant split (section 5), updated smokes (`relight_smoke.gd`, `carpet_smoke.gd`) that assert the new size, the `docs/decisions.md` plugin-diff entry, and a RELIT/RAW golden (pixel hash or `culled_buffer.color` readback identical before/after for relight assets).
3. **T71c (optional)**: a gate asserting `.vply`/`.relightply` headers carry no `f_rest_*` so the "bands are absent" premise cannot silently change.
4. **T71d (optional)**: `docs/decisions.md` note of the owner answer and the doc/CLAUDE.md figure updates (`godot/CLAUDE.md:40` etc.) once T71b lands.

## Reproduce
`PATH=$HOME/miniconda3/bin:$PATH conda run -n splat-relight python -I godot/relight/tools/sh_trim_probe.py <ply>... [--splats 200000 --views 64]`
