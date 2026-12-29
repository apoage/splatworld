# Decisions log (append-only)

Every architecture change and every diff to the vendored GDGS plugin gets an
entry here. Newest at the bottom.

---

## 2026-07-11 — Day one: environment reality & baseline decisions

**Hardware, as actually found (CLAUDE.md wrongly assumed a single 4× RTX 5090 box):**
- Local workstation `/home/lukas`: 1× RTX **3090** (24 GB, Ampere **sm_86**), idle.
- Remote **trader** box (private SSH endpoint — see the `reference-gpu-servers`
  memory entry, not committed): **4× RTX 3090**
  (Ampere sm_86). Shared/production. **Lower priority; verify the target GPU is
  idle before starting; do not OOM or kill others' processes.**
- A *separate* **Blackwell (RTX 5090, sm_120)** server exists for burn-in testing;
  owner may "link" it ~2026-07-12. Not a primary target — leave it alone for now.

**Upshot: every machine we actually use is Ampere sm_86** → standard **cu124**
wheels throughout. CLAUDE.md's sm_120 / cu128 / `TORCH_CUDA_ARCH_LIST=12.0`
workarounds do NOT apply to the 3090s; they're kept in `env.yml` only in case the
5090 box is ever used.

**Decisions:**
1. **Dev on the local 3090** for M0–M2 (fast iteration, no shared-box contention).
2. **Batch on the trader 4× 3090** — CLAUDE.md's "one asset per GPU, round-robin
   via `CUDA_VISIBLE_DEVICES`" applies as-is (3090s instead of 5090s). Verify idle first.
3. **`ingest` = fresh COLMAP/GLOMAP SfM.** No dataset ships 3DGS-ready poses.
   The photogrammetry projects on disk are Agisoft Metashape (`.psx` +
   `.files/project.zip`,`chunk.zip`) and RealityCapture (`.rcproj` + `.dat`),
   which store poses in proprietary formats not readable without those apps.
   Metashape/RC camera export is a *fallback only* if the app is available.

**Datasets on disk:** `/media/lukas/gg/photoscan` (244 GB). ~50 MP4s
(4K/3840×2160 HEVC, ~30 fps) + ~5,742 JPGs, plus many nature/ground/foliage
scans (forest stumps, banks, mud, stone, ground). User will also upload 4K MP4
foliage clips and download sample `.ply` splats for M0 testing.

**Schema:** `splat_relight_schema 1` established in `precompute/core/schema.py`.

---

## 2026-07-11 — M0 reached + GDGS Godot-4.7 push-constant fix

**Toolchain:** Godot **4.7-stable** (`~/godot`), GDGS vendored @ `be61f8f` (v2.2.0)
in `godot/addons/gdgs`. Sample data: Steam-Studio "cactus" (CC0) at
`datasets/3DGS_PLY_sample_data`; M0 uses the 142k-splat Postshot `.ply`.

**M0 PASS.** `cactus_142k` renders in Godot beside an intersecting mesh cube with
depth compositing correct BOTH ways (pot rim occludes cube; cube occludes pot).
- Data gate: `godot --headless --script relight/tools/smoke_test.gd` → PASS
  (GaussianResource, 139410 splats, finite AABB). This is the CI-able gate.
- Visual (eyeball only): `relight/tools/render_probe.gd` on `DISPLAY=:0` →
  `scratchpad/m0_shot.png`.

**GDGS plugin diff (Godot 4.7 compatibility) — 2 files:**
Symptom: compute pipelines threw `push constant requires (8|4|12) bytes,
supplied (16)` and nothing rasterized. Cause: `create_push_constant()` padded
every push constant up to a multiple of 16; the three radix-sort shaders declare
8/4/12-byte blocks and Godot 4.7 enforces the *exact* reflected size (older Godot
rounded to 16). Fix:
- `runtime/render/gaussian_rendering_device_context.gd` — `create_push_constant()`:
  removed 16-byte padding; supply exactly `packed_size` bytes.
- `runtime/render/gaussian_renderer.gd` — `_rasterize_state()`: build exact-size
  push constants per sort pass (upsweep 8B, spine 4B, downsweep 12B) instead of
  sharing one 12B(→16) constant across all three.
Other push constants were already 16-aligned (projection 128B, render 16B).

**Env:** conda channels set to conda-forge only (avoids Anaconda `defaults` ToS
gate). Envs: `splat-relight` (py3.11, torch cu124, gsplat) + `colmap` (isolated).

**M1 asset selection** (pixel4, all 1440×1080 HEVC ~30 fps, recorded 2026-07-11):
- `PXL_20260711_144634633.LS.mp4` (20.4 s) — PRIMARY shakedown; user: "right content", steady.
- `PXL_20260711_132311786.LS.mp4` (13.9 s) — thin-branch object; keep as a HARD-CASE
  stress asset for the `trans` channel, not the first run.
- `PXL_20260711_152641214.LS.mp4` — SKIP: movement too fast (motion blur breaks SfM/training).
- Dedicated grass footage coming from the user ~2026-07-12.

**Toolchain verified (2026-07-11):** torch 2.6.0+cu124 (RTX 3090, cap 8.6, matmul OK),
gsplat 1.5.3, numpy 2.4.4 / plyfile / opencv 5.0.0, pytest golden suite 5/5 PASS,
COLMAP 4.1.0 (CUDA) after adding `openimageio`+`libfaiss` to the colmap env. Godot 4.7 OK.

**M1 ingest — COLMAP on pxl_144634** (204 frames @ 1440×1080, extracted 10 fps):
**204/204 frames registered**, 48,023 points, mean track 5.25, mean reproj error
**0.90 px** — clean despite repetitive foliage (gravel-path features anchored it).
Model: `assets/raw/pxl_144634/colmap/sparse/0` (OPENCV cam, focal ~1728 px).
CLI note: this COLMAP (4.1.0) uses `FeatureExtraction.use_gpu` /
`FeatureMatching.use_gpu`, NOT `SiftExtraction`/`SiftMatching`.

**gsplat 1.5.3 JIT-build recipe (local 3090) — hard-won:** gsplat JIT-compiles its
CUDA `_C` on first `rasterization()` call (NOT at pip install), which exposed a chain
of conda-toolkit issues. Working setup in the `splat-relight` env:
- `TORCH_CUDA_ARCH_LIST=8.6` — the conda cuda-toolkit activation script sets a list
  incl. `10.3`/`11.0`/`12.1` that torch 2.6/cu124 rejects ("Unknown CUDA arch 10.3").
- `CUDA_HOME=$CONDA_PREFIX` — an activation script pointed it at the SYSTEM toolkit
  (`/usr/lib/nvidia-cuda-toolkit`, whose `include/` lacks `cuda_runtime.h`).
  Both pinned durably: `conda env config vars set -n splat-relight VAR=...`.
- CUDA toolkit MUST be **12.4** (match torch cu124): `cuda-toolkit=12.4.*` resolved to
  13.1; forced with `cuda-version=12.4` — requires `channel_priority flexible` (strict
  excludes the conda-forge `cuda-version` build).
- Host compiler must be **gcc ≤ 13** (CUDA 12.4 rejects >13); env had gcc 15.2 →
  installed `gcc_linux-64=13 gxx_linux-64=13`.
- After any fix: `rm -rf ~/.cache/torch_extensions` to force a clean JIT rebuild
  (first build ~3-5 min, then cached).

## 2026-07-11 — M1 COMPLETE (pipeline proven end to end on pxl_144634)

