# precompute/ — the offline pipeline

Turns raw multi-view images into a built relightable asset. Stages are resumable CLI
scripts; each writes a `metrics.json`. Runs in the `splat-relight` conda env (cu124, sm_86).

Run stage and tool modules from the repo root as `python -m precompute.stages.X` / `python -m precompute.tools.X`;
only `run.py` and `stages/ingest.py` also work as bare scripts (every other module fails with
`ModuleNotFoundError: No module named 'precompute'` when invoked as `python precompute/stages/X.py`).

| Path | What |
|---|---|
| `core/schema.py` | THE schema contract (`splat_relight_schema`). Field list + version + labels. |
| `core/ply_io.py` | **The only place that touches PLY vertex BYTES.** Extended + standard-3DGS read/write, and the single COLMAP→Godot conversion (`diag(1,-1,-1)`). |
| `core/ply_header.py` | The PLY *header* parser used by `ply_io` (imported as `_parse_header`) and `carpet_export_core`; stdlib-only (no numpy) so Blender's bundled interpreter can share it. Header only; never the body. NOT the only header scan: `tools/gaussian_twinkle.py::_ply_header_markers` is a second, marker-only scan (schema comment + property names), and `synthetic/make_plant.py` writes its own tiny PLY. |
| `core/colmap_io.py` | COLMAP TXT model reader (intrinsics, world→cam poses, SfM points). |
| `stages/train_base.py` | Vanilla 3DGS via gsplat (`rasterization` + `DefaultStrategy`). |
| `stages/ingest.py` | Frame extraction + COLMAP SfM (separate `colmap` env). |
| `stages/decompose.py` | Inverse rendering (GI-GS-style port onto gsplat; vendored env-BRDF in `vendor/gigs/`): per-Gaussian albedo/normal/rough + SH env light; re-render PSNR gate vs `train_base`. Writes `decompose.vply`. |
| `stages/label.py` | Heuristic v1 (height + color) per-Gaussian material label (ground/grass/leaf/bark/opaque). |
| `stages/transmission.py` | Constant-per-label `trans` for grass/leaf, rewritten on the built `asset.vply` (no coord change). |
| `tools/` | Not stages: `clean_relight`, `vanilla_to_relight`, `relight_to_vanilla`, `refresh_baseline` (cleaned-cloud baseline), `gaussian_twinkle` (normal-quality metric), `carpet_export_core` (pure half of the Blender carpet exporter). |
| `stages/export.py` | Standard-3DGS PLY → extended schema. **Coordinate conversion happens here, exactly once.** |
| `run.py` | Driver: `--asset --stages --gpu`; stage order `ingest,train_base,decompose,label,export,transmission`; `--all-assets` rotates GPUs sequentially; `--all-assets --parallel` runs one asset per idle GPU concurrently (idle probe, fail-closed; SIGTERM reaps all children). |
| `tests/` | Golden tests (ply_io, coord invariance, decompose, label, transmission, run driver, Blender carpet export, ...). Run before schema/decompose changes. |

## Gotchas / rules
- Run gsplat with `CUDA_HOME=$CONDA_PREFIX TORCH_CUDA_ARCH_LIST=8.6` (JIT compile). Full recipe: `docs/decisions.md`.
- **albedo = SH degree-0 ONLY.** Never bake higher SH into albedo.
- Schema change → bump `SCHEMA_VERSION` + update the Godot importer **in the same commit**. Production reader/writer lives in `ply_io.py` (exceptions: the header scan in `gaussian_twinkle.py` and the synthetic writer in `make_plant.py`, see `core/ply_header.py` row).
- SOURCE data is read-only: `datasets/` and `/media/lukas/gg/photoscan` — never modify or
  delete. `assets/raw/<name>/` is the ingest WORKSPACE: stages may create derived outputs
  there (frames, COLMAP db/model), but never touch source clips or another asset's dir.
- COLMAP runs in a SEPARATE `colmap` conda env (`conda run -n colmap ...`); GPU flags are `FeatureExtraction.use_gpu` / `FeatureMatching.use_gpu` on this COLMAP (4.1.0).
- Every stage asserts a metric that would FAIL if it broke (`train_base`: count / cap / test views / held-out PSNR finite + floor, and non-finite xyz/scale/rot/opacity/sh or zero-norm quaternions refuse (T55; rc 3, `metrics_train_base_refused.json`, nothing published); later stages add attribute range checks and the re-render PSNR budget).

**Status:** M1 done; `decompose` (D1 decided), `label`, `transmission` shipped; built assets are `asset.vply`; the exporter writes schema v2 (`core/schema.py` SCHEMA_VERSION=2) but the current built hero assets (`assets/built/*/asset.vply`, `godot/gs_assets/*.vply`) are still v1 (`splat_relight_schema 1`, metrics_export `schema_version` 1; re-export pending, GOALS G16). Current state: `docs/decisions.md` + `tasks/QUEUE.md`.
