# Pipeline guide — clip → asset → Godot

A hands-on walkthrough of the precompute pipeline and how to view its output in Godot.
This is the **guide** the records don't give you: `docs/decisions.md` is the *why*,
`CLAUDE.md` is the *contract*, the task files are *work orders* — this file is the
*how*, start to finish, with copy-paste commands.

**Where it sits in the read-order:** read `CLAUDE.md` (thesis + invariants) first, then
this guide to actually run something, then `docs/decisions.md` for the full env recipe and
per-decision history.

**Scope of the walkthrough:** on a machine with the environment already built (see
[Prerequisites](#prerequisites)), following only this file reproduces **M1** (a rendered
splat) on `pxl_144634`, and the [M2 relightable path](#the-two-paths-m1-neutral-vs-m2-relightable)
adds decomposition. Every command runs from the repo root.

---

## Prerequisites

- **Two conda envs**, built per the day-one recipe — do **not** re-derive it here:
  see `docs/decisions.md` (2026-07-11 entry) and `precompute/env.yml`.
  - `splat-relight` (py3.11, torch cu124, gsplat) — runs `run.py` and every stage.
  - `colmap` (isolated) — the `ingest` stage shells into it for SfM; you never call it directly.
- **A GPU.** Everything is Ampere sm_86 / cu124 (local 3090 for dev). `run.py` sets
  `CUDA_HOME` / `TORCH_CUDA_ARCH_LIST=8.6` for you if unset.
- **Godot 4.7** at `~/godot/godot` (vendored GDGS plugin lives in `godot/addons/gdgs/`).

All `python` commands below assume the env is active:

```bash
conda activate splat-relight        # or prefix each command with:
                                    # ~/miniconda3/bin/conda run --no-capture-output -n splat-relight <cmd>
```

---

## The pipeline at a glance

`precompute/run.py` is the driver. It runs **stages by convention** for one asset,
pinning a GPU via `CUDA_VISIBLE_DEVICES` (never multi-GPU a single job). Each stage is
resumable and writes a `metrics_*.json` with a check that **fails if the stage broke** —
that file, not a screenshot, is the pass/fail signal.

| stage | reads | writes | gate (`metrics_*.json`) |
|---|---|---|---|
| `ingest` | a clip under `datasets/` | `assets/raw/<name>/colmap/dense/{sparse_txt,images}` | `metrics_ingest.json` — frames registered, reprojection error |
| `train_base` | raw `sparse_txt` + `images` | `assets/built/<name>/train_base.ply` | `metrics_train_base.json` — held-out PSNR finite and ≥ `--min-psnr`, final count ≤ `--max-gaussians` (when set), ≥ 1 test view, and finite xyz/scale/rot/opacity/sh with non-zero quaternions (`check_gates`; a refusal exits rc 3, writes `metrics_train_base_refused.json`, publishes nothing) |
| `decompose` | `train_base.ply` + views | `assets/built/<name>/decompose.vply` + `env_sh.json` | `metrics_decompose.json` — re-render PSNR within **1.5 dB** of `train_base` (else the decomposition is wrong) |
| `label` | `decompose.vply` | `decompose.vply` (rewrites the `label` column in place) | `metrics_label.json` — label distribution check; fails if the heuristic (height + albedo colour) collapsed to one blanket label |
| `export` | `train_base.ply` (+ `decompose.vply`, `env_sh.json`) | `assets/built/<name>/asset.vply` (+ `asset_env_sh.json`, the Godot-frame ambient sidecar) | `metrics_export.json` — schema/range/NaN + the one COLMAP→Godot flip |
| `transmission` | `asset.vply` | `asset.vply` (rewrites `trans` in place) | `metrics_transmission.json` — per-label `trans` assignment |

`--stages all` = `ingest,train_base,decompose,label,export,transmission` (in that order).
`bake_basis` (mode B) is not implemented yet. The extended per-Gaussian schema the stages
fill in (`albedo/normal/rough/trans/label`) is the contract — its fields and rules
live in `CLAUDE.md` and `precompute/core/schema.py`; not repeated here.

---

## Step 1 — pick (or record) a clip

The sample clips live in `datasets/pixel4/` (handheld Pixel-4 HEVC, ~30 fps; **read-only**
source — `assets/raw/<name>/` is the writable workspace).

What makes footage work, learned the hard way (`docs/decisions.md` 2026-07-11):

- **Steady.** `PXL_20260711_144634633.LS.mp4` (`pxl_144634`) is the primary shakedown clip —
  slow, deliberate motion. `PXL_20260711_152641214.LS.mp4` is a **SKIP**: the movement is
  too fast, motion blur breaks SfM and training.
- **A texture anchor** in frame (ground detail, a distinct object) gives COLMAP features to
  register against.
- Handheld orbit-ish coverage of the subject; more overlap between frames = more registered
  cameras.

Asset naming is `pxl_<HHMMSS>`; `ingest` discovers the clip from `datasets/` by that token,
so `--asset pxl_144634` finds `PXL_20260711_144634633...` automatically (or pass `--video`
explicitly).

---

## Step 2 — run the pipeline

### The two paths: M1 (neutral) vs M2 (relightable)

Whether the exported asset is **relightable** depends on one thing: is `decompose` in the
`--stages` list for this run?

- **No `decompose`** → `export` takes the **M1 neutral** path: a valid schema asset with
  placeholder materials (baked SH-DC appearance, shortest-axis normal). It renders, but
  relighting double-lights. This is the M1 milestone.
- **With `decompose`** → `export` consumes the solved albedo/normal/rough + recovered
  `env_sh.json` (**M2 relightable**). This is what the runtime relight pass is for.

### Reproduce M1 on `pxl_144634`

The raw workspace for `pxl_144634` exists on the author's machine only (`assets/raw/` is
gitignored and not in a fresh clone), so there `ingest` resumes (it backfills completed
steps rather than re-running SfM). On a fresh clone `run.py` exits early (no raw workspace,
and the source clips under `datasets/` are not published) — see the *Fresh clip* note below.
`assets/built/pxl_144634/` is a decompose-built (relightable) asset, so `run.py` refuses a
lone `export` over it. The M1 reproduction therefore builds into a gitignored scratch out-root
and leaves the shipped hero untouched:

```bash
python precompute/run.py --asset pxl_144634 --stages ingest,train_base,export --gpu 0 --neutral \
    --out-root .smoke/built
```

Output lands in `.smoke/built/pxl_144634/`: `train_base.ply`, `asset.vply`, and the
`metrics_*.json` gates. M1 reference numbers: 204/204 frames registered, ~2.41 M
gaussians, ~21.7 dB held-out PSNR.

> Relative `--out-root` / `--video` paths resolve against the CALLER's cwd (changed in 0.34.0; before, the stage children resolved them against the repo root).
>
> **Footnote (explicit opt-in, destructive):** omitting `--out-root` makes the same command write
> into the real `assets/built/pxl_144634/`. That REPLACES the relightable `asset.vply` (untracked,
> gitignored, and not reproducible via `run.py` — see the Disclosure below), retrains the untracked
> 567 MB `train_base.ply`, and deletes the tracked `asset_env_sh.json` sidecar. Do that only if you
> mean to discard the shipped hero.

> **Fresh clip (no raw workspace yet):** `run.py` fails fast if `assets/raw/<name>/`
> is missing. Do the first extraction with the ingest module directly (it creates the
> workspace), then hand off to `run.py`:
> ```bash
> python -m precompute.stages.ingest --asset <new_clip> \
>     --video datasets/pixel4/<clip>.mp4 --fps 10
> python precompute/run.py --asset <new_clip> --stages train_base,export --gpu 0 --neutral \
>     --out-root .smoke/built
> ```
> Use a NEW asset name (placeholder `<new_clip>` above), never a real built asset such as
> `pxl_144634` / `pxl_131945`: `--neutral` on a real built asset REPLACES its `asset.vply` with the
> neutral placeholder and deletes its tracked `asset_env_sh.json` sidecar. `--out-root .smoke/built`
> (gitignored) keeps the output out of the tracked tree.
> (`run.py` refuses a lone `export` (an `export` run without `decompose`/`label`) when
> `assets/built/<name>/asset_env_sh.json` exists, or when `asset.vply` exists and
> `metrics_export.json` says `decompose_mode: true` or is unreadable. The sidecar is tracked, so a
> fresh clone is refused too for the real hero names, even with no `asset.vply` on disk; a brand-new
> asset name has no sidecar, so on a fresh asset dir `--neutral` is harmless.)

### The full relightable asset (M2)

```bash
# everything from scratch:
python precompute/run.py --asset pxl_144634 --stages all --gpu 0
# or just add decomposition on top of an existing train_base.ply:
python precompute/run.py --asset pxl_144634 --stages decompose,export --gpu 0
```

> **`decompose,export` skips `label` and `transmission`:** the result is a blanket-leaf asset with
> `trans` = 0, and run after an earlier `label` run it drops those labels (`decompose`
> rewrites `decompose.vply`, discarding the earlier `label` column). For a labelled, translucent asset use the full list
> `--stages decompose,label,export,transmission` (or `--stages all`).

> **These do NOT reproduce the shipped hero assets.** `run.py` hard-codes
> `--in <built>/train_base.ply` for `decompose` (`precompute/run.py:125`) — not the hand-cleaned
> `train_base_clean.ply` — and has no `--max-sign-opposition` passthrough (no such flag in
> `run.py`; `decompose.py`'s `--max-sign-opposition` defaults to `0.05`, the shipped assets used `0.35`), so on
> these clouds the 5% sign-opposition gate refuses. Manual recipe (see the Disclosure
> below and `DECISIONS` D7 in `tasks/DECISIONS.md`): call `python -m precompute.stages.decompose --in
> <built>/train_base_clean.ply --sparse … --images … --out <built>/decompose.vply --env-out
> <built>/env_sh.json --max-sign-opposition 0.35` directly (mirror the argument set at
> `run.py:123-130`), then `run.py --stages label,export,transmission`. Prerequisite: a newly
> cleaned cloud first needs `precompute/tools/refresh_baseline.py` to write
> `metrics_train_base_clean.json` — `decompose` reads its baseline PSNR from
> `metrics_<in-stem>.json` and its always-on 1.5 dB gate REJECTS if that file is missing
> (`read_verified_baseline_psnr` then `enforce_rerender_budget` in `decompose.py`). That file is tracked for both heroes. The shipped heroes
> predate `label` (no `metrics_label.json`; `metrics_export.json` has a blanket `label: 2`;
> the `transmission` leaf count is every Gaussian), so their export was a manual
> `export --from-decompose … --env-sh …` followed by `transmission` (trans = 0.5, commit
> `05e15da`). Following the recipe above therefore yields heuristic `label` values and
> per-label `trans`, not the shipped blanket label 2 / uniform 0.5.

### The knobs that matter

Omit any of these to get the stage default. Full list: `python precompute/run.py --help`
(unknown flags are a hard error — a typo can't silently become a different experiment).

| flag | stage | what it does |
|---|---|---|
| `--fps` | ingest | frame extraction rate (default 10) |
| `--steps` | train_base | optimization steps (default 7000) |
| `--min-psnr` | train_base | fail if held-out PSNR falls below this (dB) |
| `--max-gaussians` | train_base | hard cap on the Gaussian count (budget control) |
| `--iterations` / `--pbr-iteration` | decompose | total iters / stage-1 (normal) iters |
| `--min-psnr-drop` | decompose | re-render gate width (default 1.5 dB — invariant, leave on) |
| `--prune-opacity` | export | drop near-transparent floaters (e.g. `0.02`) |
| `--trans-leaf` / `--trans-grass` | transmission | constant `trans` for those labels [0,1] |

**Minting a low-count carpet variant** (M4 blocks, per DECISIONS D2 — ~500k @ opacity-0.02):
decimate an existing hero `.vply` with `precompute/tools/clean_relight.py`
(`--prune-opacity`, AABB crop, label filter, decimation). See its module docstring for the
filter semantics and `metrics_clean.json` output.

---

## Step 3 — open it in Godot

The relight tools read the extended asset directly (via `RelightPlyLoader`, not Godot's
import system) and expect it as `godot/gs_assets/<name>.vply`, with the env-SH
ambient sidecar mirrored alongside as `<name>_env_sh.json`. `gs_assets/*` is gitignored —
these files (`gs_assets/*.vply`, `*_env_sh.json`) are gitignored working copies, no
`--import` step needed. (`.vply` = `schema.ASSET_EXT`, our non-vanilla extended splat; the
built `asset.vply` already carries it, so the mirror is a straight copy + rename to
`<name>.vply`.)

```bash
# mirror the built asset into gs_assets/ (rename to <name>.vply):
cp assets/built/pxl_144634/asset.vply        godot/gs_assets/pxl_144634.vply
# and the GODOT-frame env sidecar (export's asset_env_sh.json, NOT decompose's
# pre-flip env_sh.json — the reader refuses the pre-flip frame). M2 only:
cp assets/built/pxl_144634/asset_env_sh.json godot/gs_assets/pxl_144634_env_sh.json
```

### Data gate (headless, pass/fail)

```bash
SMOKE_ASSET=res://gs_assets/pxl_144634.vply SMOKE_MIN_COUNT=50000 \
  ~/godot/godot --headless --path godot --script res://relight/tools/relight_smoke.gd
```

`relight_smoke.gd` loads the extended asset through `RelightPlyLoader` and asserts
well-formed GPU + material buffers (and DC-normalized env-SH); it **exits nonzero on
failure**. (`smoke_test.gd` is the separate M0 gate for *vanilla* GDGS `.ply`, loaded via
the import system — it won't accept a `.vply`.) This is the gate; the screenshots
elsewhere are for human eyeballing only, never a pass/fail signal.

### Interactive viewer (real GPU)

```bash
RELIGHT_ASSET=res://gs_assets/pxl_144634.vply \
  DISPLAY=:0 ~/godot/godot --path godot res://scenes/viewer.tscn
```

`RELIGHT_ASSET` overrides the viewer's default asset (which is `pxl_144634.vply`);
omit it to load the default.

Controls (`relight/tools/orbit_viewer.gd`): left-drag orbits, wheel zooms; right-drag
places the sun (SPACE pauses the auto-orbit); `1`–`4` lighting presets; `5` = backlit
(the M3 transmission pose); `F` = camera flashlight (point light); `+`/`-` energy,
`[`/`]` ambient, `,`/`.` wrap power; the raw/relit and transmission UI toggles work throughout.

### Render tools (frames to disk)

The `relight/tools/render_*.gd` scripts render demo frames. They run on the **real GPU**
(no `--headless`) and write to `RELIGHT_SHOT_DIR`:

```bash
RELIGHT_SHOT_DIR=/abs/out/dir \
  DISPLAY=:0 ~/godot/godot --path godot --script res://relight/tools/render_orbit.gd
```

> **Real-GPU renders on `DISPLAY=:0`** must force and verify the window size — the display
> is dual-monitor and a naive launch lands at the wrong resolution (see the
> `reference-display0-render-resolution` note / `docs/2026-07-18-perf-3b-findings.md`).

---

## Step 4 — health check

One command runs the whole thing end to end and leaves the git tree clean (all outputs go
to the gitignored `.smoke/` scratch dir):

```bash
bash precompute/smoke.sh                     # pytest → 400-step train+export → Godot data gate
```

Prints `SMOKE OK (<n>s)` and exits 0, or names the failing stage and dumps the last 30 log
lines. On a fresh clone with no local clip it prints a **loud** `SMOKE SKIPPED` (a skipped
smoke is not a green one; set `SMOKE_REQUIRE_ASSET=1` to make the skip a hard failure).

Unit layer only (about 90 s; the `decompose` golden test needs CUDA and skips without it):

```bash
conda run -n splat-relight python -m pytest precompute/tests -q
```

### Disclosure — how the shipped hero assets were produced

The shipped hero assets (`pxl_144634`, `pxl_131945`) were decomposed from a **hand-cleaned**
`train_base_clean.ply` (SuperSplat cleanup, -42% / -50% gaussians), with
`--max-sign-opposition 0.35` (the 5% default gate trips at ~29-32% signed-normal opposition;
DECISIONS D7 accepts ~30% as a middle-distance property). Held-out PSNR, `pxl_144634`
(from `assets/built/pxl_144634/metrics_*.json`): **21.7 dB** trained (`train_base`),
**15.4 dB** cleaned-cloud baseline (`train_base_clean`), **17.3 dB** after `decompose`
(within the 1.5 dB drop budget of the cleaned baseline). `pxl_131945`: 25.2 / 15.9 / 18.8 dB.
`decompose` is gated against the cleaned baseline, not the 21.7 dB trained figure.

---

## Where to go next

- **Contract / schema** — `CLAUDE.md` + `precompute/core/schema.py`.
- **Environment recipe, hardware, every architecture decision** — `docs/decisions.md`.
- **Ranked open work** — `tasks/QUEUE.md`; walls needing a human call — `tasks/DECISIONS.md`.
- **Runtime shading math** (the Godot compute pass) — `CLAUDE.md` "Runtime shading" +
  `godot/relight/`.