frames(204) -> COLMAP SfM (204/204 reg, 0.90px) -> undistort (PINHOLE) ->
`train_base` (gsplat, 7000 steps, **2.39M gaussians**, **held-out PSNR 21.71 dB**,
233 s on the 3090) -> `export` (extended-schema `asset.ply`, coord-converted,
albedo=SH0 / shortest-axis normal / rough 0.6 / trans 0 / label leaf). Driven by
`precompute/run.py --asset pxl_144634 --stages train_base,export`. The trained
foliage renders in Godot via GDGS from multiple angles — coherent 3D
(scratchpad/m1_foliage_*.png). Validates env + gsplat + full CLI path.

Follow-ups (not blockers): (a) 2.39M >> runtime budget (<=1.5M for the WHOLE carpet)
-> tune densification (raise `grow_grad2d`, add a hard cap) for real assets;
(b) peripheral floaters -> add an opacity/scale prune pass in export;
(c) formalize `stages/ingest.py` (frames+SfM+undistort) so `run.py` covers ingest;
(d) extended `asset.ply` is not GDGS-readable — the relight runtime importer/compute
pass is **M2**.

## 2026-07-12 — Pre-arming review: workflow fixes + code findings seeded (planner)

Multi-agent review (4 dimensions; findings hand-verified against source after the
verifier fleet hit a usage limit) before arming the dark factory. All planner-lane
fixes applied same day; code-lane findings were NOT fixed by the planner — they are
seeded as `tasks/2026-07-12-code-hardening.md` for the factory (two-thread contract).

**Contradiction fixed — assets/raw semantics.** Config + precompute/CLAUDE.md declared
`assets/raw/` read-only, yet the ingest convention (run.py docstring, M1 practice, the
queued ingest task) writes frames + COLMAP output to `assets/raw/<name>/`. Resolved:
**source data = `datasets/` + `/media/lukas/gg/photoscan` (read-only, protected);
`assets/raw/<name>/` = ingest workspace** (writable for derived outputs, still
gitignored). Config `protected` list narrowed accordingly.

**Config bug fixed.** `implementer_doc_exceptions` had `"STATUS"` uppercase; the
plugin's `lane_guard.py` lowercases filenames before matching, so factory STATUS
banners on task files would have been denied. Now `"status"`.

**Ephemeral-pointer recovery.** The validated COLMAP/undistort/toolchain scripts and
the M0/M1 screenshots lived only in the session scratchpad (dead for any other
session). Recovered into the repo: `prototype/{run_colmap,undistort}_pxl144634.sh`,
`prototype/setup_toolchain_v2.sh`, `docs/img/{m0_shot,m1_foliage_0..2}.png`. Task
specs + lore now point at the repo copies. The `prototype/` scripts are the ingest
recipe of record.

**Docs corrected.** Root CLAUDE.md hardware section rewritten to actual env (sm_86 /
cu124 per D0; Blackwell notes demoted to conditional), Commands block fixed
(`--asset <name>` bare — run.py joins under assets/raw/ itself; conda-run pytest;
`~/godot/godot`), stale day-one Open-items checked off. `.claude/` gitignored.

**Task specs hardened** (an implementer with no session memory can now execute them):
ingest got an input interface (`--video`, `pxl_<HHMMSS>` naming, named acceptance
clip `PXL_20260711_131945488`), perf-budget got numeric gates (≤ 500k @ ≥ 20.7 dB;
final budget = new DECISIONS **D2**), m2-decompose's golden test is correctly stated
as TO ADD (mean abs albedo error < 0.05), data-release moved to "Parked — owner-gated"
(needs `gh release`, forbidden by `allow_push: false`). New: `2026-07-12-code-hardening`
(READY #2) and `recurring-quality-pass` (FILLER; owner mandate: keep space for code
quality + structure).

**Known open code issues** (in the hardening task, listed here for the record):
train_base asserts nothing (exits 0 on NaN PSNR); `read_asset_ply` never checks the
schema-version header it writes; OPENCV models accepted silently (distortion dropped);
run.py drops unknown CLI args; render tools print SHOT_SAVED unconditionally into a
dead scratchpad path; GDGS centering/−180° Z note in ply_io.py:57 points at a
decisions entry that never existed (must be resolved before M4 world-space placement);
quat→R triplicated; `--all-assets` is sequential, not parallel.

**ARMING CHECKLIST (next session, owner present):**
1. ~~Install the plugin for splatworld~~ **DONE 2026-07-12**: `dark-factory@apothecary`
   v0.2.0 installed local-scope for this project (`claude plugin install --scope local`).
   Hooks + `/dark-factory` activate in sessions started AFTER the install — verify the
   skill resolves at the start of the arming session.
2. Tree must be committed (factory reads HEAD-adjacent state; verdict/commit gates
   assume a clean start).
3. Config is ready: hooks read `lanes`/`guards`/`paths.queue` (verified against
   `hooks/*.py`); `commands.test` verified green (5/5). `paths.fixture` is null —
   acceptable; flow-verifier falls back to task-file acceptance commands.
4. Arm from the IMPLEMENTER session (`true # dark-factory-arm` per SKILL.md) — arming
   binds the session id; the planner session stays disarmed.
5. Smoke the guard: while armed, a planner-session code write should be denied, a
   `git push` should be denied, a commit without a green fresh verdict should be denied.

## 2026-07-12 — D1 DECIDED: GI-GS · M2 unblocked · smoke-loop mandate

