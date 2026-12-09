# CLAUDE.md — splat-relight

Relightable Gaussian-splat foliage tech demo in **Godot 4.7** (Forward+), built from the user's
**photogrammetry datasets**, with an **offline precompute pipeline** that produces
delit, labeled, relightable splat assets.

Core thesis: **intelligence at author time, cheap blend at runtime.** The precompute
pipeline decomposes baked appearance into per-Gaussian material attributes; the Godot
runtime shades them per frame with a small compute pass. **No neural networks at runtime.**

---

## Session workflow — read to orient (apothekary layers + dark-factory)

Layered memory workflow. Each session, read in order: (1) this file + the `MEMORY.md`
index (auto-loaded); (2) `docs/decisions.md` — decisions + full env/build recipe + results;
(3) `tasks/QUEUE.md` (ranked work) + `tasks/DECISIONS.md` (**OPEN rows are walls**);
(4) latest `lore/notes_*.md`; (5) subtree `CLAUDE.md` in `precompute/` and `godot/` (auto-load
when working there). `KICKSTART.md` = cold-start onboarding + the checklist.

**Two-thread contract:** interactive sessions are the PLANNER/orchestrator (own
tasks/docs/prototypes/config/memory); the `dark-factory` skill runs the IMPLEMENTER loop
(code/tests/changelog/version/commits) behind lane/commit/stop hooks. Single-writer lanes;
config in `.dark-factory/config.json`.

---

## Deliverables (definition of done)

1. `precompute/` — CLI pipeline: raw multi-view images → `assets/built/<name>/asset.vply`
   (extended schema below) + metrics. One command rebuilds an asset end to end.
2. `godot/` — demo project: a ground carpet of instanced foliage splat blocks +
   a few mesh objects, one orbiting directional light, UI toggles for
   **raw/relit** and **transmission on/off**. Target 60 fps @ 1080p with as many visible splats as possible; the measured budget is recorded per release in docs (`docs/2026-07-18-perf-3b-findings.md` today; last measured data point 1.45M splats at 277 fps, July).

Non-goals (do not build): close-up hero foliage, mirror/sharp reflections, scene-scale
reconstruction, a splat rasterizer from scratch, any per-frame neural shading.

---

## Architecture (decided — do not re-litigate)

### Per-Gaussian asset schema (the contract)
Standard 3DGS fields (position, scale, rotation quat, opacity) **plus**:

| field | type | meaning |
|---|---|---|
| `albedo_r/g/b` | f32 | light-free base color (SH degree 0 ONLY — never bake higher SH) |
| `nx/ny/nz` | f32 | unit normal (shortest covariance axis, refined by decompose) |
| `rough` | f32 | roughness [0,1] |
| `trans` | f32 | transmission [0,1] — drives backlit/wrap term for thin foliage |
| `emission_r/g/b` | f32 | additive unlit emissive radiance (schema v2); lower-bounded 0, upper UNBOUNDED. Zero for all current assets — format provisioning for a future authoring path |
| `label` | u8 | 0=ground 1=grass 2=leaf 3=bark 4=opaque (extend as needed) |
| `b{i}_r/g/b` | f32 | OPTIONAL: baked lighting-basis coefficients (mode B) |

Binary little-endian PLY. PLY header comment: `splat_relight_schema 2`.
Any schema change bumps the version and updates exporter **and** Godot importer
in the same commit. Reader/writer lives in `precompute/core/ply_io.py` only.

### Runtime shading (Godot compute pass, per visible Gaussian)
```
direct = max(dot(N, L), 0)
back   = trans * pow(max(dot(-N, L), 0) * 0.5 + 0.5, wrap_power)   # cheap wrap translucency
color  = albedo * (direct + back) * light_color + albedo * ambient * ambient_sh(N)
color += emission                                                 # v2: unlit additive, 0 today
```
- `ambient` = the ambient slider; `ambient_sh(N)` = a **DC-normalized env shape** (unit
  sphere-mean luma), so the ambient term = slider × unit-mean env shape, i.e. the slider
  sets the ambient energy budget exactly like the flat fallback and the env contributes only
  directional shape + relative tint — NOT the raw capture energy. When no env sidecar is
  bound, `ambient_sh(N)` collapses to the flat `ambient` constant. DC-normalization is
  runtime-side ONLY (`RelightPass.set_env_sh`); exported sidecar bytes stay ground truth.
- **Mode A (default, M2):** direct eval from albedo/normal/rough/trans as above.
- **Mode B (stretch, M5):** PRT-lite — `color = Σ w_i · b_i`, weights = current light
  projected onto the baked basis. Linear blend of baked states only.

