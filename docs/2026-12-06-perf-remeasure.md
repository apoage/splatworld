# T67 — carpet + hero perf re-measure on current main (G19)

Measured 2026-12-09 (file dated per task brief). Read-only measurement; harness extended
(`godot/relight/tools/carpet_perf.gd`, `perf_matrix.sh`, `make_perf_carpet.py`). Raw run lines are in the T67 task hand-back.
Revised after review R75 (T67-rework-1): the headline break point is now a range, the sort/raster split is withdrawn, and the harness
refuses to publish a number from a dead render path (see "Harness integrity"). **Measured numbers are unchanged**; only claims were corrected.
**Budget decisions should use `viewport GPU ms`, not wall ms:** wall frame-ms is host-sensitive at the light end (R75 saw wall 2.5–3.7 ms vs GPU 1.9 ms
for the same x4 cell on a loaded box).

## Environment
- RTX 3090 (sm_86), `DISPLAY=:0`, window forced + read back **1920×1080** (harness aborts on mismatch), **vsync off**, Godot 4.7-stable Forward+,
  GDGS v2.2.0 (July doc: v0.21.0), relight pass with transmission / env-SH / emission / point-light. Each cell = **3 separate process runs**, each a
  180-frame deterministic orbit after 30 warm-up frames; table reports median and min–max. GPU run through `orch-res run gpu --` (other jobs queue; the
  box was shared with unrelated CPU jobs).
- Assets: the July stride-14 budget variants (`perf_pxl*_s14.relightply`) + full hero `pxl_144634`.

## Commands
```
# one cell (PERF_CONFIG = raw|flat|envsh|trans|flash|all; PERF_RADIUS_MUL scales the orbit radius)
PERF_FPS_MIN=1 PERF_GPU_TIMING=1 PERF_CONFIG=all CARPET_PERF_REQUIRE_ASSET=1 \
  CARPET_JSON=res://gs_assets/perf_carpet_budget.instances.json DISPLAY=:0 \
  orch-res run gpu -- ~/godot/godot --path godot --script res://relight/tools/carpet_perf.gd
python3 godot/relight/tools/make_perf_carpet.py --count 36 --out $TMPDIR/t67/carpet_36.json   # scaling carpets
OUT=$TMPDIR/t67/matrix.txt T67_DIR=$TMPDIR/t67 godot/relight/tools/perf_matrix.sh              # whole matrix (66 runs)
```
`flat` = the July config (default). `flash` = one spot light following the camera (flashlight_perf parameters). `trans` = transmission on.
`envsh` = env-SH sidecar of pxl_144634 bound. `all` = envsh+trans+flash.

## Results (1920×1080, median of 3, ms/frame; fps = 1000/ms)
| set | config | splats | inst | median ms | min–max | fps | viewport GPU ms |
|---|---|---|---|---|---|---|---|
| hero | raw | 2,405,519 | 1 | 5.433 | 5.424–5.503 | 184 | 5.321 |
| hero | flat (July) | 2,405,519 | 1 | 5.592 | 5.572–5.594 | 179 | 5.489 |
| hero | envsh | 2,405,519 | 1 | 5.615 | 5.612–5.619 | 178 | 5.503 |
| hero | trans | 2,405,519 | 1 | 5.609 | 5.600–5.616 | 178 | 5.493 |
| hero | flash | 2,405,519 | 1 | 5.616 | 5.607–5.618 | 178 | 5.504 |
| hero | all | 2,405,519 | 1 | 5.609 | 5.594–5.628 | 178 | 5.499 |
| budget | raw | 1,452,203 | 9 | 3.519 | 3.506–3.590 | 284 | 3.398 |
| budget | flat (July) | 1,452,203 | 9 | 3.641 | 3.614–3.659 | 275 | 3.531 |
| budget | envsh | 1,452,203 | 9 | 3.697 | 3.623–3.744 | 270 | 3.578 |
| budget | trans | 1,452,203 | 9 | 3.663 | 3.660–3.666 | 273 | 3.549 |
| budget | flash | 1,452,203 | 9 | 3.626 | 3.622–3.659 | 276 | 3.511 |
| budget | all | 1,452,203 | 9 | 3.691 | 3.634–3.697 | 271 | 3.577 |

July: hero 180.6 fps (5.538 ms), budget 277.0 fps (3.611 ms). **Reproduced within 1%** (179 / 275) despite the GDGS and relight-pass changes.