Owner approved the survey recommendation ("ok, that seems alright"): **D1 = GI-GS**
(github.com/stopaimme/GI-GS, MIT, ICLR 2025), hybrid vendor+port — vendor its MIT Python
layer (losses/training/materials), re-host G-buffers on gsplat 1.5.3, pure-PyTorch env
light, drop the indirect pass for v1. HARD RULES: never vendor its Inria-licensed
rasterizer fork or nvdiffrast; everything we author stays Python/PyTorch (no new
languages — owner asked, answered, accepted). Evidence: `docs/d1-survey-2026-07-12.md`.
M2 moved GATED → READY (#5).

Owner mandate: **"we should have a working automatic debugging loop"** →
`tasks/2026-07-12-smoke-loop.md` (READY #3): `precompute/smoke.sh`, one-command
end-to-end pipeline check (< 3 min, loud failures, negative-checked); once shipped the
planner points `commands.build` at it so the factory's release ritual runs it before
every commit. Depends on code-hardening items 1 + 10 (stages must be able to FAIL first).

## 2026-07-12 — first armed factory run (v0.2.0–v0.5.0) + item-14 GDGS orientation reconciled

First armed dark-factory run shipped 4 tasks: **v0.2.0** ingest stage, **v0.3.0**
code-hardening (fail-closed `-O`-safe stage gates, tests 5→25), **v0.4.0** `smoke.sh`
(commit-gate health check), **v0.5.0** perf-budget tooling + D2 sweep. Each verified by an
adversarial subagent panel (never self-review). Run handoff: `docs/2026-07-12-handoff.md`.
D2 is now data-backed (foliage ≤500k @ ≥20.7 dB is unachievable — owner sets the budget);
D3 seeded (M4 orientation). Stopped before M2 (L/high, own session).

**Item 14 — the `ply_io.py:57` NOTE was FALSE and is now reconciled.** It claimed GDGS
centering + the default −180° Z correction were "reconciled at export time (M1) — see
docs/decisions.md"; no such reconciliation or entry existed. Investigation of the live
`pxl_144634` asset + vendored GDGS source (read-only):
- **Centering** (`addons/gdgs/importers/builders/gaussian_resource_builder.gd`): the importer
  subtracts the point-cloud centroid and *discards* it — a rigid translation. Absolute world
  position is lost; the `GaussianSplatNode` transform is authoritative for placement. Benign
  for M4 (carpet scatter sets node transforms anyway). Export cannot prevent it — no
  compensation possible or needed.
- **−180° Z correction** (`addons/gdgs/runtime/nodes/gaussian_splat_node.gd`): applied to a
  node **only while its basis is identity**, and **skipped once a scatter/rotation basis is
  set**. With our export matrix `diag(1,−1,−1)` (=180° about X) plus GDGS's default correction
  on an identity node, the net COLMAP→render map is `diag(−1,1,−1)` (=**180° about Y**): **UP
  preserved** (foliage upright — consistent with M0 occlusion + M1 coherent-3D renders) but
  **azimuth yaw-flipped 180°**. Invisible under an orbit camera → never surfaced in M0/M1.

**Decision:** the export conversion matrix is UNCHANGED — it is the correct pure change of
basis ("decided — do not re-litigate"), load-bearing across schema/CLAUDE/ply_io, and per the
invariant "if an asset renders flipped/rotated the bug is in export, never patched Godot-side"
this is NOT a data bug. The real hazard is the **inconsistency**: in M4, identity-basis
instances get the −180° Z correction while scatter-basis instances don't → 180°-about-Z
disagreement. Resolution is a Godot-side node-setup rule (M4 always sets an explicit node
basis so the conditional correction never fires), seeded as **DECISIONS D3** (gated to M4;
needs one A/B render). The `ply_io.py` NOTE now states this measured reality.

## 2026-07-12 — M2 built (v0.6.0 M2a runtime + v0.7.0 M2b decompose A–C)

Second armed run (after owner "green go"). Shipped the M2 milestone's buildable half.

**M2a — relight runtime (v0.6.0).** GDGS render path + our relight compute pass; verified on
the M1 placeholder asset. **VENDORED-PLUGIN DIFF (invariant #6 — recorded here):** the ONLY edit
to `godot/addons/gdgs/` is in `runtime/render/gaussian_renderer.gd`, `_rasterize_state`, at the
projection→sort seam: a `const RelightPass := preload("res://relight/relight_pass.gd")` + a
`RelightPass.run(state, point_count)` call inserted after the projection pass's
`compute_list_end()` and before the sort `compute_list_begin()`. It overwrites the per-splat
`culled_splats.color.rgb` (preserving `.a`) — the sole color the rasterizer consumes — and
`RelightPass.run` early-returns when no materials are registered, so standard/cactus splats are
byte-identical (GPU byte-compare confirmed). Everything else lives in `godot/relight/`. Revertible
by deleting that one call. Full diff + design: `docs/validation-m2a-relight-runtime-2026-07-12.md`.

**M2b decompose — phases A–C.** A: GI-GS builds+trains on sm_86/cu124 (recipe + architecture in
the phase-A validation doc). B: `test_gbuffer_smoke.py` proved gsplat renders an 8-ch feature
G-buffer + depth with gradient flow (cleared D1 risk #3). C (v0.7.0): the port — `precompute/
stages/decompose.py` (two-stage inverse solve on the gsplat G-buffer) + `core/sh_env.py` (pure-torch
deg-2 SH env, the COLMAP→Godot SH flip) + `vendor/gigs/` (MIT-clean: LICENSE + NOTICE + 8 extracted
import-free functions; NO Inria fork / nvdiffrast / nvdiffrec — verified across full history). Golden
test converges (albedo MAE 0.001). Gates `-O`-safe; held-out re-render PSNR budget DEFAULT-ON
(invariant #8); export FIELD_RANGES albedo [0,1] on the decompose path, [0,4] neutral. Schema
UNCHANGED (SCHEMA_VERSION 1). Port plan + license triage: `docs/validation-m2b-phaseC-portplan-*.md`.

**OPEN owner call (env-SH sidecar → runtime).** decompose emits `env_sh.json`; `export
--from-decompose` writes a flipped env-SH sidecar. The M2a runtime still uses a flat ambient
constant. Wiring the Godot `ambient_sh(N)` reader (sharing the `core/sh_env.py` basis/A_l/flip
constants so it matches exactly) is a coordinated exporter+importer follow-up — treated like a
schema change (both sides together, logged here) though it touches NO per-Gaussian PLY bytes.

**Phase D (remaining):** real-asset (`pxl_144634`/`pxl_131945`) dB-budget validation +
`export --from-decompose` on real data. Scheduled real-data work; convergence-uncertain on
thin-leaf foliage (the `trans` channel / M3 is the mitigation). Handoff: `docs/2026-07-12-handoff-2-M2.md`.

---

## 2026-07-14 — planner: viewer orientation fix (D3 rule applied early), saturation refuted, D2 decided

**Grounded asset rendered "180° upside down" (owner eyeball) — cause was NOT export.**
v0.11.0's alignment math verified clean; the flip was GDGS's *conditional* −180° Z
model-orientation correction (`gaussian_splat_node.gd::_apply_default_orientation_if_needed`,
fires in `_enter_tree` when the node transform ≈ identity — a convenience for raw y-down 3DGS
plys). Pre-alignment the gauge-random orientation masked it; grounding exposed it. Fix per the
D3 row's own rule: `relight_controller.gd` sets `transform = Transform3D.IDENTITY` AFTER
`add_child` (node-side scene setup, not a plugin patch; the export matrix remains the ONE data
conversion). Remaining `.relightply` tools (render_orbit/render_sparkle/relight_render_gate/
render_probe) = quality-pass slice #4; MUST land before demo/gif regen. `godot/CLAUDE.md`
gotcha rewritten to capture the conditionality.

**"Deshaded looks very saturated" (owner) — REFUTED by data.** Albedo vs baked SH0 on
pxl_144634 (N=2,405,519 both): mean saturation 0.275 vs 0.396 (p95 0.618 vs 1.000; S>0.5
population 13.1% vs 21.1%, wider on visible splats); clipping 0.00% vs 10.96%; luma ratio
0.945 (albedo slightly dimmer). Env-SH DC is bright + green-tinted (shading multiplier
0.718/0.844/0.637) — the green cast moved out of albedo into the light estimate, as it should.
Albedo is *less* saturated than baked; the impression likely came from the upside-down render
(env pairing visually wrong) or the raw/relit toggle state. Viewer HUD now shows the active
mode. Analysis script: scratchpad (ephemeral); numbers preserved here.

**D2 DECIDED (owner):** option (a) — 500k cap + opacity-0.02 prune. **normal-quality step 2:
owner GO** as scoped (corrected triple gate). **Lighting-lab viewer** shipped planner-side in
`orbit_viewer.gd` (presets/day-cycle/manual sun/live energy-ambient-wrap); systematic harness
seeded as `tasks/2026-07-14-lighting-stability.md` (Ready #2). **unreal-port** parked ON HOLD
(Epic MegaGrants candidate). Run #4 reconciled + pushed (tags v0.11.0/v0.12.0).

---

**2026-07-16 — relit-energy: runtime DC-normalization of the env-SH ambient (recalibrates D4's wiring).**
`relight.glsl` applied the env-SH ambient at weight 1.0 (ignoring the ambient slider) while the sidecar
is the full recovered capture illumination → ~4× energy / clipping / "bloom" (audit 4.2–4.4× design;
flow-verifier 4.01×). Fix (runtime only): `set_env_sh` scales c_lm by `1/(SH_C0·luma(c00))` (unit
sphere-mean; every l≥1 SH band integrates to zero over the sphere ⇒ mean = SH_C0·c00); `relight.glsl`
multiplies the env branch by the ambient slider. NOT touched: `sh_env.py`, sidecar bytes, export folding
— exports stay engine-agnostic ground truth. D4's data contract unchanged; only its runtime wiring
recalibrated. Verified: `relight_smoke.gd` unit sphere-mean gate + `relight_render_gate.gd`
(|env−flat|=0.0001, slider Δ=0.13) + `render_matrix.gd` 10/10. (Entry authored by run #7, placed by the
planner per the two-thread contract; CLAUDE.md runtime-shading section updated in the same run.)

**2026-07-18 — GDGS vendored diff: resolution-aware sort-pair buffers (fixes fullscreen/zoom tile-dropout).**
Symptom: at fullscreen/zoom, rectangular 16px-tile-aligned holes drop to background (worse on overlap/zoom).
Cause: GDGS sizes the radix-sort tile-gaussian **pair** buffers by splat count only
(`point_count*MAX_SORT_ELEMENTS_PER_SPLAT`, =10), but the pair count is resolution/zoom-dependent
(`gsplat_projection.glsl` focal scales with render dims → `num_tiles_touched` grows ~quadratically). Once
the frame-total pair count exceeds the fixed budget, the unchecked `atomicAdd(sort_buffer_size,…)` hands out
offsets past the buffer end; the writes are dropped OOB (robustBufferAccess), those tiles read `num_splats=0`
and render `final_alpha=0` = background. Full root-cause: `docs/2026-07-18-gdgs-tile-dropout-report.md`.
**GDGS plugin diff — 3 files (re-apply on any re-vendor):**
- `runtime/render/gaussian_gpu_state_cache.gd` — added `const REFERENCE_TILE_COUNT := 3600` (the 1280×720
  tile grid = 80×45; at/below it the original budget is kept) + `var sort_capacity_per_half` on `RenderState`;
  in `rebuild_gpu_state` the pair budget `num_sort_elements_max` is now scaled by
  `maxf(1.0, tile_dims.x*tile_dims.y / REFERENCE_TILE_COUNT)` and stored in `state.sort_capacity_per_half`
  (histogram/`num_partitions`/indirect-dispatch already derive from it).
- `runtime/render/gaussian_renderer.gd` — `_rasterize_state`: the radix ping-pong half-stride
  (`in_offset`/`out_offset`) now uses `state.sort_capacity_per_half` (buffers are 2×capacity) instead of
  `point_count*MAX_SORT_ELEMENTS_PER_SPLAT` — MUST match the sizing change or the sort reads the wrong half
  (scrambled depth); and the uniforms buffer's trailing pad slot now carries `sort_capacity_per_half` (was 0).
- `shaders/compute/gsplat_projection.glsl` — renamed uniform pad `_uniform_pad0` → `int sort_capacity`
  (threaded via the existing Uniforms buffer, NOT the push constant which is already 128B-max) and added a
  safety-net clamp after the atomicAdd: `if (buffer_size + num_tiles_touched > uint(sort_capacity)) return;`
  (converts any residual overflow from an OOB write into a clean drop). Left the commented-out `:218`
  per-splat guard OFF (upstream disabled it; reinstating risks dropping legitimate large splats at zoom).
**Empirical proof** (`relight/tools/render_probe.gd`, extended to sweep resolutions + read back
`sort_buffer_size` and count enclosed ~0-alpha 16px tiles; `DISPLAY=:0`, cactus_142k, display-clamped to
2494×1371): repro at zoom = BEFORE `sort_buffer_size=1,572,948 > capacity 1,394,100` → **794 interior hole
tiles**; AFTER same demand `1,572,948 <= capacity 5,195,346` (**3.30× headroom**) → **0 holes**. Non-zoom
phases unchanged (before/after pixel-identical to ~0.002 mean-abs-diff, so the ping-pong change did not
scramble depth). Worst-case VRAM: `sort_keys+sort_values = 2·capacity·8 B`; at 1.5M splats × 4K (area_scale
9) ≈ 2.2 GB/state × `MAX_RENDER_STATES=4` ≈ 8.6 GB (fine on the 24 GB 3090). `REFERENCE_TILE_COUNT=3600`
gives 3.3× headroom at the worst zoom case while preserving exact low-res behavior below the reference grid.
Validation + empirical detail: `docs/2026-07-18-gdgs-tile-dropout-validation.md`. Shipped **v0.21.0** (run
#12, implementer `8030116`). Upstream report/PR to `ReconWorldLab/godot-gaussian-splatting` remains gated on
owner approval (external action). (Entry authored by the implementer in the validation doc; placed here by
the planner per the two-thread contract — the implementer's lane guard blocks `docs/decisions.md`.)

---

## 2026-07-23 — extended-schema file extension `.ply`/`.relightply` → `.vply` (owner-decided)

**Decision:** unify EVERY non-vanilla splat file on a single extension **`.vply`** — built
`asset.ply` → `asset.vply`, the `decompose.ply` intermediate → `decompose.vply`, and the Godot
mirror `.relightply` → `.vply`. **`train_base.ply` stays `.ply`** (genuine standard 3DGS, full SH,
vanilla-loadable — correctly labelled). Bytes and the `splat_relight_schema 1` header comment are
**byte-identical**; this is a filename/routing change, **not** a schema change (SCHEMA_VERSION
stays 1). The `.vply` marker means "our non-vanilla extended splat, use our reader"; the header
comment still distinguishes the actual schema (full-extended asset vs decompose's
standard+albedo/normal/rough). Uniformity is deliberate — a non-vanilla file must never wear `.ply`.

**Why:** introducing SuperSplat into the workflow (manual floater/edge cleanup on the vanilla
`train_base.ply` before decompose) makes a distinct extension earn its keep — it stops our
*extended* file being loaded into a vanilla splat tool (and vice-versa), and it collapses the
current dual-name confusion (built `.ply` vs Godot `.relightply`) so the mirror is a straight copy.

**Scope / safety:** `.relightply`/`.vply` is runtime-loaded raw by `relight_ply_loader.gd`
(no `.import`, not a Godot EditorImportPlugin; vendored GDGS registers only `.ply`), so the rename
is confined to OUR code — **no `godot/addons/gdgs/` edit**. Single source of truth =
`schema.ASSET_EXT`. Tracked as `tasks/2026-07-23-vply-cleanup-roundtrip.md` deliverable A
(batched with the baseline-refresh helper that unblocks re-decomposing SuperSplat-cleaned clouds,
and a `.vply`→standard-3DGS downgrade tool, the inverse of `vanilla_to_relight.py`).

**SHIPPED v0.27.0** (`7b94a5d`, 2026-07-23) — all three deliverables landed exactly as decided;
`schema.ASSET_EXT="vply"`, bytes byte-identical, `SCHEMA_VERSION` still 1, no GDGS edit. Planner
verified GREEN (pytest 149; zero actual `.relightply` extension strings; run.py wiring →
`asset.vply`/`decompose.vply`). Handoff `docs/2026-07-23-handoff-vply-cleanup-roundtrip-v0.27.0.md`.

## 2026-07-24 — M3 transmission owner eyeball: value-gated on a material classifier (the `label` stage)

**Finding (owner eyeball, cleaned foliage heroes + relightable cactus).** Transmission runs and
the backlit A/B works (owner picks **(b) Frostbite view–light phase** over (a) `dot(−N,L)` wrap —
b reads sign-robust and cleaner on the D7 ~30%-wrong-sign clouds). BUT M3 is not demoable yet, and
the reason is structural, not a bug:

- `stages/label.py` **does not exist** (CLAUDE.md pipeline stage 4 = TODO). `export` assigns ONE
  constant label to every Gaussian (`--label`, default `2`=leaf), so `transmission` has nothing to
  discriminate on — it blankets the whole asset at `trans=0.5`, pot/bark/ground included.
- Consequence on the assets: the **cactus looks unchanged** (its `trans=0`, never assigned); the
  **foliage/pot "kind of works, a little more translucent"** but blunt and uniform. Neither shows the
  per-material translucency that would make M3 read as real.

**Physical priors (owner) — these are the classifier's spec, not decoration:**
- **Clay pot ≈ opaque** — "a little translucent but really little, effectively none for all practical
  purposes." A leaf-blanket classifier that makes the pot glow is WRONG. Pot/ground/bark → `trans≈0`.
- **Cactus flesh ≈ tiny** translucency; **leaf/grass ≈ real** translucency. Transmission is only
  meaningful once labels separate these.

**Decision.** M3 is **code-complete but value-gated on the `label` stage.** No demo-gif polish
substitutes for it. Next pipeline work = the material classifier, **v1 = height + color heuristics**
(cheap, in-repo, no new deps; gets pot/ground/leaf roughly right) with SAM-mask projection as the
accurate-but-heavier v2 (needs source images + a SAM dep → ask-before-adding). Task seeded:
`tasks/2026-07-24-label-material-classifier.md`. This slots into the EXISTING milestone plan (it is
stage 4, the thing M3/M4 quality was always going to need) — it does not reorder M4/M5.

**Shipped increment (honest, not a demo):** `transmission` ran on both cleaned heroes → `trans=0.5`
(uniform, classifier-blind), `metrics_transmission.json` recorded; `relight_smoke.gd` PASS with
`trans=[0.5,0.5]`. The demoable version waits on the classifier.

## 2026-07-24 — label stage v2: open-vocab segmentation backend (owner-decided "go straight to build")

**Context.** Heuristic v1 (v0.28.0) shipped and ran on both heroes, but the label distribution is
suspicious (bark dominant at 28%/35%, opaque/pot swings 8%↔25%) and the distribution gate can't
catch a physically-wrong-but-non-degenerate split (its own MINOR). Owner wants to **benchmark the
heuristic against — and likely replace it with — a real AI image classifier/segmenter**, decided to
**go straight to a v2 build** (not a throwaway spike) with the model dep **in an isolated,
gitignored scaffold** (same containment pattern as GI-GS `scaffold/`), vendored properly only if it
proves out AND its license checks clean.

**Decision.** Add an **open-vocabulary segmentation** backend to the `label` stage — text-promptable
to OUR taxonomy (this is the right tool; plain SAM gives label-less masks, generic semseg has the
wrong classes). Author-time only, so the no-runtime-NN invariant does NOT apply.
- **Backend-selectable:** `label --method {heuristic,segmodel}`. Heuristic v1 STAYS the default and
  the no-dep fallback; `segmodel` is opt-in and degrades with a clear error if the scaffold is absent.
  This keeps the benchmark honest (run both, diff) and never regresses the dep-free path.
- **Default model:** LangSAM / Grounded-SAM (GroundingDINO + SAM), Apache/MIT-family — **confirm
  exact weight license before any vendor step.** Runs on the 3090 (24 GB), offline.
- **2D→3D fusion:** per source view, open-vocab seg with taxonomy prompts (pot/pottery/rock→`opaque`,
  leaf/foliage→`leaf`, grass→`grass`, soil/dirt→`ground`, stem/branch/trunk/wood→`bark`); project
  each Gaussian to the views it is visible in (reuse gsplat depth/visibility — machinery already in
  `decompose`), gather the per-view mask label, **majority-vote**; low-agreement/unseen → fall back
  to the heuristic label (never silently blanket).
- **Benchmark is folded in, not skipped:** emit a confusion matrix + per-class IoU of `segmodel` vs
  `heuristic` into metrics — that data (plus an owner eyeball) decides whether v2 becomes the default.
- **Isolation:** model + weights live under gitignored `scaffold/`; nothing committed until proven +
  license-cleared. Task: `tasks/2026-07-24-label-v2-segmodel.md`.

**Risk flag (honest).** SAM-mask separation quality on THIS foliage data is unproven, so the build
front-loads a fail-fast 2D-seg sanity gate (does it find the pot on a few views?) BEFORE the full
fusion, so we don't build elaborate machinery around a model that can't separate pot from foliage.

## 2026-07-25 — REFRAME: the real gap is transmission, not labeling (label-v2 segmodel PARKED)

**Owner course-correction.** Building a classifier (heuristic OR open-vocab segmodel) to drive
transmission is scaffolding around a v1 shortcut. Two facts reframe it:
- **`decompose` (GI-GS, D1) already IS the learned PBR estimator** — per-Gaussian albedo + normal +
  roughness from inverse rendering. The opaque-material pipeline is done; it is not a heuristic.
- The classifier only ever addressed **transmission/translucency** — the thin-foliage backlit term.
  Standard "whole PBR material" models (MatFusion, ControlMat, Material Palette, SVBRDF nets) output
  opaque SVBRDF (albedo/normal/rough/metallic), which we ALREADY have; they do NOT output
  transmission/subsurface. So swapping one in re-does decompose and leaves the actual gap open.

**Decision.** PARK the label-v2 segmodel build (`tasks/2026-07-24-label-v2-segmodel.md`, not built).
Retarget the effort at **per-Gaussian transmission estimation** directly. Survey two honest paths
before building anything (D1-style rigor):
1. **Extend the inverse rendering** — add a per-Gaussian translucency parameter to decompose/GI-GS,
   fit from backlit views. The principled version of CLAUDE.md's `transmission` stage, no labels.
2. **A relightable-GS / material model that explicitly models translucency/subsurface** (the
   relightable-3DGS line — GaussianShader, Relightable-3DGS, etc.) — possibly a fuller swap.
Survey criteria: outputs (or is adaptable to) a per-Gaussian transmission/subsurface channel;
license; 3090/sm_86/cu124 fit; effort to fold into or replace decompose. Deliverable:
`docs/2026-07-25-transmission-survey.md` → then a build decision. The heuristic `label` stage
(v0.28.0) stays as-is (a working, dep-free coarse labeler); it is simply no longer the transmission
strategy. Heuristic-v1 label run on the heroes left uncommitted (interim, redo after the survey).

## 2026-07-25 — SCHEMA v2: add per-Gaussian `emission` channel (format provisioning)

**Owner decision (explicit schema-change authorization).** Provision the material format for the
two hard channels now, so that when a data-labeling / group-assignment path exists (owner: "manually
label data or filter out and assign value to group"), the values just flow in — no format churn
later. Transmission (`trans`) already exists and is render-supported; **add `emission`** and keep
BOTH render-supported.

- **New fields:** `emission_r/g/b` (f4) — RGB emissive radiance (any glow color), added to
  `MATERIAL_FIELDS` in `core/schema.py`. RGB (not scalar×albedo) for generality — a glowing
  flower/berry/fungus need not match albedo. `FIELD_RANGES["emission_*"]` = [0, ∞) (unbounded, but
  finite/NaN-checked). Default **0** everywhere (no current stage populates it — emission is
  authored later, or, per owner, faked at runtime by placing an actual emissive object; this channel
  is the per-Gaussian option for when labeling exists).
- **SCHEMA_VERSION 1 → 2** (`HEADER_COMMENT` → `splat_relight_schema 2`). This IS a schema change,
  so the invariant applies: **exporter AND Godot importer updated in the SAME commit**; all PLY
  bytes stay in `core/ply_io.py`.
- **Back-compat reader:** `read_asset_ply` accepts BOTH v1 (no emission columns → emission=0) and v2
  (emission present) — mirror the optional-column pattern used for the decompose `label` column, so
  existing v1 assets/tests still load. Writer always emits v2 with emission (0 default).
- **Runtime:** `relight.glsl` gains an **unlit additive emission term** (`color += emission`), after
  the direct+back+ambient sum, NOT scaled by light/normal. Default 0 ⇒ **byte-for-byte-identical
  render** for current all-zero-emission assets. The Godot importer + material buffer carry the new
  channel (buffer grows one vec4 or repacks — implementer's call; document the diff).
- **No new dependency, no runtime NN, author-time-agnostic.** Task:
  `tasks/2026-07-25-schema-v2-emission.md`.

**Why now / why safe:** it is pure forward-provisioning with a zero-default that cannot change any
current render or asset behavior; doing the version bump once (rather than per-future-channel) keeps
the contract clean. The transmission/SSS *estimation* stays DEFERRED (survey addendum) — this only
readies the *format*, not a way to populate it.

**SHIPPED v0.29.0** (`8356650` + tag, 2026-07-26) — all in ONE commit per the invariant: `schema.py`
(SCHEMA_VERSION 2, `SUPPORTED_READ_VERSIONS={1,2}`, emission after trans), `ply_io.py` (back-compat
reader, purely-additive writer), `export.py` (emission metric gate), Godot importer, `relight.glsl`
(`color += emission` after the sum). Suite **163**. Planner INDEPENDENTLY verified GREEN: one-commit
invariant held; pytest 163 in the MAIN tree; additivity gate mutation-proved RED (reorder emission
before trans → schema-plumbing test fails); real-Godot `relight_smoke` on the **v1** mirror
`pxl_144634.vply` PASS with `emission=[0,0]` + pos-slot err 0 (64 B buffer packs correctly). Handoff
`docs/2026-07-26-handoff-schema-v2-emission-v0.29.0.md`.

**Godot material buffer layout (v2, 64 B / 4×vec4)** — the emission vec4 is APPENDED as the 4th
slot so every prior offset is unchanged (`MATERIAL_BYTES 48→64`, `relight_ply_loader.gd` +
`relight.glsl` Material struct kept in lock-step):
- `vec4 albedo_rough` — rgb=albedo, w=rough (bytes 0..15)
- `vec4 normal_trans` — xyz=object normal, w=trans (bytes 16..31)
- `vec4 pos_label` — xyz=centered pos, w=label (bytes 32..47) — offset UNCHANGED from v1
- `vec4 emission` — rgb=emissive radiance, w=pad (bytes 48..63) — NEW

**Tracked MINOR (fail-closed hardening, non-blocking):** a file with a v2 header but the emission
columns entirely absent silently loads emission=zeros rather than rejecting. No producer creates
this today and 0 is safe; a future hardening slice could require emission columns when the header
says version==2. Recorded, not scheduled.

**Planner remainder:** re-export the heroes to v2 (emission=0) so built assets carry the v2 header —
NO RUSH, the v1 mirrors keep loading via the back-compat reader (proven live above).

## 2026-07-26 — landscape notes: compression option + shading-cost tradeoff (named honestly)

Two technical positioning notes from a scan of other Gaussian rendering systems (competitive
specifics kept out of this public log):

- **Compression — watch-item, not adopted.** We have NO compression story today: the built asset is
  a custom uncompressed extended `.vply`. **SOGS** (sorted / self-organizing Gaussian compression)
  is a known option directly relevant to the ≤1.5M-splat carpet perf + VRAM target (see the
  instancing memory model in `godot/CLAUDE.md`). Not adopted; recorded as the obvious compression
  lever if the carpet ever needs it.
- **Shading tradeoff — name it, don't hide it (honest-framing).** splatworld runtime shading is
  **cost-first**: one cheap raster **wrap-term** written into the GDGS rasterizer's per-splat color
  buffer — no NN, 60 fps @ 1080p, ≤1.5M splats (the core thesis). The alternative approach in the
  field is **correctness-first**: ray-dependent, path-traced splat shading that is physically correct
  under moving lights but far more expensive. Our wrap-term (and the deferred SSS-distillation plan,
  see the 2026-07-25 transmission survey) is deliberately the cost-first side of that trade. This is
  a chosen limitation, stated plainly, not a gap to paper over.

## 2026-07-27 — roadmap steer: finish M4, then asset-quality via a controlled Cycles→GS A/B harness

**Owner steer (clarifies the earlier M4 framing — it was NEVER procedural-vs-tools; it was ASSET
QUALITY: the real-capture reconstructions look bad).**

**Sequence:** (1) finish M4 (carpet/meadow authoring) via the factory now; (2) THEN focus on asset
cleanup + making assets look better.

**M4 now — factory-doable slice.** Tasks 4b/5 (Godot Splat Studio scatter/cleanup) are WYSIWYG-visual
= owner-attended, NOT unattended-factory. The one open M4 task that is BOTH factory-gateable AND
matches the owner's authoring preference is **task 6 — Blender carpet-export addon** (armed:
`tasks/2026-07-27-m4-blender-carpet-export.md`). Authoring preference (owner 2026-07-27): a
**desktop and/or Blender** tool that **handles big splats** (browser tools like SuperSplat are "not
bad" but not preferred). The addon honors this by scattering lightweight PROXIES and emitting the
existing `instances.json` contract — Blender never loads the heavy `.vply` splat data.

**Asset-quality track (THE "then", recorded now so it isn't re-derived) — controlled Cycles→GS A/B
harness.** Owner idea: build a COMPLETE pipeline in a CONTROLLED environment to debug GS rendering,
then transfer fixes to real captures:
1. Author complex shapes in Blender; render them in **Cycles** = physically-correct GROUND TRUTH.
2. Reconstruct Gaussian splats from those renders (our `ingest→train_base→decompose→export`).
3. **A/B the GS render against the Cycles GT** — because GT is known/exact, discrepancies isolate
   where OUR pipeline degrades (reconstruction, normals, relight shading, transmission).
4. Patch the pipeline in the controlled env (falsifiable — GT exists), THEN apply the patches to
   real-world captures.
This is the principled generalization of the parked `synthetic-plant-gt` idea (`make_plant.py` was
only a minimalistic validation stub — NOT the asset generator). It is also the right bed for the
DEFERRED transmission/SSS fit (a synthetic two-sided leaf with KNOWN translucency), and for the
reconstruction-quality bets (2DGS / MCMC / antialiasing in `train_base`) that actually make foliage
look better. Not started; it is the post-M4 focus. Blender 5.2 + Cycles are available locally.

## 2026-07-28 — Blender-interop architecture: extended data never round-trips Blender

**The problem.** Our extended `.vply` carries per-splat attrs (albedo/normal/rough/trans/label/
emission) beyond vanilla 3DGS. Blender's splat addons understand vanilla, NOT our schema. So any
Blender workflow that touches splat *content* (not just layout) hits a compatibility wall: strip the
extra attrs for Blender, then reintroduce them.

**Decision (the invariant).** **The heavy extended per-splat data NEVER round-trips through Blender.
Blender only ever produces lightweight INSTRUCTIONS; our single Python writer (`core/ply_io.py`)
applies them to the master `.vply`.** This is the same pattern already shipped in M4 task 6 and
planned for task 5 — make it the standing rule for all Blender interop.

Three options were weighed (owner 2026-07-28); the decision is a synthesis that avoids the fragile
parts of each:
1. **Instance/proxy (layout).** SHIPPED (task 6): Blender scatters lightweight proxies → emits
   `instances.json`; the `.vply` never enters Blender. Solves layout only — cannot edit/render
   splat content.
2. **Strip → reattach.** The strip half already exists (`precompute/tools/relight_to_vanilla.py`:
   extended → vanilla 3DGS, albedo IS the SH-DC color, Blender-loadable). REJECTED as the general
   path because the **reattach** needs stable per-splat identity, and Blender splat addons reorder/
   reprocess points → fragile. Keep `relight_to_vanilla` for *viewing* a vanilla copy in Blender, not
   for a content round-trip.
3. **Teach Blender the format** (extended attrs as named point-cloud attributes + a Cycles shader
   replicating the relight equation — the "one shader, host renderer does the rest" approach some
   other Gaussian rendering systems take). Most powerful; real work. **DEFERRED** — only needed to
   render *relit* splats in Cycles, which nothing on the critical path requires (the Cycles→GS A/B
   harness renders the source MESH as GT, not our splats; our splats render in Godot).

**Concrete patterns under the invariant:**
- **Layout** = `instances.json` (task 6, done).
- **Cleanup = SELECT-not-edit.** Blender loads a light point cloud (positions + a STABLE index),
  owner selects splats to cull, Blender exports a `mask.json` (indices), Python applies the mask to
  the extended `.vply` BY INDEX. Identity is preserved because Blender only read + selected, never
  mutated — no reattach fragility, no need to teach Blender the full schema. Mirrors task 5's
  Godot-side `select → cleanup.json → Python-write`. Anchors task 5 (and a future Blender cleanup
  variant of it).
- **Teach-Blender (Cycles relit render)** = stretch, not on the critical path.

We deliberately keep relit rendering in Godot and use Blender only as an instruction-producer
(layout + selection), not as a splat renderer.

## 2026-12-04 — orchestrated hardening run (v0.33.0): conventions that now hold

Slices T5–T38 (shas in `CHANGELOG.md` [0.33.0]). Decisions and lessons, recorded once:

- **Silent-skip class.** The 0.32.1 gate (277 passed / 21 skipped) hid 21 Blender tests behind a
  silent skip. Convention: any optional-tool test (Blender, CUDA, Godot) must honour a
  `REQUIRE_<TOOL>=1` env flag that turns absence into a FAILURE (T5 `REQUIRE_BLENDER`, T22
  `REQUIRE_CUDA` / `REQUIRE_GODOT` + `GODOT_BIN` resolver). The release gate runs with all three set
  and must show 0 skipped.
- **Publish-after-gate (train_base / refresh_baseline).** Outputs are written to `.tmp`, gated, and
  only then `os.replace`d into the trusted path. A refused run exits 3, writes `*_refused.json`
  (`metrics_train_base_refused.json` for train_base) and leaves the previous artifact byte-identical
  (T17, T16, T26 pins the `main()` order with an AST test).
- **run.py refusal contract.** Stage order is fixed and validated; `--steps/--fps <= 0` rejected. A lone
  `export` is refused over a decompose-built asset, evaluated before any subprocess in both `--asset`
  and `--all-assets`: (a) `asset_env_sh.json` marker present, (b) `metrics_export.json`
  `decompose_mode: true` + `asset.vply`, (c) unreadable metrics + `asset.vply` (fail closed).
  `--neutral` is the only bypass and deletes the marker (T18, T27; CLAUDE.md paragraph in T30).
  A direct `python -m precompute.stages.export` has no such guard (unchanged, documented).
- **GDScript `%` grammar scanner (T24/T25).** Godot 4.7 raises a runtime error on unsupported format
  specifiers (e.g. `%g`, `%e`, `%.3e`); a static scanner over every string literal with the engine's
  real grammar is now part of the gate. Doc-controlled values are type-guarded and fail closed;
  Logger-counted `SCRIPT ERROR` gates (`string_guard_gate.gd`) replace output grepping (T1/T4/T8/T11/T12/T14).
- **Gate matrix.** `docs/gate-matrix.md` + `test_gate_matrix.py`: every `STAGE_ORDER` stage maps to a
  named refusing test, AST-checked (T34, closure T38).
- **PLUGIN DIFF rule (restated).** Every diff to `godot/addons/gdgs/` is recorded in this file. This
  run made NO GDGS diffs: `git diff 9f1747a~15 HEAD -- godot/addons` (base `983311f`) is empty,
  verified 2026-12-04. No schema change either (still `splat_relight_schema 2`).
- **Not done / carried:** train_base writes ply then metrics non-atomically as a pair and nothing
  invalidates a stale `decompose.vply` after a retrain (D1 review P3s); no tags are cut by workers —
  the orchestrator tags after merge.

## 2026-12-04 — T39 corrections to the T35 release entry (append-only; old lines above stay as written)
- **Publish order (train_base / refresh_baseline).** The T35 entry says outputs are "written to `.tmp`, gated,
  and only then `os.replace`d". The code order is: GATE first, then write `.tmp`, then `os.replace`
  (`train_base.py:144-163`, `refresh_baseline.py:188-216`; `test_refused_never_calls_write_ply` pins that a
  refused run never writes). Effect unchanged: a refused run leaves the previous artifact byte-identical.
- **`--neutral`.** The T35 entry says `--neutral` "deletes the marker". Correct: `run.py --neutral` only lifts
  the lone-`export` refusal; the neutral `export` stage then removes the stale `asset_env_sh.json`
  (`export.py` ~545). Attribution: out-of-order/duplicate `--stages` and empty `--all-assets` are T15 `5b1ef01`;
  the `--steps/--fps <= 0` rejection is T18 `471c196` (not T15).
- **Added to 0.33.0:** T37 `a8cc2b6` (`ply_loader_gate.gd`) and T36 `751dd33` (`godot/relight/tools/run_gates.sh`,
  six default gates incl. `ply_loader_gate`). CLAUDE.md Commands now lists both.

## 2026-12-05 — orchestrated hardening run, round 2 (v0.34.0): conventions that now hold

Slices T18b–T58 (shas in `CHANGELOG.md` [0.34.0]; `git log v0.33.0..HEAD`). Recorded once:

- **Atomic publish everywhere (T45–T45d).** Every PLY/metrics writer goes through `ply_io`
  `atomic_open` / `AtomicPublish`; a failed write no longer truncates the prior output. SIGTERM is
  guarded (exit 143 re-raised before the decompose refusal branch).
- **Finite-or-refuse (T46/T46b/T20/T55).** Gate flags cannot be disabled by NaN/Inf/bool; `train_base`
  refuses non-finite parameters and zero-norm quaternions (rc 3, refused json).
- **Refused ingest stops downstream (T18b).** `ingest_refused.json` marker, re-judged by
  `guard_failures`; `--asset` refuses, `--all-assets` skips and lists.
- **Path semantics (T56, A4-01).** `run.py` resolves `--out-root` / `--video` ONCE against the CALLER's
  cwd to absolute paths; the overwrite guard and the stage children (cwd = repo root) see the same
  directory. Behaviour change: a relative path previously resolved against the repo root in the
  children. No documented invocation breaks (T58 states it in `--help` and `pipeline.md`).
- **Docs truth.** Tracked files must not cite untracked `orch/<path>` files (scanned by test);
  `python -m precompute.stages.X` is the stage invocation, with the bare-script modules derived by a
  behaviour test (T57/T58).
- **PLUGIN DIFF rule.** NO GDGS diffs this run (`git diff v0.33.0 HEAD -- godot/addons` empty); no
  schema change (still `splat_relight_schema 2`). No tag is cut by workers.

## 2026-12-06 — T64 corrections to the 0.34.0 entry (append-only; old lines above stay as written)
- **Atomic publish is NOT universal.** The 2026-12-05 entry ("Every PLY/metrics writer goes through `ply_io`
  `atomic_open` / `AtomicPublish`") and the `CHANGELOG.md` 0.34.0 T45 line overclaimed. True: writers routed
  through `ply_io` (`label`/`transmission`/`export`/`decompose` outputs) are atomic; `ingest_refused.json`
  and the `train_base`/`refresh_baseline` ply+metrics publishes use their own tmp+`os.replace`. Plain
  non-atomic `open(...,"w")`: `metrics_ingest.json` (`ingest.py`), `metrics_clean.json` (`clean_relight.py`),
  and the `train_base`/`refresh_baseline` refused jsons (as `ply_io.py` already noted). Decision: reword, do
  not convert (ingest/train_base are outside this slice); `test_docs_truth` pins an allow-list of plain
  writers so a new one is a conscious edit. CHANGELOG reworded in place (minimal).
- **clean_relight emission gate (A5-08).** `gate_output` now checks emission finite and >= 0 (upper unbounded,
  schema v2); before, NaN/negative emission was written with rc 0. `export` already validates emission via
  `validate_ranges`; `transmission` passes it through unchanged.
- **decompose baseline location (A5-11).** The baseline `metrics_<in-stem>.json` is resolved BESIDE `--in`
  (the location `refresh_baseline` and `train_base` write), absolute from the caller's cwd; previously
  decompose looked beside `--out`. `baseline_metrics_path(inp)` lost its `out_dir` argument. A missing
  baseline now refuses before the optimization (was: after it). Same-dir invocations (all of `run.py`) behave
  identically.
- **Citation drift (A5-09).** `CHANGELOG.md` `relight_pass.gd:164` -> `:165` (derived by test). Remaining drifted
  cites live in `godot/` and `carpet_export_core.py`/its test (outside T64 scope; carried).


## 2026-12-09 — T70 housekeeping + owner decisions (perf target, GDGS diffs, SH trim)
- **Owner decisions (2026-12-06).** (1) Perf target = 60 fps @ 1080p with AS MANY visible splats as possible
  (replaces the fixed "≤ 1.5 M" cap in CLAUDE.md Deliverables; the budget is measured and recorded per release,
  `docs/2026-07-18-perf-3b-findings.md` today, last data point 1.45M splats / 277 fps; per-asset Gaussian-budget
  gotcha unchanged). (2) Diffs to the vendored GDGS plugin are allowed where measurements justify them, each
  logged here. (3) SH-band trim only if visually free (to be verified before adopting).
- **Reader strictness (A3-02).** `read_asset_ply` now matches the Godot importer: refuses a `label` whose PLY type
  is not uchar, a label above `max(schema.LABELS)`, and a partial emission triple (none = zeros, v1 unchanged).
  Probe: array hashes of every readable `assets/built/*/*.vply|relightply` and `godot/gs_assets/*` identical
  before/after (`decompose.vply` intermediates are not asset PLYs and were already refused).
- **Symlink hole (A2-04).** `.gitignore` dir-only patterns do not match a symlink of that name; added no-slash twins
  for datasets, .smoke, .perf, scaffold, .claude, .venv, venv, godot/.godot, godot/shots, assets/synthetic.
  `test_repo_hygiene.py` pins no tracked symlink + dir/symlink ignore in a scratch repo.

## 2026-12-29 — release 0.35.0 (orchestrated hardening run, round 3): what is decided, what is parked
Slices T64, T63, T48, T70, T62, T44, T71, T67, T44b, T67b, T73, T72, T74, T75 (shas in `CHANGELOG.md` [0.35.0];
`git log ad7793d..1e85658`). The T58–T61 commits merged after the 0.34.0 cut are already in the [0.34.0] section.

- **GDGS untouched, schema unchanged.** `git diff ad7793d 1e85658 -- godot/addons` is empty; still
  `splat_relight_schema 2`. The owner decision of 2026-12-06 (plugin diffs allowed where measurements justify them,
  each logged here) was not exercised in this release.
- **Perf budget is recorded, not a cap** (T67/T67b, `docs/2026-12-06-perf-remeasure.md`). Measured on the real
  display (1080p, vsync off, RTX 3090): 1,452,203 splats at 275 fps (flat config; July: 277.0), hero 2,405,519 at
  179 fps (July: 180.6), scaling carpets up to 5,761,710 splats at 118 fps. Where 60 fps breaks is EXTRAPOLATED, not
  measured: roughly 7–14M visible splats depending on view distance (close view ~7M, far camera ~13–14M). Budget
  decisions use viewport GPU ms, not wall ms. The harness refuses a dead render path (`CARPET_PERF_INVALID`).
- **SH bands 1–3 never reach a pixel for relight assets** (T71, `docs/2026-12-06-sh-trim-investigation.md`). The
  trim is NOT implemented. It stays pending an OWNER decision: must vanilla-PLY viewing (no relight material) keep
  SH bands (doc option G vs S). Until answered no layout edit is made; the doc carries the full edit list and
  states the frame-time gain as a hypothesis.
- **LOD-by-swap is parked.** The T68 design + `lod_prune` spike and T69 live on unmerged branches
  (`orch/T68-rework-1`, `orch/T69-rework-1`) and are NOT part of 0.35.0. Review R82 found that every swap that
  changes the point count also forces a full GDGS GPU-state rebuild (`rebuild_gpu_state` on the next frame), a cost
  the design's swap model had omitted; until that cost is measured and the plugin-diff question (capacity
  reservation) is decided, no LOD swap is built. T67's distance probe is explicitly too thin to set LOD thresholds.
- **Strictness conventions that now hold.** `REQUIRE_*` strictness is snapshotted at `pytest_configure` and any
  skip fails the session while a flag is set (T48, T73, T74); `smoke.sh` / `run_gates.sh` judge Godot output by
  exit, `SCRIPT ERROR`, anchored marker and timeout (T62); readers and the decompose writer refuse non-`uchar`
  labels, partial emission and degenerate quaternions (T70, T72, T75); a single deferred SIGTERM is honoured exactly
  once (T72, T75).
- **`run.py --all-assets --parallel`** (T44, T44b) is opt-in; the default sequential rotation is unchanged except
  that stage children always get `CUDA_DEVICE_ORDER=PCI_BUS_ID`. The GPU idle probe fails closed (a display GPU
  needs `--gpu-idle-baseline` or a raised `--gpu-idle-mem-mb`). The pgid-reuse race on kill is narrowed, not eliminated (R87 MINOR-1).
- No tag is cut by the worker; the lead tags `v0.35.0` after merge.