### Rendering host
Fork/vendor **GDGS** (`ReconWorldLab/godot-gaussian-splatting`, MIT) into
`godot/addons/gdgs/`. It already solves import, GaussianSplatNode, GPU sort,
rasterize, and **depth compositing against meshes** — keep all of that untouched.
Read the plugin source before editing. Insert exactly one compute pass that writes
the shaded color into whatever per-splat color buffer the rasterizer consumes.
Keep our code in `godot/relight/`; record every diff to the plugin in `docs/decisions.md`.

### Precompute pipeline (stages = CLI scripts, each resumable, each writes metrics.json)
1. `ingest` — COLMAP/GLOMAP SfM (skip if dataset ships poses).
2. `train_base` — vanilla 3DGS via **gsplat**. Baseline + sanity.
3. `decompose` — inverse rendering: recover per-Gaussian albedo/normal/rough + an
   environment-light estimate so the PBR re-render matches inputs (GS-IR-style).
   **Vendor an existing open implementation and adapt it; do not write the
   optimization from scratch.** Prefer porting its losses onto gsplat over fixing
   legacy CUDA kernels (see Blackwell note).
4. `label` — segment Gaussians ground/grass/leaf/bark. v1 = height + color heuristics;
   later = SAM masks projected from source views.
5. `transmission` — per-Gaussian `trans` for grass/leaf labels from backlit-view
   brightness residuals. **Acceptable v1: constant per label.** Thin-leaf translucency
   is the known-hard case; do not block on it.
6. `bake_basis` (mode B only) — re-render asset under N HDRI basis lights, fit `b_i`.
7. `export` — extended PLY + preview renders + metrics.

---

## Hardware & environment (critical — actual, per DECISIONS D0)

- **All compute is Ampere sm_86 on CUDA 12.4 / cu124**: local dev = 1× RTX 3090; batch =
  the trader 4×3090 box (verify GPUs idle first, low priority — see the
  `reference-gpu-servers` memory entry; endpoint is private, never in this repo).
- Build/JIT CUDA extensions with `TORCH_CUDA_ARCH_LIST="8.6"` and
  `CUDA_HOME=$CONDA_PREFIX` (`run.py` sets both if unset). Full hard-won env recipe:
  `docs/decisions.md` (2026-07-11) + `precompute/env.yml`.
- A separate Blackwell 5090 burn-in box exists but is **leave-alone**; the original
  sm_120/cu128 notes apply only if work ever moves there (see env.yml comments).
- **Parallelism model = one asset per GPU** via `CUDA_VISIBLE_DEVICES` (never multi-GPU a
  single training job — assets are small, minutes each). `run.py --all-assets` is
  SEQUENTIAL GPU rotation by default (one asset at a time, GPU index rotated); **`--all-assets --parallel`**
  is true concurrent dispatch: a `subprocess.Popen` slot pool, one process per GPU in `--gpus`, one asset
  per slot, a per-GPU idle probe (nvidia-smi memory/util, fail closed) before EVERY assignment per the
  trader invariant, one failing asset never stops the others (exit 1, per-asset ledger), SIGTERM/SIGINT
  deferred across fork+registration then every child process group killed and reaped (exit 143/130).
- Python 3.10+, env pinned in `precompute/env.yml`. gsplat backend.

## Coordinate systems (one conversion per producer, each in exactly one place)
Two producers feed the runtime, so there are exactly TWO conversion sites — each applied
once, each documented at its site. Never add a third, and never pre-convert upstream.

**1. Splat DATA — COLMAP → Godot (in `export`).** COLMAP: right-handed, x-right / y-down /
z-forward. Godot: right-handed, Y-up, −Z forward. Convert **exactly once, in `export`**;
matrix documented in `core/ply_io.py` (`colmap_to_godot`, `diag(1,-1,-1)`). The Godot
importer assumes Godot convention. If an asset renders flipped/rotated, the bug is in
export — never patch it Godot-side.