## Scaling (budget variants, A/B checkerboard grid, camera auto-fit to the union AABB)
| instances | splats | flat ms (fps) | all ms (fps) |
|---|---|---|---|
| 4 (~0.5×) | 640,190 | 2.353 (425) | 2.356 (424) |
| 9 (1×) | 1,452,203 | 3.674 (272) | 3.744 (267) |
| 18 (2×) | 2,880,855 | 5.528 (181) | 5.751 (174) |
| 36 (4×) | 5,761,710 | 8.509 (118) | 8.524 (117) |

Camera-distance probe (budget carpet, flat, same 1.45M splats, orbit radius ×1/×2/×4): wall median 3.641 / 3.393 / 2.131 ms; viewport GPU
3.531 / 3.285 / ~1.9 ms (GPU provenance: x2 = T67 raw 3.285; x4 ≈ 1.9–2.0 = T67 1.97–1.99, R75 re-runs 1.90–1.95). The ×4 cell's three raw runs were 2.131, 2.110 and one run that **completed but with a 1706.6 ms average frame
(0.6 fps, GPU 32.3 ms average)** — an unexplained external stall, not a hang-and-kill. The reported 2.131 is the median of all three (incl. the
stall run); the median of the two normal runs is 2.1205. R75 could not reproduce the stall in three re-runs (rc 0, ~16 s wall each; wall 3.7/2.6/2.5 ms
on a loaded host vs GPU 1.9 ms). The harness now flags any single frame > 1000 ms (see "Harness integrity").

## Per-pass GPU timing
- `viewport_get_measured_render_time_gpu` works (column above): for the heavier cells on a quiet host GPU time ≈ 97% of wall frame time → **GPU-bound**.
  At the light end (x4 distance cell) wall time is host-sensitive (R75: wall up to 2x GPU on a loaded box), so use the GPU column for decisions.
- **Per-pass (sort / rasterize / relight) is NOT exposed.** RenderingDevice captured timestamps contain only Godot's own `vp_end` stamp; vendored GDGS
  emits no `capture_timestamp` calls and we may not edit `addons/gdgs`. Not measured directly.
- Substitute (differential): raw→flat = +0.16 ms hero, +0.12 ms budget (≈3%). **This is a LOWER bound on the relight pass cost, not the cost:**
  MODE_RAW still dispatches the relight compute pass (relight_pass.gd `run` has no mode check; the shader reads the material and writes the colour), so
  the delta is only the shading math. The pass's full dispatch+memory cost is inside the "raw" frame time and is not isolated here.
- Sort vs raster is **not** separated by these data (see Conclusion 3).

## Conclusions
Separation of **measured** (cells in the tables above) from **extrapolated** (anything beyond 5.76M splats / not a table cell) is explicit below.

1. **Nothing regressed (measured).** July figures reproduce; 60 fps @1080p holds at 4.0× the 1.45M budget carpet (36 inst., 5.76M splats, 118 fps,
   the largest measured point) and at the full 2.4M hero (179 fps, close view).
2. **New runtime features are ~free (measured).** Env-SH, transmission, one point light, or all together add ≤ 0.07 ms (≤ 2%) over flat on the
   budget/hero cells; inside the run-to-run spread for most cells. The exception is the 18-instance scaling row: all vs flat = +0.223 ms (+4%,
   5.508–5.894 spread). The relight-pass delta (raw→flat ≈ 3%) is only a lower bound on its cost (see timing section).
3. **Cost shape (measured, weakly explained).** Marginal cost 1× → 4× is ≈ 1.0–1.3 ms/Mpt (1.30 for 1×→2×, 1.035 for 2×→4×; 1.63 is the 0.44×→1× pair), decreasing as the auto-fit camera backs off.
   The camera-distance probe (same 1.45M splats, radius ×1/×2/×4: GPU 3.53 / 3.29 / ~1.9 ms) is **a single unexplained observation, not a
   raster/count split**: ×2 saves only 7% while ×4 saves ~41–44%, which a smooth coverage (~1/d²) law does not produce (that would predict ~75% of the
   raster term gone at ×2). It points to a threshold effect (frustum/tile behaviour), possibly with part of the ×4 residual being fixed 1080p overhead.
   GDGS sort keys are tile–Gaussian pairs, so the sort is coverage-dependent too. What the probe shows: at the ×4 camera the frame is ≤ ~2.1 ms
   (an UPPER bound on what is not distance-sensitive). One distance, 2–3 samples: it must **not** feed LOD thresholds. Per-pass costs are not measured.