**2. Carpet INSTANCE TRS — Blender → Godot (in `carpet_loader`).** Blender: right-handed,
Z-up, −Y forward. A `carpet/<name>.instances.json` tagged `frame:"blender_zup"` carries raw
Blender-frame TRS; `godot/relight/carpet_loader.gd` converts it **exactly once at load**
(`M = [[-1,0,0],[0,0,1],[0,1,0]]`, det +1, yaw sign preserved — full derivation in that
file's FRAME header block). `frame:"godot"` docs are taken verbatim, unconverted. The
Blender producer (`blender/splat_carpet_export.py`) NEVER pre-converts — it has no option
to. If a Blender-authored carpet lands mirrored or rotated, the bug is in the loader.

These are independent: conversion 2 moves per-instance placement only and never touches
the `.vply` splat bytes, which are already Godot-convention by conversion 1.

---

## Repo layout
```
precompute/
  core/          # ply_io.py, gaussian math, metrics, schema constants
  stages/        # ingest.py train_base.py decompose.py label.py export.py transmission.py  (bake_basis = M5 stretch, not built)
  tools/         # clean_relight, vanilla_to_relight, relight_to_vanilla, refresh_baseline, carpet_export_core, ...
  tests/         # golden tests (see Validation)
  run.py         # driver: --asset --stages --gpu; --all-assets [--parallel]
godot/
  addons/gdgs/   # vendored plugin (MIT, attribute upstream)
  relight/       # our compute shaders (.glsl), GDScript glue, smoke_test.gd
  scenes/        # single_asset.tscn, viewer.tscn (carpet is built at runtime by relight/carpet_loader.gd; no carpet.tscn)
assets/
  raw/<name>/    # user photogrammetry inputs — GITIGNORED, never committed
  built/<name>/  # asset.vply, preview/, metrics.json (< 200 MB each)
docs/decisions.md  # append-only log: every architecture change + plugin diff
```

## Milestones (strict order; each must be independently demo-able)
- **M0** — GDGS renders one of the user's existing vanilla splats in Godot beside a
  mesh cube; occlusion correct both directions. (Validates the whole render path first.)
- **M1** — `train_base` + `export` reproduce the M0 asset end to end from raw images
  on Ampere sm_86/cu124 (per D0). (Validates env + build.)
- **M2** — `decompose` outputs a neutral asset; Godot relight pass with one orbiting
  directional light; visible relighting; ambient term prevents black shadows.
- **M3** — transmission: backlit grass/leaf glow when light is behind; UI toggle.
- **M4** — carpet: instanced blocks sharing Gaussian data (GDGS supports this),
  5–15 asset variants, random yaw/scale scatter on a ground plane; hit perf target.
- **M5 (stretch)** — per-block rigid wind from a shared world-space noise field
  (coherent across neighbors, not per-block jitter); mode B basis blend.

## Validation — you cannot see pixels, so validate on data
- Every stage asserts into `metrics.json`; `train_base` gates count, cap, test views, held-out PSNR (finite + floor) and the
  trained parameters (non-finite xyz/scale/rot/opacity/sh or zero-norm quaternions refuse, rc 3), the later stages add attribute range/NaN checks,
  and **re-render PSNR vs held-out views** (`decompose` must re-render within a fixed
  dB budget of `train_base` — if it can't reproduce the inputs, the decomposition is wrong).
- `precompute/tests/`: golden test — tiny synthetic asset (~50 Gaussians) with known
  albedo and light; `decompose` must recover albedo within tolerance. Run before any
  change to decompose.
- Godot: `smoke_test.gd` (M0 data gate, headless) prints `is GaussianResource`, `point_count`/buffer
  lengths, AABB, `xyz_checksum` and `SMOKE_RESULT PASS|FAIL`; exits nonzero on failure. It does NOT
  print frame time (perf is measured by the separate `*_perf.gd` tools on a real display). Screenshots (via Godot MCP
  if configured) are for human eyeballing only — never a pass/fail gate.
- Rule: **no stage is "done" without a metric that would fail if it broke.**

## Gotchas / standing decisions
- Foliage normals are noisy: shortest-axis normal, orient toward the dominant camera
  hemisphere, let `decompose` refine. Never trust raw normals for shading.
- Albedo = SH degree 0 only. Higher SH orders re-bake lighting — forbidden in exports.
- Middle-distance target: keep per-asset Gaussian budgets low; prefer more instances
  of cheaper blocks over fewer expensive ones.
- Inverse rendering assumes opaque microfacet surfaces — expect clean results on
  ground/bark/dense clumps, messy on individual thin leaves. That is expected; the
  `trans` channel is the mitigation, not a bug to chase.
- Ask the user before: adding runtime dependencies to the Godot project, changing the
  PLY schema, or replacing the vendored inverse-rendering implementation.

## Commands (keep current as implemented)
```
python precompute/run.py --asset <name> --stages all --gpu 0      # bare name under assets/raw/
python precompute/run.py --all-assets --stages all --gpus 0,1,2,3 # SEQUENTIAL GPU rotation
python precompute/run.py --all-assets --parallel --stages all --gpus 0,1,2,3 # concurrent: one asset per idle GPU
~/godot/godot --path godot --headless --script res://relight/tools/smoke_test.gd          # M0 data gate (cactus .ply)
~/godot/godot --path godot --headless --script res://relight/tools/relight_smoke.gd       # extended-asset importer/buffer gate
~/godot/godot --path godot --headless --script res://relight/tools/carpet_smoke.gd
~/godot/godot --path godot --headless --script res://relight/tools/splat_studio_smoke.gd
~/godot/godot --path godot --headless --script res://relight/tools/string_guard_gate.gd
~/godot/godot --path godot --headless --script res://relight/tools/ply_loader_gate.gd         # PLY loader refusal gate
godot/relight/tools/run_gates.sh                                                           # all 6 gates above, one command (see below)
conda run -n splat-relight python -m pytest precompute/tests -q
```
Godot smokes: pass = exit 0 and no output line starting `SCRIPT ERROR`.
`run_gates.sh` (any cwd) runs the six gates and FAILS (exit 1; 2 if `godot/.godot` or the binary is missing) on any gate
exit != 0, a `SCRIPT ERROR` line, a case-insensitive `formatting` engine error, a missing success marker
(`_RESULT PASS` / `] OK:`) or a timeout. Knobs: `GODOT_BIN` (default `~/godot/godot`), `GATES="a b"` (subset of
gate names, default all six), `GATE_TIMEOUT` (seconds per gate, default 600), `GODOT_PROJECT_DIR`. Prints
`RUN_GATES_RESULT PASS|FAIL`. `run_gates.sh` regenerates the `smoke_test` import cache (a failed fresh import FAILS the run), so a concurrent direct `godot --script res://relight/tools/smoke_test.gd` can fail transiently while it runs.
Strict release gate (silent skips become failures; must show 0 skipped): set `REQUIRE_BLENDER=1 REQUIRE_GODOT=1
REQUIRE_CUDA=1` (`GODOT_BIN` resolves Godot) and run `pytest precompute/tests -q -rs`.
Stage order is fixed (`ingest,train_base,decompose,label,export,transmission`; out-of-order or
duplicate `--stages` is rejected). `--stages export` alone is the M1 *neutral* path: on a
decompose-built asset it would replace the relightable `asset.vply` with the neutral placeholder.
Shipped contract (T18, hardened T27): **`run.py`** (not the export stage; `_export_overwrite_refusal` in
`precompute/run.py`, both `--asset` and `--all-assets` paths) refuses a lone `export` (no `decompose`/`label` in
`--stages`) when the built dir shows a decompose-built (relightable) asset: (a) `asset_env_sh.json` exists next to
it (exact marker; refuses even if `asset.vply` is absent), OR (b) `metrics_export.json` says `decompose_mode: true`
AND `asset.vply` exists, OR (c) `metrics_export.json` is unreadable/corrupt/non-dict AND `asset.vply` exists
(fail closed). Fresh dirs, neutral-built assets, and `decompose_mode: true` with no `asset.vply` and no marker are
NOT refused. `--all-assets` lists every offender before exiting nonzero (nothing runs). `--neutral` bypasses all
of it (`run.py --help`: "allow a lone `export` to overwrite a decompose-built (relightable) asset with the M1
neutral placeholder (default: refuse)"), deletes `asset_env_sh.json`, and prints a stderr warning if `export` is
not in `--stages`. A direct `python -m precompute.stages.export` call has no such guard.
Ingest refusal (T18b): a refused `ingest` (guards in `ingest.guard_failures`) writes `ingest_refused.json` next to
`metrics_ingest.json`; `train_base` (entry, rc 1, no refused file) and `run.py` re-judge the workspace via
`ingest.refusal_reason` (marker, or `passed:false`/corrupt/guard-failing metrics, fail closed): `--asset` refuses and
`--all-assets` SKIPS + lists the asset (exit nonzero) whenever `train_base`/`decompose` would consume it without
`ingest` in `--stages`; a passing re-ingest removes the marker.

Blender tests (`test_blender_carpet_export.py`) locate Blender via `SPLAT_BLENDER` (explicit,
never falls through) → `PATH` → `/snap/bin/blender`; absent Blender SKIPS them unless
`REQUIRE_BLENDER=1`, which makes absence a failure. If `conda` is not on PATH, prefix
`PATH=$HOME/miniconda3/bin:$PATH`:
```
PATH=$HOME/miniconda3/bin:$PATH REQUIRE_BLENDER=1 SPLAT_BLENDER=$(which blender) \
  conda run -n splat-relight python -m pytest precompute/tests/test_blender_carpet_export.py -q
```

## Open items (day-one questions — all resolved; open questions live ONLY in tasks/DECISIONS.md)
- [x] Datasets: described in `docs/decisions.md` (clips in `datasets/pixel4/`, no poses — fresh SfM per D0)
- [x] Inverse-rendering implementation for `decompose` → decided (GI-GS-style port onto gsplat; see `docs/decisions.md` / DECISIONS D1)
- [x] Godot 4.7-stable; GDGS pinned @ `be61f8f` v2.2.0 (D0b; `godot/addons/gdgs/VENDORED_COMMIT.txt`)