4. **Where 60 fps breaks (EXTRAPOLATED, not measured): a range of roughly 7–14M visible splats**, depending on view distance and which points are fitted.
   Measured cells end at 5.76M (118 fps). Linear fits between adjacent measured pairs (flat, wall ms):
   | fit | slope ms/Mpt | break at 16.67 ms |
   |---|---|---|
   | 4→9 inst. (0.64M→1.45M) | 1.63 | ~9.4M |
   | 9→18 inst. | 1.30 | ~11.5M |
   | 18→36 inst. (far-ish auto-fit camera) | 1.035 (intercept 2.55 ms) | ~13.6M |
   | close-view hero, proportional (5.592 ms / 2.41M) | 2.3 | ~7.2M (≈8.6M with a 1.3 ms fixed intercept) |
   The slope falls with carpet size only because the auto-fit camera backs away as the carpet grows, so the upper end (13–14M) describes an
   ever-more-distant camera, **not** the demo's camera; 13M is the far-camera upper end and ~7M the close-up lower end. All of these extrapolate
   1.2–2.4× beyond the largest measured point. The old "~9× headroom" figure (13.6M / 1.45M) is withdrawn: **against the 1.45M budget the
   headroom is ~5× (close view) to ~9× (far camera), and only 4× (5.76M) is measured.**
5. **LOD/culling guidance (provisional, carry into T68):** (a) keep ≤ 1.5M visible as the green target; warn at ≥ 4M visible (interpolated, not a measured cell: ≈ 6.7 ms from the 18→36 fit,
   ≥ 100 fps at auto-fit distance); a hard cap of ≈ 8M is **inside** the 7–14M break range and has no margin at close-up views, so treat
   ~5–6M (the largest measured point) as the highest count with a measured 60 fps+ result; (b) count is the dominant measured lever (cull/decimate far
   instances first); the distance probe is too thin (see 3) to set a distance-LOD threshold, so measure LOD thresholds separately (a sweep of camera
   distance at fixed count with ≥ 5 points, PERF_RADIUS_MUL scales the whole-carpet auto-fit orbit radius, not the block radius); (c) relight-pass
   optimisation: its cost is not isolated, so "not worth optimising" is unproven; the measured shading-math delta alone is ~3%.

## Harness integrity (T67-rework-1, R75 MAJ-1; T67b liveness via dispatch counts)
On a real display `carpet_perf.gd` now verifies the render path after the timed window and otherwise prints `CARPET_PERF_INVALID …`,
`CARPET_PERF_RESULT FAIL` and exits 1 (no `CARPET_PERF` number is published): GDGS compositor `shader`/`pipeline` RIDs valid, relight pass actually dispatched in the timed window
(`RelightPass.dispatch_counts()` delta ≥ `ORBIT_FRAMES` × active states), viewport GPU ms ≥ 0.3 ms per million splats (cheapest real cell ≈ 1.3, broken run 0.05) and no frame > `PERF_MAX_FRAME_MS`
(default 1000). `perf_matrix.sh` keeps `ERROR`/`RESULT` lines, records every run's `rc`, applies a per-run `RUN_TIMEOUT` (default 300 s) and exits 1 /
writes `MATRIX_RESULT FAIL` on any failed run. Reproduction of R75's repro (shader import files removed → FAIL; restored → PASS) is in the T67-rework-1 hand-back.
**envsh/all cells:** the harness does not assert the env-SH is actually bound (a missing sidecar or `RELIGHT_NO_ENV_SH=1` silently falls back to flat);
the sidecar existed for these runs, but an `envsh` row alone does not prove it.

## Caveats
- Hero and scaling sets use different auto-fit camera distances; the scaling curve is not a pure per-splat law (conclusions 3–4).
- The scaling 1× row (3.674 ms) is not the budget-row carpet (3.641 ms): positions and variants match, yaws differ on 6 of 9 instances
  (generator `i = gz*w+gx` vs July `gx*3+gz`).
- The scale-4 carpet is 4 instances (0.44× splats), not exactly 0.5×; the generator lays out a ceil(√N) grid.
- One `budget-far ×4` run (run 1) completed with a 1706 ms average frame and 32 ms average GPU time — an unexplained, non-reproducible stall (R75: 3 re-runs
  normal). It is included in the x4 median as originally reported; with it excluded the median is 2.1205 ms.
- Variants are the July stride-14 proxies, not an authored fleet. 3 runs/cell; GPU shared via lease with other jobs but GPU-exclusive by `orch-res`.
- Stale July doc says GDGS v0.21.0; current vendored is v2.2.0 (`godot/addons/gdgs/VENDORED_COMMIT.txt`).
