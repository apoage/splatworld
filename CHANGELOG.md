# Changelog

All notable changes. Versions are bumped by the dark-factory release ritual
(implementer lane); this initial entry was seeded by the orchestrator.

## [Unreleased]

## [0.35.0] — 2026-12-29
Orchestrated hardening run, round 3: every slice merged to main since the 0.34.0 cut (T64, T63, T48, T70, T62,
T44, T71, T67, T44b, T67b, T73, T72, T74, T75; shas below, `git log ad7793d..1e85658`). Fail-closed gates, a
parallel `--all-assets` dispatcher, a perf re-measure on the real display and an SH-trim investigation. No GDGS
plugin diffs (`git diff ad7793d 1e85658 -- godot/addons` empty), no schema change (still `splat_relight_schema 2`),
no new Godot rendering features (opt-in parallel-dispatch flags on `run.py`: `--parallel`, `--gpu-idle-baseline`,
`--gpu-wait-s`, `--gpu-idle-mem-mb`, `--gpu-idle-util`; read-only `RelightPass.dispatch_counts()` counter for the
perf harness). Strict gate (all REQUIRE_* flags set): pytest 1059 passed, 0 skipped. The T58–T61 commits sit after
the 0.34.0 cut in git history but are already recorded in the [0.34.0] section below and are not repeated here.
Performance budget: `docs/2026-12-06-perf-remeasure.md`.

- **T64 `0bdf504`:** release-record truth + emission gate + baseline path. `clean_relight` output gate now refuses non-finite and negative `emission` (A5-08; before, NaN/-5 emission passed rc 0 despite the docstring); `decompose` reads its baseline metrics beside `--in` (where `refresh_baseline` and `train_base` write it, not beside `--out`) and refuses BEFORE optimizing when the baseline is missing (A5-11); the 0.34.0 "atomic publish for every PLY/metrics writer" claim reworded to what is true, pinned by an allow-list AST scan of plain `open(...,"w")` writers (A5-07); `relight_pass.gd` cite derived (A5-09). Review R71 PASS. Gates: `test_clean_relight.py`, `test_refresh_baseline.py`, `test_docs_truth.py`.
- **T63 `ecba563`** (A5-03/04/14/17; includes R70 rework): Godot input guards. `carpet_loader` refuses `pos`/`scale`/`yaw` that overflow or underflow float32 (checked after the float32 cast: `pos`/`scale` 1e39, 1e-50, cubed-scale det overflow; `yaw` 1e39 / -1e39 / 3.5e38 in both frames); `RelightPass.set_env_sh` falls back to flat ambient (env inactive, clearing any prior active env) when `SH_C0 * dc_luma <= ENV_DC_EPS` or NaN instead of amplifying by `1/ENV_DC_EPS` (1e8); `RelightPlyLoader` refuses duplicate property names, trailing bytes after declared data, NaN/Inf in any float column (reusing already-decoded locals), and adds a post-build sweep over built position/covariance/opacity floats refusing `"non-finite derived geometry (scale/rot/pos overflow)"` naming vertex + field (raw `scale_0` >= ~44.4 where `s²` overflows float32, zero quaternion, `x=3e38` in every row; net hero 1.4 M load +~9.6% vs 0.34.0: 4.82–4.96 s → 5.31–5.49 s, isolated sweep 243–250 ms; faster only than the unshipped T63 draft); `ScatterCore._is_protected_write` normalises `//`, `/./`, `x/../` before matching (symlinks documented as unresolved) and a `splat_studio_smoke` case pins the `save_doc` guard wiring on real writable dirs. The `[Unreleased]` docs pin accepts `- T<n>` / `- **T<n>` bullets + indented continuation lines only and refuses a ticket id that already leads a bullet in a released section. Reviews R70 FAIL, then R73 PASS (31/31 real files identical: 13 load, 18 refuse; `relight_smoke` stale-env cases added). New gate cases in `ply_loader_gate`, `relight_smoke`, `carpet_smoke`, `splat_studio_smoke`.
- **T48 `a66b547`:** `REQUIRE_*` strict session hook in `conftest.py` — any skip in setup, call, teardown or collection fails the session (rc 1; rc 5 kept when the entire run is only a module-level skip, still nonzero and named) when a `REQUIRE_*` flag is set; inert (byte-identical output) otherwise (A2-11). Review R74 PASS (strict 804 passed, 0 skipped at the time). Gate: `test_require_flags_session.py`.
- **T70 `df9d9e9`:** `read_asset_ply` refuses a `label` whose PLY type is not `uchar` and a partial emission triple (optional `strict_label_range` refusing labels above `max(schema.LABELS)`, default off), narrowing the gap with the Godot importer (A3-02); `.gitignore` also ignores the data dirs when they are symlinks, pinned by `test_repo_hygiene.py` (A2-04); `CLAUDE.md` perf target restated as 60 fps @ 1080p with as many visible splats as possible (owner decision, `docs/decisions.md`). Review R78 PASS (real assets read with identical hashes; no tracked file newly ignored).
- **T62 `6996750`:** `smoke.sh` and `run_gates.sh` now judge Godot output instead of trusting a shell exit — exit 0, no `SCRIPT ERROR` line, an anchored success marker and a timeout; the gate env is scrubbed; `smoke_test` forces a fresh import that fails closed and cannot poison the project cache; `relight_smoke` refuses non-finite, zero-quaternion and absurd-scale geometry (A5-01/02/12/15/16). Reviews R69 FAIL, R72 FAIL, then R80 PASS (12 `DEFAULT_ASSET` retypes all fail closed with a broken decoder; end-to-end `smoke.sh` printed `SMOKE OK`). Gates: `test_run_gates.py`, `test_smoke_judging.py`, `test_smoke_asset_load.py`.
- **T44 `61f2ad8`:** `run.py --all-assets --parallel` — one process per idle GPU, a fail-closed `nvidia-smi` probe before every assignment, every main guard applied before any child starts, SIGTERM/SIGINT deferred across the fork window and then every child process group killed and reaped (exit 143/130). The default sequential rotation is unchanged. Review R81 PASS (38/42 argv forms byte-identical to main, 3 identical except argparse usage listing new flags, 1 expected `--parallel` error; the signal window reproduced with real signals and closed). Gate: `test_run_parallel.py`.
- **T71 `3e2650e`:** SH-trim investigation (`docs/2026-12-06-sh-trim-investigation.md`, `godot/relight/tools/sh_trim_probe.py`): SH bands 1–3 never reach a pixel for relight assets; the full 240 B/splat layout edit list is written down (the canonical 48-float SH stride stays, the GPU 60-float pack changes). Doc and probe only — NO trim is implemented; vanilla-PLY consequences are an open owner decision (options G/S for the vanilla decision; R also analysed). Reviews R79 PASS, R83 FAIL (stale cites after T62), R85 PASS (80/80 cites verified, strict 914 passed / 0 skipped). Gate: `test_sh_trim_doc.py`.
- **T67 `7649312`:** perf re-measure on the real display (1080p, vsync off, RTX 3090), `docs/2026-12-06-perf-remeasure.md`. Measured up to 5.76M splats at 118 fps; the 60 fps break point is extrapolated, not measured, at roughly 7–14M visible splats depending on view distance; the July numbers reproduce within 1% (hero 179 vs 180.6 fps, budget 275 vs 277.0 fps). `carpet_perf.gd` now refuses a dead render path (`CARPET_PERF_INVALID`, rc 1; before, a dead path printed 584 fps PASS); `perf_matrix.sh` keeps errors/rc, a per-run timeout and `MATRIX_RESULT`. Review R84 PASS (real-display repro, healthy cells within 2.2% of the doc). Gate: `test_perf_remeasure_harness.py`.
- **T44b `3aa2096`:** `--parallel` follow-ups — stage children always get `CUDA_DEVICE_ORDER=PCI_BUS_ID` (the sequential path too: the one deliberate env change); SIGTERM/SIGINT kills every stage process group with a per-group SIGKILL fallback; the GPU-wait clock starts only after an all-busy probe; `--gpu-wait-s` rejects nan/inf/negative/0 and `--gpu-idle-*` reject nan/inf/negative (accept 0); new opt-in `--gpu-idle-baseline` for display GPUs (default stays fail-closed). Review R87 PASS (strict 942 passed / 0 skipped; the pgid-reuse race is narrowed, not eliminated).
- **T67b `b1a5440`:** perf harness follow-ups — public `RelightPass.dispatch_counts()` sampled over the timed window (the gate no longer reads private state); pure `judge_liveness` + headless `perf_liveness_gate.gd`; `perf_matrix.sh` fails any `SCRIPT ERROR` run, anchors the PASS sentinel and has no `/tmp` fallback; perf-doc numbers corrected (66 runs, 4M interpolated). Review R88 PASS (mid-window `clear_materials` fails closed, healthy cells within 1.1%, strict 964 passed / 0 skipped).
- **T73 `d04517a`:** `REQUIRE_*` strictness is snapshotted at `pytest_configure` (a test that unsets a flag can no longer disable strict mode), per-flag session tests; exact loader needles in `test_smoke_judging`; `relight_smoke` opacity message; stale 1.5M comments repointed to the perf doc. Review R90 PASS (strict rc 0, 977 passed / 0 skipped; `run_gates` PASS).
- **T72 `1f84b49`:** the quaternion guard is judged in float32 (same precision as normalisation) and shared by the writer, `export` and `vanilla_to_relight`; `read_decompose_ply` refuses a non-`uchar` label; the `AtomicPublish` dead Terminated path is collapsed and a single SIGTERM is honoured once. Review R89 PASS (valid inputs byte-identical on 8+ synthetic cases; float32 boundary matches 28 cases; real SIGTERM publish-window tests). Gate: `test_t72_guard_residue.py`.
- **T74 `9b5da78`:** review residue (R88/R90) — `perf_matrix.sh` exits 2 when `TMPDIR` is unset or empty; the perf doc cites `dispatch_counts()`; an explicit missing-Godot assertion; every subprocess pytest is bounded (AST pin); a collection-time `REQUIRE_*` mutation test; `sessionfinish` reads the config snapshot. Review R91 PASS (12/12 mutations RED; strict rc 0, 1034 passed / 0 skipped; `run_gates` PASS).
- **T75 `1e85658`:** R89 follow-ups — a pending SIGTERM is a single-use token taken atomically (release vs resend thread honours it exactly once); `write_decompose_ply` refuses degenerate quaternions; the decompose label dtype test is parametrised; the gate message says inf/NaN/0. Review R92 PASS (real SIGTERM publish window rc 143, prior output intact; race tests 5/5; strict rc 0, 1036 passed / 0 skipped).

### Changed
- `run.py` children always get `CUDA_DEVICE_ORDER=PCI_BUS_ID`, including the default sequential path (T44b); `--parallel` is opt-in and the sequential rotation is otherwise unchanged.
- Readers are stricter, narrowing the gap with the Godot importer: `read_asset_ply` and `read_decompose_ply` refuse a non-`uchar` label, `read_asset_ply` refuses a partial emission triple (T70, T72), and the decompose writer refuses degenerate quaternions (T75). Valid assets are byte-identical (R78, R89, R92).
- `decompose` resolves its baseline metrics beside `--in` and refuses before optimising when missing; `clean_relight` refuses non-finite/negative emission (T64, above).
- The Godot PLY loader and carpet loader refuse more malformed input (duplicate properties, trailing bytes, non-finite derived geometry, overflowing pos/scale/yaw; T63, above).

## [0.34.0] — 2026-12-05
Orchestrated hardening run, round 2: every merged slice since 0.33.0 (T18b–T58). Fail-closed
and docs-truth work; no GDGS plugin diffs, no schema change, no new runtime features. Strict gate
(all REQUIRE_* flags set): pytest 737 passed, 0 skipped.

- **T45 `bc79b4d`, T45b `683eb57`, T45c `0cd3992`, T45d `332d1cf`:** atomic publish for the writers routed through `ply_io` (`atomic_open` / `AtomicPublish`): `label`/`transmission`/`export`/`decompose` no longer truncate prior outputs on a failed write; stale-tmp reaper (dead pids only), single staging tmp, dir fsync; the `ingest_refused.json` marker and the `train_base`/`refresh_baseline` ply+metrics publishes use their own tmp+`os.replace`. NOT atomic (plain `open(...,"w")`): `metrics_ingest.json`, `metrics_clean.json` and the `train_base`/`refresh_baseline` refused jsons (correction: `docs/decisions.md` 2026-12-06 entry); SIGTERM guard (RLock, deadlock fix, redelivered/deferred SIGTERM no longer lost, exit 143 re-raised before the decompose refusal branch).
- **T46 `1a6932d`, T46b `62b853d`:** `decompose` gates cannot be disabled by NaN/Inf/bool flags (`finite_float`, baseline psnr guard, NaN-proof budget and sign gates, `min_domain_neighbors` NaN guard); `run.py` rejects bad flags before any stage.
- **T47 `3220ac4`, T53 `5f3a2a8`:** docs-truth rounds 2 and 3 — fresh-clip recipe, gate-matrix and `CLAUDE.md` for the ingest refusal marker and the `train_base` finite gate, derived Godot/decompose citations, comment overclaims fixed.
- **T49 `30c0c44`, T50 `be40290`:** Godot hygiene — non-vacuous `ply_loader_gate` needles, 0-vertex refusal, dead `has_label` removed, gate scratch files under `user://` PID-scoped and cleaned up, gate `.uid` files tracked.
- **T20 `d6aff30`, T55 `8a1cbc3`:** finite-geometry gates — `vanilla_to_relight` input gate, `write_standard_3dgs_ply` zero-norm/non-finite quaternion refusal, typed `train_base` numeric flags; `train_base` refuses non-finite xyz/scale/rot/opacity/sh and zero-norm quaternions before publishing (rc 3, refused json).
- **T18b `19fbd21`:** a refused `ingest` stops downstream — atomic `ingest_refused.json` marker, shared `guard_failures` re-judging metrics content (fail closed); `run.py --asset` refuses, `--all-assets` skips and lists; `train_base` entry check.
- **T23 `9ceeb69`:** `smoke.sh` build gate (stage 3b) loads the exported scratch `asset.vply` through the strict relight importer.
- **T51 `181dbe6`:** `run.py` works as a standalone script (repo root on `sys.path` before the in-process ingest refusal import).
- **T56 `814817d`:** `run.py` resolves `--out-root` and `--video` to absolute paths once (caller's cwd), so the lone-`export` overwrite guard and the stage children (cwd = repo root) inspect the same directory from any cwd; fixes a guard bypass from a foreign cwd (A4-01).
- **T57:** release hygiene — `gate-matrix.md` no longer cites the untracked `orch/` hand-back (T38 evidence table inlined), `precompute/CLAUDE.md` states modules run via `python -m precompute.stages.X` / `precompute.tools.X`; pinned by `test_docs_truth.py`.
- **T58:** review residue (tests/docs/help only) — `--all-assets` foreign-cwd child-argv test, true-reproducer vs pin test naming, whitespace-only `--out-root` rejected, orch-cite scan holes closed, full-entry ticket coverage, behaviour-derived `-m` sentence pin, exact `ModuleNotFoundError` text.
- **T59 `c15f792`:** `train_base` AST pin that the gated `geometry` is the very `_geo` dict the writer reads; every `train_base` refusal's `metrics_train_base_refused.json` gains `refused: true` + `refused_reason`.
- **T60:** `train_base` finite gate checks `sh0`/`shN` directly (the derived `sh` concat is gone: ~475 MB less peak RSS, zero-row arrays cannot hit a reshape error; reason now names `sh0`/`shN`); AST pin tightened (DictComp value, key/name pairs, writer kwarg→key map, single non-shadowed `_geo`).
- **T61:** `run.py` rejects `--asset` together with `--all-assets` (argparse rc 2; `--neutral` can no longer fan out to every asset) and any `--asset` that is not a bare name (absolute / `..` / separators; `assets/raw/<name>` still accepted); `ingest --workspace` relative paths resolve once against the caller's cwd; the docs/pipeline.md M1 recipe now builds into `--out-root .smoke/built` with overwriting the shipped hero as an explicit opt-in footnote (+ docs test: no `--neutral` on a real built asset without `--out-root`).

### Changed
- `--out-root` and `--video`: a relative path now resolves against the CALLER's cwd (T56). Before 0.34.0 the stage children resolved it against the repo root, so a relative path from outside the repo root meant a different directory. Stated in `run.py --help` and `docs/pipeline.md`.
- `--out-root` consisting only of whitespace is rejected like the empty string (T58).

## [0.33.0] — 2026-12-04
Orchestrated hardening run: every merged slice since 0.32.1 (T5–T38). Test-gate and fail-closed
work only; no GDGS plugin diffs, no schema change, no new runtime features. Strict gate (all
REQUIRE_* flags set): pytest 427 passed, 0 skipped; 6 Godot gates exit 0 with 0
`SCRIPT ERROR`. (0.32.1's "277 passed / 21 skipped" line above was true at that time and is left
as history; the 21 skips were the silently-skipped Blender tests, fixed by T5.)

- **T5 `6bfd9f9`:** Blender resolved via `SPLAT_BLENDER` → `PATH` → `/snap/bin/blender`; `REQUIRE_BLENDER=1` turns the silent skip into a failure.
- **T22 `9447349`:** `REQUIRE_CUDA=1` / `REQUIRE_GODOT=1` (+ `GODOT_BIN` resolver) likewise turn silent skips into failures.
- **T6 `b91b338`:** `export` refuses non-finite xyz/scale/rot, zero-norm quaternions and out-of-schema labels; `validate_ranges` rejects unknown keys.
- **T10 `ce164a8`:** zero-norm quaternion guard pinned with a raw-PLY test; stale `metrics_export_refused.json` dropped on a successful export.
- **T7 `1a06ace`:** transmission gates made non-vacuous (out-of-schema labels, n==0, independent `counts_consistent`); `--require-foliage` (default off). **T13 `9f1747a`:** `counts_consistent` pinned against the n-counted tautology; `match=` on exit tests.
- **T8 `b3a4225`:** type guards for env-sh `frame` and ply loader format; new `string_guard_gate.gd` (Logger-counted). **T11 `f8245af`:** env-sh coefficient cells type-guarded (bool/string/array/dict/null → flat ambient). **T12 `62c11f4`:** `splat_studio` doc-controlled `weight`/`point_count` type-guarded (dropped, never coerced). **T14 `8ede559`:** env-SH float32 overflow guard (cell bound, post-scale finite check, warning with path/index/bound).
- **T24 `14eb1e0` + T25 `3382be7`:** static scanner for unsupported GDScript format specifiers, using Godot 4.7's real `%` grammar over every string literal; two `%.3e` fixed in `relight_smoke`.
- **T15 `5b1ef01`, T18 `471c196`, T27 `b9945b4` (run.py):** see behaviour changes below.
- **T17 `ec4e0c5`, T26 `9d30d16`:** `train_base` gates BEFORE publishing; `main()` publish order pinned by an AST test; `.tmp` cleaned on write failure; FATAL mirrored to stderr.
- **T16 `28f12c6`:** `refresh_baseline` gates before publishing, `--min-psnr` floor, finite-floor and `n_gaussians` type guards.
- **T21 `22d7c00`:** ingest finalize-gate tests (zero registered, dense mismatch, non-finite reproj, reproj ≥ 2.0 px, low_registration warn-only).
- **T19b `183066e`, T30 `d31f097`, docs lane T29/T31 `21d43bb`:** CLAUDE.md files, README and `docs/pipeline.md` corrected to shipped behaviour (Godot 4.7, `.vply`, stage list from `STAGE_ORDER`, refusal contract); docs-truth tests.
- **T37 `a8cc2b6`:** the Godot PLY loader refuses wrong-typed float columns, a missing or non-`uchar` `label`, and partial `emission_*` columns; new `ply_loader_gate.gd`.
- **T36 `751dd33`:** `godot/relight/tools/run_gates.sh`, a one-command Godot gate runner. It exits nonzero on
  any gate exit != 0, a `SCRIPT ERROR` line, a formatting engine error, a missing success marker
  (`_RESULT PASS` / `] OK:`) or a timeout. Six default gates, including `ply_loader_gate`; knobs
  `GODOT_BIN`, `GATES`, `GATE_TIMEOUT`.
- **T34 `4d983ba` + T38 `50e8df2`:** `docs/gate-matrix.md` + `test_gate_matrix.py` — every `STAGE_ORDER` stage has a gate pinned by a named refusing test (AST-checked, test must call the stage); closure pins decompose frozen-albedo, label `min_classes`/`max_class_frac` alone, ingest main→finalize wiring.

**Behaviour changes users will notice**
- `run.py` rejects out-of-order or duplicate `--stages`, and `--steps` / `--fps` ≤ 0; fails on an empty `--all-assets`; clean errors for a missing raw dir / empty `--gpus` (`--stages` order/duplicate and empty `--all-assets`: T15 `5b1ef01`; `--steps`/`--fps` ≤ 0
  rejection: T18 `471c196`).
- `run.py` refuses a lone `export` over a decompose-built asset (marker `asset_env_sh.json`, or `decompose_mode: true` + `asset.vply`, or corrupt metrics with `asset.vply` present — fail closed); `--all-assets` lists every offender and runs nothing. `--neutral` lifts the refusal; the neutral `export` stage then removes the stale
  `asset_env_sh.json` (T18, T27).
- `train_base` and `refresh_baseline` gate before publishing; a refused run exits 3 with `*_refused.json` and leaves the previous ply + metrics byte-identical (T16, T17).
- `export` and `transmission` refuse inputs that previously passed silently (T6, T7).

## [0.32.1] — 2026-12-04
String()-constructor hazard hardening (T1) + gate-strength follow-up (T4, from review R1).

- **T1:** doc-controlled `String()` reads in `scatter_core.gd` / `splat_studio.gd` (ids, variants,
  tool, path) are now type-guarded and fail CLOSED (`open_doc` refuses the doc naming the field;
  `apply_ops`/`set_variants` skip the entry with a warning) instead of raising a SCRIPT ERROR.
- **T4:** `splat_studio_smoke::_check_string_ctor_guard` now counts script errors with an
  `OS.add_logger` Logger (0 allowed across the block), asserts the valid `set_variants` entry
  survives, drops the dead `reached` sentinel, and fixes a misplaced doc comment / stale
  "pytest stays 141" header. `_normalize_variants` uses `push_warning` (matches `_sf`).
  Negative controls: R1's M1 (pick_variant `String()`), M2 (normalize guard removed) and M3
  (open_doc type gate off) all turn the gate RED (exit 1); unmutated GREEN (exit 0).
- Gates: 4 Godot smokes PASS; pytest 277 passed / 21 skipped.

## [0.32.0] — 2026-08-14
Carpet-contract hardening RESIDUALS (`tasks/2026-07-27-carpet-contract-hardening.md`, queue
row #1). Four items, each with a mutation-provable gate; suite 281 → **298**; all five Godot
smokes PASS; build gate `SMOKE OK`. The adversarial panel (correctness + fail-closed +
regression + flow-verifier) returned no BLOCKER/MAJOR; its 2 MINORs (a `str({})` comment typo +
a Python↔Godot `str()` mirror gap) were fixed in one pass.

- **Item A — `carpet_loader.gd` `String()`→`str()` crash fix, hardened to a TYPE GUARD.**
  `String({})` raises a hard SCRIPT ERROR that aborted `load_carpet` with no diagnostic on a
  wrong-typed header (`"schema": {}`, `"frame": []`). All five doc-controlled sites
  (schema/frame/id/path/variant) now use `str()` AND refuse a present-but-non-string value BY
  TYPE. The type guard closes a second hole the fail-closed lens found: Python `str(True)`=
  `"True"` vs Godot `str(true)`=`"true"` (and `{}`/`null`) diverge, so `validate_doc` could
  accept a non-string id the loader refused — a green sidecar for an unloadable carpet. Both
  validators now reject non-string identity fields by type before coercing, keeping
  `validate_doc`'s "anything this accepts the loader accepts" claim true. Gates:
  `carpet_smoke::_test_wrong_typed_header` + `_test_wrong_typed_identity` (bool cases that
  str()-coerce to a matching id) + a structural text-gate.
- **Item 6 — realpath metrics-out gate.** `build_metrics` already reported
  `"out": os.path.realpath(out_path)` (shipped v0.31.0); this adds the missing test through a
  symlinked directory (asserts the resolved path, not the lexical `abspath` spelling).
- **Item 8 — `--allow-shortfall` opt-in.** A saturated scatter (shortfall > 10%) still
  hard-fails by default; with `--allow-shortfall` it is RECORDED in a new sidecar `shortfall`
  field and the carpet writes. CLI-only (the UI operator stays strict). The flag gates ONLY the
  shortfall problem — a doc broken for any other reason still fails.
- **Item 5 — Blender UI operator emits a `region` block.** Derived from the proxies' bounding
  box (min/max XY, `ground_y` = min Z), so operator and CLI output are interchangeable. The
  loader ignores `region` today (authoring metadata).

**Two process incidents, disclosed:** (1) a panel judge's in-tree mutation proof reverted
`carpet_loader.gd` mid-panel and wasn't restored (caught via the stop_gate's file-count drop
6→5; restored by hand; `git diff --stat` re-verified identical to the implementer). New
discipline: re-check tree integrity after every panel round; mutation proofs run on copies, not
the shared tree. (2) the fix-pass implementer hit an API usage limit mid-pass; the orchestrator
completed + verified the MINOR fix directly (the loader-side mutation proof IS the gate, by
construction). **Not done:** items 12/13 + notes 9/11 remain documented standing notes; D11 is
the owner's call. The same `String()`-on-doc hazard class exists in `scatter_core.gd` /
`splat_studio.gd` (item A was loader-scoped) — seeded as a future task.

## [0.31.0] — 2026-08-04
Carpet-contract hardening: the scoped run took items **1, 2, 3, 10** of
`tasks/2026-07-27-carpet-contract-hardening.md`. It needed **three fix cycles** — the first cut
shipped a BLOCKER and three MAJORs, and the adversarial panel refuted the headline claim of two of
the four items. Everything below is the post-fix state; the task file carries the corrections
inline, and the first-cut claims should not be read as history.

- **Item 10 — the export sidecar is named after the carpet: `metrics_carpet_export.json` →
  `<carpet-stem>.metrics.json`.** The fixed per-directory name meant two carpets in one directory
  shared one sidecar describing only the newest, and under concurrent export (A stalled inside its
  two-phase window, B completing in the stall) the directory ended up holding `ok:true
  instance_count=400` beside a carpet with 7 — both processes exiting 0, i.e. the two-phase
  guarantee held per-process but not per-directory. **Subsumes items 4 and 7.**
  - **The first cut was NOT the structural fix it claimed to be, and it deleted a shipped
    refusal.** Stripping either `.instances.json` *or* just the extension mapped
    `meadow.instances.json` and `meadow.json` (both legal `--out` names) onto ONE
    `meadow.metrics.json`, and it dropped `doc_target`'s refusal of `--out` onto a sidecar path —
    so an unrelated export's sidecar silently overwrote a real carpet at `*.metrics.json`, rc=0 /
    PASS, which v0.30.1 explicitly refused. Now: the derivation is **injective** (exact
    case-sensitive `.instances.json` tail → `<stem>.metrics.json`; every other legal `.json` →
    `<full-name>.metrics.json`, so `meadow.json` → `meadow.json.metrics.json`) **and**
    `.metrics.json` is a **RESERVED** `--out` suffix, refused on both the written and the resolved
    spelling. Derivation injective + namespace disjoint = the aliasing class is structural, not
    guarded. Gated by a 10-spelling injectivity test, the same-stem pairs, and the deleted
    anti-destruction rows restored as a refusal.
  - Still NOT fixed, and no longer claimed to be: a carpet a human hand-places at a
    `*.metrics.json` name is overwritable (the exporter can no longer create that precondition),
    and two concurrent exports of the *same* carpet stem still race.
- **Item 1 — Splat Studio fails closed on a document it would destroy.** `open_doc` used to accept
  a `frame:"blender_zup"` carpet, drop all its instances, adopt the Blender-frame `region`, and
  re-emit `{"frame":"godot","instances":[]}` over the author's real carpet.
  - **The first cut guarded the wrong predicate.** Keying on `frame` closed only the Blender
    spelling; a **godot-frame instances-only** carpet has a flawless header, and `open_doc`
    hardcoded `integrity: true` on its no-`studio` path. Reproduced on a real 9-instance
    `perf_carpet_budget.instances.json`: `load_from` true, 0 children, `save_to` re-emitting
    `instances: []`, and the author's **live session zeroed** (ops 2→0, children 5→0, materials
    5→0) before any save. The class is "anything `carpet_perf` writes or a human hand-authors".
  - **The second cut then OVER-refused.** Refusing on any `integrity == false` also rejected docs
    the studio itself authored whose saved `instances[]` had been hand-nudged — which replay
    correctly and rebuilt fine before — and would have hard-version-locked every saved studio doc
    the day `apply_ops` or the RNG changed. Its error message even printed `replayed 2, doc holds
    2` while claiming the instances would be dropped.
  - **Shipped predicate:** `open_doc` computes `integrity` honestly on every path and stays a
    reader; `load_from` refuses **only** when the replay is EMPTY while the saved `instances[]` is
    non-empty (the actual destroy), atomically — ops / variants / region / `_doc_path` / spawned
    carpet all survive. **Drift loads** (from the replay, as before the guard existed) and now
    `push_warning`s that the hand-edited `instances[]` will be replaced on the next save — HEAD
    lost that edit silently. A doc with no strokes and no instances also loads but logs that it
    clears the live session. Nothing is converted here: `carpet_loader.blender_to_godot_pos`
    remains the ONE Blender→Godot site, and such carpets stay fully usable through it.
    Pinned by a **two-sided** mutation proof — revert to the broad predicate and the drift row goes
    red; widen it and the destroy row goes red.
- **Item 2 — loader strictness, and the emitter mirror that was not actually mirrored.**
  `carpet_loader` refuses duplicate variant ids (previously last-write-wins, silently rendering the
  wrong variant's splats) and now requires `yaw`/`scale` explicitly instead of defaulting them;
  `instances: []` still loads and warns that it CLEARS the global material buffer. Every refusal is
  atomic (0 nodes parented, `RelightPass` untouched) and no producer-emitted or in-repo carpet
  regressed. **`carpet_export_core.validate_doc` was NOT symmetric with it** — it read `yaw`/`scale`
  with defaults, so an instance carrying neither returned no problems and the export wrote the
  carpet, flipped its sidecar GREEN and printed PASS for a doc the loader then REFUSED, falsifying
  that function's own "anything this accepts the loader accepts" docstring. Presence is now a
  `validate_doc` problem, mirroring the loader field for field.
- **Item 3 — `user://` fixture races, in three harnesses and in product code.** `carpet_perf.gd`'s
  four scratch paths are PID-suffixed and cleaned up. `splat_studio_smoke.gd` had **zero**
  per-process suffixing across ~14 paths while item 1's own proof byte-compared through a fixed
  `_ss_foreign_after.json` — a gate whose fixtures are machine-wide is not evidence. And
  `splat_studio.gd::_rebuild` (PRODUCT code) funnelled every rebuild through one machine-wide
  `user://splat_studio_autosave.json`: two concurrent studio sessions cross-loaded each other's
  carpets, and the harness was **~21% flaky**, with the spurious RED landing inside the very gates
  this work added. All PID-suffixed; the structural per-process gate now covers product code too.
  Verified 6/6 and 10/10 concurrent runs clean, zero contamination.
- Also: `metrics["out"]` reports the resolved path (item 6); several comments/docstrings that
  asserted things the code did not do were corrected — a false comment is a defect here, and this
  run produced four of them (two claiming provenance the code cannot know, one claiming structural
  impossibility, one claiming an authored `studio` block was sufficient for refusal).
- **Verification:** suite 262 → **281**; `carpet_smoke` / `splat_studio_smoke` / `carpet_perf` /
  `relight_smoke` / `smoke_test` all PASS; build gate `SMOKE OK`. Every gate mutation-proven. Four
  independent lenses ran (correctness / fail-closed / regression / end-to-end flow), three of them
  twice; the orchestrator re-verified the BLOCKER and both MAJOR predicates by hand rather than on
  report. **Out of scope, untouched:** items 5, 8, 12, 13, notes 9 & 11, and **D11** (owner's
  convention call). No GDGS, PLY-schema, or `relight.glsl` change.

## [0.30.1] — 2026-07-28
- **Fixes two MAJOR findings from a fifth, independent verification round** — the round that closed
  the one gap v0.30.0 shipped with (round 4 had been mutation-proven only by the agent that wrote it).
  Running that lens was worth it: it found a fail-open that v0.30.0's own phase reordering had made
  *worse*.
- **`carpet_export_core.doc_target`: refuse a carpet target that aliases the metrics sidecar.**
  v0.30.0's two-phase protocol (`ok:false` → carpet → flip `ok:true` last) never checked that the
  carpet and sidecar were different files. When they aliased, **phase 3 wrote the sidecar over the
  carpet it was supposed to certify**: the export exited 0 with `CARPET_EXPORT_RESULT PASS`, an
  `ok:true` sidecar, and **no carpet on disk** — destroying any carpet already at that path. This
  falsified the shipped invariant ("an `ok:true` sidecar implies the carpet beside it landed") and was
  strictly worse than the ordering it replaced (under metrics-then-carpet the carpet survived). It was
  reachable by a click, not just a typo: the operator's `filter_glob="*.json"` lists
  `metrics_carpet_export.json` next to the carpets. Guarded structurally in `doc_target` — the single
  vetting choke point, so `write_doc`, `export_instances` and the UI operator are all covered — and
  compared on **resolved** paths, which is what catches the third spelling (a symlinked *sidecar*
  pointing at a normally-named carpet, where `--out` looks entirely ordinary and a basename test sees
  nothing). Gated on all three spellings plus an over-refusal guard for the ordinary layout.
- **The concurrency gate: bypasses 3–6 closed (it has now been defeated and repaired four times).**
  Beyond the two below, an independent lens landed two more LIVE bypasses — each writing a machine-wide
  fixed name in the shared `user://` dir with the gate and `carpet_smoke` both green — and both are
  ordinary authoring slips, not evasion: (a) **`_pid` inside the literal**
  (`"user://carpet_smoke._pid.%s"`), where the token search ran over raw text so the string vouched for
  ITSELF; and (b) a **placeholder/arg mismatch** (`"user://carpet_smoke_%s" % [name, _pid]`), where
  Godot raises "not all arguments converted" and the result collapses to the literal
  `user://carpet_smoke_%s` — one shared filename for EVERY scratch path, worse than the original bug,
  and nothing gates on engine ERROR lines. Now: the PID token must appear with string BODIES BLANKED
  (so a literal cannot vouch for itself), the expression must actually format the integer PID with
  `%d`, `OS.get_user_data_dir()` is flagged (it reaches the same directory with no `user://` literal at
  all — also proven live), and the scan matches single-slash `user:/` so a split `"user:/" + "/…"`
  scheme is seen. All six known bypasses mutation-proven CAUGHT, real file green.
- **The concurrency gate's first two bypasses.** `test_carpet_smoke_user_paths_are_ALL_per_process`
  matched double-quoted strings only, and GDScript accepts single quotes — so an added
  `var fixed := 'user://carpet_smoke_shared_doc.json'` was invisible while `found >= 3` stayed
  satisfied by the legitimate per-PID literals. Proven live: the bypass wrote a machine-wide fixed
  name and the gate stayed green. Second hole: the checked expression ran to end-of-line, so a fixed
  literal passed whenever `_pid` appeared anywhere later on the same line. Now scans every occurrence
  of either quote style and bounds each expression at the `;` separator. Both bypasses mutation-proven
  CAUGHT, real file green. (This gate has now been defeated and repaired three times — it guards a
  machine-wide shared `user://` directory, so it is worth the paranoia.)
- **Docstring honesty — finished, in two passes.** The refuted "Blender's interpreter cannot import our
  numpy build" claim outlived its own correction in four places: `_core()` in the addon, the
  `test_carpet_export_core` module docstring (which also still called the extracted parser a "mirror"),
  a COMMENT in `carpet_export_core.py` restating it as fact 60 lines below the docstring that refutes
  it, and a stale "Metrics now go down first" reasoning comment. The first pass claimed completeness
  and was wrong; the lens grepped rather than spot-checked and found the remaining two. All four are
  now corrected — Blender 5.2 bundles numpy 2.3.4 and the import succeeds; the split buys one
  implementation plus a dependency-free Blender import surface, nothing more. The rationale gate now
  sweeps WHOLE FILES instead of only module docstrings, since docstring-only checking is exactly how
  the comment slipped through while the gate claimed drift was impossible.
- **Known, deliberately deferred:** the sidecar is one fixed name per DIRECTORY, so under *concurrent*
  same-directory export an `ok:true` sidecar can still sit beside a carpet it never described
  (reproduced deterministically: `instance_count=400` beside a 7-instance carpet, both processes
  exiting 0). The aliasing guard does not address this. Root fix = `<carpet-stem>.metrics.json`, now
  upgraded to **MAJOR** as item 10 of `tasks/2026-07-27-carpet-contract-hardening.md`. Single-process
  export — every path the gates and the owner currently use — is unaffected.
- Suite **260 → 262** passed (0 skipped). Five headless Godot gates + `smoke.sh` rc=0.

## [0.30.0] — 2026-07-27
- **M4 task 6 — Blender carpet-export addon (the SECONDARY carpet producer)**
  (`tasks/2026-07-27-m4-blender-carpet-export.md`; M/medium). New `blender/splat_carpet_export.py`
  scatters lightweight PROXIES in Blender and emits the EXISTING `instances.json` contract
  (`schema "splat_carpet 1"`, `frame:"blender_zup"`) — **Blender never loads heavy `.vply` splat
  data**, which is the whole "handles big splats" property. Two entry paths over one core: a
  `--background --python` headless CLI (what the gates drive) and addon operators + sidebar panel
  (what the owner clicks). The Godot Splat Studio (task 4) stays the WYSIWYG primary. No schema
  bump; GDGS, `relight.glsl`, `splat_studio.gd`, `scatter_core.gd` untouched.
- **`godot/relight/carpet_loader.gd`: the ONE Blender→Godot conversion.** `frame:"blender_zup"` was
  previously rejected outright ("task 6"); it is now converted at load, exactly once, by
  `M = [[-1,0,0],[0,0,1],[0,1,0]]` (`p_godot = (-x_b, z_b, y_b)`). Three constraints pin it: up→up
  (`+Z_b→+Y_g`), forward→forward (`−Y_b→−Z_g`), and `det = +1` — a proper rotation, mandatory because
  `relight.glsl` transforms normals with the rotation-only `mat3(model)`. Those force the third axis
  `+X_b→−X_g`. **Yaw sign is preserved (+1) as a derived result**, not an assumption:
  `M·R_z(t)·M⁻¹ = R_y(t)`, since conjugation by a proper rotation carries the axis and keeps the
  angle. Full derivation in that file's FRAME header block. `frame:"godot"` is **behaviourally
  identical to before** — proven by running the pre-change loader and the new one side by side over 9
  carpets, comparing all 12 basis+origin components at 1e-12 including every rejection/rollback path.
  The producer has no pre-convert option by design; a mirrored/rotated Blender carpet is a loader bug.
- **`precompute/core/ply_header.py` (new) — the ONE PLY header parser.** Extracted stdlib-only so the
  Blender lane and `ply_io` consume the SAME function (`ply_io._parse_header is
  ply_header.parse_header`), rather than mirroring a second PLY parser into `blender/` (an
  invariant-#2 breach, independently flagged by two reviewers). Behaviour-preserving: AST diff shows
  the body character-identical, plus sha256 parity over 10 real PLY/vply files, byte-identical write
  round-trips, and 13 adversarial headers all matching HEAD. `ply_io` still owns every PLY *vertex
  byte*. NB: the split does **not** rest on Blender being unable to import `ply_io` — Blender 5.2
  bundles numpy 2.3.4 and that import succeeds; the gain is one implementation plus a dependency-free,
  cheap Blender import surface (an earlier docstring claimed otherwise and was corrected).
- **Gates (all mutation-proven red→green).** Contract validity against the real `carpet_loader`;
  frame round-trip using an **externally computed** expected position — necessary because M is an
  involution, so unconverted and double-converted both land on the input; no-heavy-load proven
  empirically (an **8 GiB sparse `.vply`** exports at the same ~1.8 s / ~310 MB RSS / ~140 FS-input
  cost as a 4-vertex file ⇒ zero body bytes read); `carpet_smoke.gd` PASS.
- **Four verification rounds, because each round found real defects in the previous round's fixes.**
  Round 1 (correctness · regression · flow-verifier): the crux held, 4 MAJOR + 14 MINOR. Round 2
  (fail-closed · regression): 7/8 fixes confirmed, 2 new MAJOR **in the fix pass**. Round 3
  (fail-closed · flow-verifier): flow-verifier **clean — no BLOCKER, no MAJOR**; fail-closed found 2
  MAJOR. Round 4: final fixes. The defects that mattered:
  - the CLI **exited 0 on failure** (a `ValueError` escaped the caught tuple → traceback, exit 0, no
    FAIL sentinel, and a **stale carpet left presented as fresh** while any exit-code-checking wrapper
    recorded success — the project's own pytest gate does exactly that);
  - the read-only-SOURCE guard **failed open**, writing into a dir named `datasets/` from a relative
    `--out` (invariant #4); the first fix used `abspath` and still let a **symlink** through, so the
    guard now matches on both the lexical and the resolved path;
  - **write ordering was wrong in BOTH directions** — carpet-first stranded a stale `ok:true` sidecar,
    and metrics-first produced the same defect with operands swapped (a green sidecar for a carpet that
    never landed; reproduced by SIGKILL in the window and by an `RLIMIT_FSIZE` that admits the smaller
    green sidecar but rejects the larger red one). Resolved with a **two-phase sidecar**
    (`ok:false` → carpet → flip green last), so the only reachable inconsistency is a red sidecar over
    a good carpet, and the stated invariant is now exactly what is achieved;
  - **shear silently accepted**: `Matrix.decompose()` discards shear by construction, so a proxy under
    a non-uniformly scaled parent decomposed to a plausible uniform scale and a yaw **1.25° wrong**;
    only the raw 3×3 column dot products reveal it;
  - the emitter **accepted `.vply` files the loader rejects** (any `schema N`, missing properties,
    0-splat) — now validated against `schema.SUPPORTED_READ_VERSIONS` + `field_layout()`, mirroring the
    loader without being stricter (all 11 real relightable assets, all v1, still export);
  - **`--min-dist nan|-5` failed open** (`nan > 0.0` is False ⇒ the spacing grid was silently never
    built: 30 instances at 0.27 m spacing, `ok:true`), plus a code comment that misdescribed what
    catches what;
  - **two gates that proved nothing**: the concurrency test stayed GREEN when the fixture-naming fix
    was reverted (its regex missed a `%`-formatted path and the race is probabilistic) — replaced with
    a structural assertion over every `user://` literal; and a tautological sidecar test that accepted
    either outcome.
- Also: `_atomic_write_json` now catches `Exception` (a `TypeError` used to escape, leak its temp, and
  break `_try_write_metrics`'s documented "never raises"); the metrics sidecar records
  `seed`/`min_dist`/`yaw_range`/`scale_range` so a silently-degraded scatter leaves evidence;
  `allow_nan=False` on all JSON output (`--proxy-size nan` used to write literal `NaN`, which
  `JSON.parse_string`/jq reject, while reporting PASS); `--out` must end in `.json` (a typo'd
  `--out …/pxl_144634.vply` used to destroy a ~108 MB asset); a >10% scatter shortfall fails the
  export; leaked temp files are gitignored; and test fixtures are per-process on both the Godot and
  pytest sides (concurrent suite runs used to kill each other — reproduced at an 11 s offset).
- **`CLAUDE.md` / `precompute/CLAUDE.md` reconciled in the same commit:** §Coordinate systems now
  documents **two** conversion sites (COLMAP→Godot for splat data in `export`; Blender→Godot for
  instance TRS in `carpet_loader`) instead of asserting one, and `ply_io` is described as owning PLY
  *vertex bytes* with `ply_header` owning the header.
- Suite **163 → 260** passed (0 skipped). Five headless Godot gates rc=0; `smoke.sh` rc=0.

## [0.29.1] — 2026-07-26
- **Doc-drift sweep — CLAUDE.md contract summaries brought in line with schema v2 + `4=opaque`**
  (`tasks/recurring-quality-pass.md`, doc-drift lens; S/low — docs only, no code/test delta).
  The human-read contract summaries had lagged two shipped changes: v0.28.0 (`label` enum gained
  `4=opaque`) and v0.29.0 (schema v2 emission channel + 48→64 B material stride). Every corrected
  claim was verified against the code source of truth by an independent correctness judge.
- **`CLAUDE.md` (root):** schema table gains the `emission_r/g/b` row (additive unlit radiance,
  lower-bounded 0 / upper UNBOUNDED, zero for all current assets — matches `schema.py`
  `MATERIAL_FIELDS`/`FIELD_RANGES`); `label` row now reads `…3=bark 4=opaque` (matches
  `schema.py` `LABELS`); PLY header-comment reference `splat_relight_schema 1` → `2` (matches
  `SCHEMA_VERSION`); runtime-shading pseudocode appends `color += emission  # v2: unlit additive,
  0 today` (matches `relight.glsl:241`, applied after the direct+back+ambient sum, RAW-mode-safe).
- **`godot/CLAUDE.md`:** relight material buffer corrected `48 B` → `64 B/splat, schema v2` with
  emission as the 4th vec4 (matches `relight_pass.gd:165` `pc * 64` stride assert); the 3rd vec4
  relabeled `world-pos` → `object-space-centered-pos` (world position is reconstructed per-instance
  from the model matrix — which is precisely why the buffer is shareable per unique resource;
  judge-caught pre-existing mislabel on the same line); compute-pass input prose now lists
  `emission`. No pipeline/render behavior change — `smoke.sh` not required (docs only).

## [0.29.0] — 2026-07-26
- **SCHEMA v2 — per-Gaussian `emission` channel (format provisioning)**
  (`tasks/2026-07-25-schema-v2-emission.md`; M/medium-high — owner-authorized schema change
  2026-07-25). Provisions the material format so a future data-labeling / group-assignment
  path can populate `trans` AND `emission` without format churn. **Nothing populates emission
  yet** (export writes zeros); with emission=0 the render is **byte-for-byte identical** to
  v0.28.0. Honors the contract invariant: `SCHEMA_VERSION` bump + exporter + Godot importer +
  shader all in **one commit**; all PLY byte I/O stays in `core/ply_io.py`.
- **`schema.py`:** `SCHEMA_VERSION` **1 → 2** (`HEADER_COMMENT` → `splat_relight_schema 2`);
  `emission_r/g/b` (f32) appended to `MATERIAL_FIELDS` **after `trans`** (purely additive).
  `FIELD_RANGES` `emission_*` = `(0.0, None)` — lower-bounded 0, **upper UNBOUNDED**
  (finite/NaN/negative caught by `validate_ranges`; radiance may exceed 1, never clamped).
  `SUPPORTED_READ_VERSIONS = {1, 2}`.
- **`core/ply_io.py`:** `write_asset_ply` always writes v2 (emission columns; caller-omitted →
  zeros). `read_asset_ply` **back-compatible** — v1 files (or header `splat_relight_schema 1`)
  load with `emission = zeros(N,3)`; v2 reads the columns; unknown versions HARD-REJECT
  (mirrors the optional-column pattern already used for the decompose `label` column).
  `AssetGaussians` gains `emission`. A v1→v2 diff is purely additive: every non-emission column
  is byte-identical (verified on real `pxl_131945` / `pxl_144634` assets).
- **`stages/export.py`:** threads `emission=zeros`; emission range added to `metrics_export.json`
  with a finite/NaN/≥0 gate that raises `SystemExit` on bad emission (no asset written).
  `tools/clean_relight.py` carries emission through the keep-mask subset.
- **Godot importer + runtime:** `relight_ply_loader.gd` parses the emission columns (default 0,
  accepts BOTH v1 and v2 `.vply`); the per-splat material buffer grows **48 → 64 B** (4th vec4 =
  emission; `pos_label` stays at byte 32, so the flashlight world-pos transform + pos-slot gate
  are untouched). `MATERIAL_BYTES = 64` across `relight_smoke.gd` / `carpet_smoke.gd` /
  `splat_studio_smoke.gd`; sign/flashlight gate material builders grown to 16 floats. Layout
  documented in `docs/2026-07-26-handoff-schema-v2-emission-v0.29.0.md` (planner folds into
  `docs/decisions.md`).
- **`relight.glsl`:** unlit additive `color += m.emission.rgb;` **after** the direct+back+ambient
  sum, NOT multiplied by light/normal/ambient. RAW/viz modes `return` before it (no leak).
  emission=0 ⇒ `x + 0.0 == x` (byte-identical).
- **Gates:** `relight_smoke.gd` asserts emission present/finite/≥0/=0-on-v1 (`quit(1)` on fail).
  NEW `precompute/tests/test_schema_v2_emission.py` (8 tests: v2 round-trip incl. values >1,
  v1 back-compat, additive byte-compat, range fail-close, shader source-scan no-op guard).
  Suite **163 passed** (155 baseline + 8). Independently panel-verified (correctness + regression
  + fail-closed judges + flow-verifier) — no BLOCKER/MAJOR.

## [0.28.0] — 2026-07-24
- **`label` stage — per-Gaussian material classifier (heuristic v1)**
  (`tasks/2026-07-24-label-material-classifier.md`; M/medium risk — new pipeline stage +
  `run.py` STAGE_ORDER + `export`/`transmission` wiring). CLAUDE.md pipeline **stage 4**.
  Unblocks a demoable M3: before this, `export` blanketed ONE constant label (default
  2=leaf) over every Gaussian, so `transmission` painted the whole asset uniform
  `trans=0.5` — pot/bark/ground wrongly translucent. **NOT a schema change** — the new
  `4=opaque` label id is an enum VALUE only; bytes, field list, and the
  `splat_relight_schema 1` header comment are unchanged, `SCHEMA_VERSION` stays 1.
- **NEW `precompute/stages/label.py`.** Reads the post-`decompose` asset
  (`decompose.vply`, COLMAP frame — world-up is `-Y`, overridable via `--up-axis`) and
  classifies each Gaussian by height band (robust percentile split, scale-invariant) +
  albedo color (green-dominant → grass/leaf; low-green/structural → bark/ground;
  terracotta/red-dominant + compact → the opaque bucket). Rewrites **only** the label
  column in place with the fail-closed pre-write pattern (a bad flag / degenerate result
  never clobbers a good `decompose.vply`), and writes `metrics_label.json` with a
  distribution gate (≥2 classes, no single class ≥95%). Thresholds are CLI flags.
- **Schema `LABELS` += `4: "opaque"`** — the hard-surface bucket for pottery/rock/clay,
  materials with effectively no translucency (`trans` pinned to 0 by transmission).
  `LABEL_IDS` derives automatically.
- **`export` stops blanketing.** In from-decompose mode it now PRESERVES the per-Gaussian
  label column read from `decompose.vply` (`metrics.label_source == "decompose"`); the
  `--label` constant remains the fallback ONLY for the neutral (non-decompose) M1 path
  (`label_source == "flag"`). The label array is sliced by the floater-prune keep-mask so
  it stays index-aligned with geometry.
- **`core/ply_io.py`** — `write_decompose_ply` / `read_decompose_ply` gained an OPTIONAL
  `label` u8 column (appended last). Pre-label decompose output stays **byte-identical**
  when no label is passed; the column is read back only when physically present. All PLY
  byte I/O stays in `ply_io.py` (invariant).
- **`transmission`** — `_OPAQUE_LABELS` extended to include `"opaque"`, so the
  defense-in-depth gate explicitly asserts the pot stays `trans==0`.
- **`run.py`** — `STAGE_ORDER` = `[ingest, train_base, decompose, label, export,
  transmission]` (label BEFORE export). `with_decompose` now also fires when `label` is in
  the run, so the realistic re-run `--stages label,export,transmission` (decompose already
  done) correctly drives export from `decompose.vply` instead of silently re-blanketing.
  New `--label-up-axis` passthrough.
- **Cross-language co-update (CLAUDE.md invariant #2):** widened the Godot data gate
  `godot/relight/tools/relight_smoke.gd` label bound from `>3` to `>4` in the same change
  as the new label id, and corrected the `schema.py` comment (the Godot smoke gate DOES
  validate the label value, so the two sides must move together).
- **Gates (all non-vacuous):** NEW `precompute/tests/test_label.py` (6 tests) — golden
  synthetic 3-region scene (fails if the classifier blankets one label or labels the pot
  proxy as leaf/grass), distribution non-degeneracy (proven-firing), and the end-to-end
  pot-must-not-glow consequence (opaque/ground → `trans==0`, leaf/grass → `>0`). Suite
  **155 passed** (149 + 6). **Known limitation (planner note):** the distribution gate is
  weak on real assets (percentile-rank manufactures ≥2 height bands); the golden-synthetic
  test is the load-bearing gate. SAM-mask projection is v2 (ask-first, not added).

## [0.27.0] — 2026-07-23
- **`.vply` extension unify + SuperSplat cleanup round-trip** (`tasks/2026-07-23-vply-cleanup-roundtrip.md`;
  M/medium risk — touches `core/schema.py`, `run.py`, `stages/decompose.py`/`export.py`, the Godot
  load path, and adds two `precompute/tools/` scripts). Enables the SuperSplat cleanup round-trip
  (cleaned `train_base_clean.ply` staged for both heroes) and disambiguates our extended splat
  from vanilla `.ply`. **NOT a schema change** — bytes + the `splat_relight_schema 1` header
  comment stay byte-identical, `SCHEMA_VERSION` unchanged (still 1), GDGS untouched.
- **(A) `.vply` extension.** New source-of-truth constant `schema.ASSET_EXT = "vply"`. The two
  non-vanilla pipeline outputs renamed for uniformity — `assets/built/<name>/asset.ply` →
  `asset.vply` and `decompose.ply` → `decompose.vply` (both carry non-standard fields, so neither
  wears `.ply`); every `run.py` stage arg (decompose `--out`, export `--out`/`--from-decompose`,
  transmission `--in`/`--out`) rewired. **`train_base.ply` stays `.ply`** — it is genuine standard
  3DGS. Godot: every `.relightply` string across the 15 `godot/relight/**/*.gd` files → `.vply`
  (loader, `relight_controller.ASSET_PATH`, `relight_env_sh` sidecar derivation, `carpet_loader`,
  `splat_studio`, all render/smoke/perf tools + their `user://` fixtures). The `<stem>_env_sh.json`
  sidecar rule is unchanged and resolves off the new stem. `.gitignore` now covers
  `godot/gs_assets/*.vply`.
- **(B) baseline-refresh helper.** New `precompute/tools/refresh_baseline.py` recomputes a
  trustworthy `metrics_<stem>.json` for a SuperSplat-cleaned cloud — recounts `n_gaussians` from
  the cleaned ply and re-renders the held-out set through the same gsplat/PSNR path `train_base`
  uses. `decompose` now derives its baseline-metrics path from the `--in` stem
  (`baseline_metrics_path()`): `train_base.ply` → `metrics_train_base.json` (unchanged),
  `train_base_clean.ply` → `metrics_train_base_clean.json`. The 48k-clobber guard
  (`read_verified_baseline_psnr`) is **untouched and still fail-closed** on a count mismatch.
- **(C) downgrade tool.** New `precompute/tools/relight_to_vanilla.py` — inverse of
  `vanilla_to_relight.py`: extended `.vply` → standard 3DGS `.ply` (`sh0 = rgb2sh(albedo)`, the
  exact inverse of the export DC; higher SH `f_rest` = zeros; material/normal/label dropped, per
  docstring). Coordinate handling is EXPLICIT (`--coord`, default `none`; `--coord colmap` applies
  the inverse `diag(1,-1,-1)` flip to re-enter the COLMAP frame).
- **Gates (each non-vacuous, mutation-reasoned):** byte-identity (`.vply` bytes == `.ply` bytes for
  the same asset); a repo check asserting **zero** `.relightply` refs under `godot/relight/`;
  refreshed-baseline count = cleaned count (not the original) + fault-injection that the guard still
  FATALs on a wrong count; round-trip geometry/`sh0` preserved and the coord flip fires only on
  `--coord colmap`.
- **Verification (medium tier, independent):** correctness + regression judges + flow-verifier —
  no BLOCKER/MAJOR (4 non-blocking MINOR flagged to the planner). pytest **149 passed** (141 + 8
  new). Real `relight_smoke.gd` against a `.vply` asset = PASS, exit 0 (env-SH sidecar stem
  derivation confirmed for the new extension). GPU `smoke.sh` intentionally not run (filename/routing
  rename + standalone tools; no trained-output behavior change). Planner follow-ups: `docs/pipeline.md`
  Step-3 mirror commands + owner re-mirrors heroes as `gs_assets/*.vply`, then the GPU re-decompose.
- **Pipeline guide + core docstrings** (`tasks/2026-07-12-docs-guide.md`; filler-class, S/low
  risk). The repo had records (decisions.md, task banners, CLAUDE.md invariants) but no *guide* —
  a fresh reader could not go clip → asset → Godot without reverse-engineering `run.py`.
- **NEW `docs/pipeline.md`** — the start-to-finish walkthrough: pick/record a clip (steady, texture
  anchor, the motion-blur SKIP lesson) → run the precompute stages (`run.py`, per-stage
  input/output + the `metrics_*.json` gate each must pass, the knobs that matter) → mirror into
  `godot/gs_assets/` and open in Godot (data gate, interactive viewer, render tools) → `smoke.sh`
  health check. Links, does not duplicate: env recipe stays in `decisions.md`, schema in
  `CLAUDE.md`/`schema.py`. Acceptance: a reader following only this file reproduces M1 on
  `pxl_144634`; every command copy-paste runnable from repo root.
- **README `## Docs` section** — pointers to `pipeline.md` / `decisions.md` / `CLAUDE.md` and the
  read-order (`CLAUDE.md` → `pipeline.md` → `decisions.md`).
- **`precompute/core/gaussmath.py`** module docstring brought current — now accurately describes
  both quaternion↔rotation-matrix directions (`quat_to_rotmat` vectorized over leading dims;
  `rotmat_to_quat` single 3×3) and the full set of downstream consumers. Other core docstrings
  (`schema.py`, `ply_io.py`, `colmap_io.py`, `run.py`) verified current — left untouched.
- **Verification**: independent correctness judge caught + confirmed-fixed a BLOCKER (the guide's
  data-gate command used `smoke_test.gd`, the vanilla-`.ply` M0 gate, which cannot load a
  `.relightply` → switched to `relight_smoke.gd`) and a MAJOR (mirrored decompose's *pre-flip*
  `env_sh.json`, which the Godot reader silently refuses → switched to export's *post-flip*
  `asset_env_sh.json`), plus 2 MINOR. Flow-verifier confirmed every command block runnable. Docs
  only + one docstring comment — no pipeline behavior change; pytest 141 passed, the corrected
  `relight_smoke.gd` gate run headless → PASS (exit 0). No BLOCKER/MAJOR outstanding.

## [0.25.2] — 2026-07-22
- **Splat Studio hygiene batch — follow-ups #2 + #3 + #4 + the `%g` latent**
  (`tasks/2026-07-19-splat-studio-hygiene.md`; the three factory-gateable MINORs from the v0.25.0
  verify panel, batched). Alt-model eval #3 run.
- **#2 nudge/delete op-key alias** (`scatter_core.gd`): new `_op_target_id(op)` helper — `id` is the
  canonical key, `target` is accepted as an alias on read, wired into both `_apply_nudge` and
  `_apply_delete`. A hand-authored op following the (old) task-doc `"target"` example now resolves
  identically instead of silently no-opping. `id` wins when both present; a missing/non-numeric key
  still degrades to a no-op, never a SCRIPT ERROR. The `center`+`radius` disc-delete branch is
  untouched. Task-doc example corrected to canonical `"id"` (with a `target`-also-accepted note).
- **#3 `resync_materials` queue-free guard** (`carpet_loader.gd`): the tree walk now skips
  `n.is_queued_for_deletion()` nodes so a `queue_free()`'d `GaussianSplatNode`'s resource never
  enters the ordered unique material set. Not hit today (the shipped `_rebuild` frees synchronously),
  but a future deferred Nudge/Delete doing `queue_free(); resync_materials()` in one frame would
  otherwise mis-shade for ≥1 frame. `load_carpet` and the resync happy-path stay byte-identical.
- **#4 test/log hygiene** (`splat_studio_smoke.gd`): (a) OK prints now gate on a per-check
  `n0 := problems.size()` snapshot (not the global array / a bare `else`), so a human never sees both
  a check's "…OK" and its "FAIL:" in one run + added the missing `return` in `_check_undo`; (b) the
  ~25 `!is_inside_tree()` error lines are gone — the aux `GaussianSceneRegistry` now registers nodes
  only after an awaited in-tree frame (`_check_resync` became a coroutine); (c) new middle-variant
  erase coverage ([A,B,C]→[A,C]) asserting ordered uniques == tree order with prior si.y unshifted;
  (d) the failure-branch `%g` (unsupported by GDScript `String %`) → `%.4f`.
- **New non-vacuous smoke checks**: `_check_op_key_alias` (#2 — fails if `target` isn't honored) and
  `_check_resync_queued_free` (#3 — fails if the queued node leaks into the ordered set); both proven
  red→green by mutation.
- **No regression**: `load_carpet` byte-identical; resync happy-path (add-existing/add-new/erase-last)
  unchanged; `scatter_core` determinism + stroke-replay + paint-poisson green; `fill_region` and
  `min_dist==0`/single-dab paint byte-identical. Medium-tier panel (correctness + regression +
  flow-verifier), no BLOCKER/MAJOR; pytest 141 passed; all four Godot smokes PASS.

## [0.25.1] — 2026-07-19
- **Splat Studio follow-up #1 — Paint cross-dab Poisson spacing + gate gap closed**
  (`tasks/2026-07-19-paint-cross-dab-spacing.md`; borderline-MAJOR residual from the v0.25.0
  verify panel). `ScatterCore.apply_ops`'s paint branch now threads ONE `SpatialHash` across all
  dabs of a stroke (when `min_dist > 0`) via a new optional `shared_grid` param on `sample_disc`,
  so `min_dist` rejection holds across overlapping dabs — the 4a-a contract ("SpatialHash reused
  by fill, paint, and pick") now actually holds. Verified repro (`radius=1.0, path=[[0,0],[0.2,0]],
  count=30, min_dist=0.4, seed=3`): 28 violating pairs → **0** (32→19 instances placed; cross-dab
  rejection culls overlaps, as intended). rng draw order unchanged → stroke replay byte-identical.
- **Gate gap closed**: new `_check_paint_poisson` in `splat_studio_smoke.gd` runs the multi-dab
  repro through `apply_ops` and asserts every accepted pair across the whole stroke ≥ min_dist
  (plus stroke-replay byte-identity). Red on pre-fix code (28 pairs, closest gap²=0.0002 vs
  md²=0.1600), green after — the fill-only `_check_poisson` blind spot that let v0.25.0 ship the
  bug is covered.
- **No regression** (17-case old-vs-new byte-equality matrix, judge-verified): `fill_region`,
  `min_dist==0`/absent paint, single-dab paint, mixed op lists, and hostile `min_dist` forms all
  byte-identical; only multi-dab `min_dist>0` paint changes (the fix). Note: saved docs containing
  multi-dab `min_dist>0` strokes will trip `open_doc`'s integrity replay on load — the tripwire
  working as designed, not a defect.
- Kimi K3 alt-model eval #2 run; medium-tier panel (correctness + regression + flow-verifier),
  no BLOCKER/MAJOR; pytest 141 passed; all four Godot smokes PASS.

## [0.25.0] — 2026-07-19
- **M4 task 4 — Splat Studio (the in-viewer carpet-authoring tool)** (`tasks/2026-07-18-splat-studio.md`).
  Godot-only; no PLY schema change; GDGS untouched; `load_carpet` byte-identical. Builds the
  authoring surface on the M4 spine (v0.23.0) + ratified contract (D8) + measured ≤1.5M budget
  (task 3b, 277 fps). DoD split honored: **4a placement CORE + op model + loader resync +
  headless gate** is the factory-gated job; **4b interactive tool belt** is wired (Fill/Stamp)
  with Paint-drag/Nudge/ghosts/UndoRedo left as an owner-attended follow-up slice.
- **`godot/relight/scatter_core.gd`** (new, `@tool`, UI-free): the placement toolkit + the
  deterministic op expander. `make_rng` is the ONLY randomness source; `apply_ops(ops, master_seed)`
  expands an ordered op list (fill/paint/stamp/nudge/delete) to the flat `instances[]` the loader
  consumes, replayable byte-identically (each stroke's seed = `hash(master_seed, stroke_index)`,
  each instance id = `hash(stroke_seed, per_stroke_index)` — stable across deletes). Poisson-disk
  `fill_region` + disc `sample_disc` (capped attempts, `n_placed` on saturation, never loop);
  `pick` (ray-nearest for nudge/delete). `build_doc`/`save_doc`/`open_doc` round-trip a doc with an
  embedded `studio` block (rides the loader's unknown-key tolerance — **no schema bump**); `open_doc`
  integrity-replays `studio.strokes` and byte-compares the saved `instances[]`. `budget` = Σ
  point_count over instances, flagging configs over `BUDGET_GREEN` (1.5M).
- **`godot/relight/carpet_loader.gd`** (additive, `load_carpet` byte-identical): `static func
  resync_materials(carpet_parent) -> bool` — the incremental material re-bind that kills the
  per-stroke teardown hitch. Walks the parent's children in tree order, collects first-seen unique
  resources (mirroring the registry's `si.y` order), re-calls `set_materials_multi`; skips the call
  entirely when the unique set+order is unchanged (per-parent cache); always clears on empty;
  fail-closed on a bad resource (returns false, no cache write). D9-respecting (single-carpet only).
- **`godot/relight/splat_studio.gd`** (new, `@tool`): the 4b tool belt. Self-contained `Node` that
  builds its own panel in `_ready()` (constructs headless — the ONLY UI gate) on the viewer idiom;
  Fill + Stamp wired via `commit_*`; `commit_paint`/`commit_nudge` functional through the op model.
- **Hostile-input hardening** (two fix cycles driven by the high-tier panel): `save_doc` refuses
  read-only SOURCE roots (`datasets`/`assets/raw`/`photoscan`, matched as a path SEGMENT so
  bare-relative `datasets/x.json` is caught without false-positiving on `my_datasets`) and `_rebuild`
  writes only to a scratch `user://splat_studio_autosave.json` (never `_doc_path` — so
  load-from-protected + commit can't clobber source data, invariant #4); `_num`/`_int`/`_vec3`/
  `_range2`/`_weight` guards make `open_doc`/`apply_ops`/`pick_variant` degrade to
  `{ok:false}`/skipped-op on malformed JSON (including non-Dict `variants[]` entries) instead of a
  SCRIPT ERROR; `commit_*` reject NaN/Inf; `_normalize_variants` guards a missing `path`, drops
  duplicate ids, and skips the multi-million-splat load under `@tool`; `_rebuild` returns its
  success (so `load_from` can't report success on an unloadable doc); `budget` is NaN- and
  negative-safe (clamps each contribution ≥0, no `int(NaN)` INT_MIN).
- **`godot/relight/tools/splat_studio_smoke.gd`** (new, the headless gate): 18 checks — the 12 DoD
  (determinism, stroke-replay, Poisson, region+TRS, weighting, budget, round-trip, resync, undo,
  contract-tolerance, 4b-constructs, no-clash) + 6 hostile-shape regression checks encoding each
  fix (protected-path incl. bare-relative, hostile-JSON incl. non-Dict variants, finite-reject,
  variant-guards + load_from-unloadable, resync-edges, budget-nan + negative).
  Prints `SPLAT_STUDIO_RESULT PASS/FAIL`, nonzero exit on failure; distinct `user://splat_studio_*`
  scratch + `SPLAT_STUDIO_RESULT` sentinel (no clash with the carpet harnesses).
- **Verification**: high-tier panel across two fix cycles — security (BLOCKER + 3 MAJOR + 3 MINOR,
  all probe-confirmed), regression (clean; `load_carpet` byte-identical +102 −0; flagged the
  empty-resync clear bug), flow-verifier (all 12 claims + 4 artifact invariants independently
  VERIFIED), plus correctness + fail-closed RE-VERIFICATION of the fixes (caught a residual
  `pick_variant` non-Dict MAJOR + 4 MINORs). Every BLOCKER/MAJOR is now fixed and gate-locked.
  Gate 18/18 PASS; `carpet_smoke` PASS; `carpet_perf` PASS; `pytest precompute/tests` 141.

## [0.24.1] — 2026-07-18
- **`carpet_perf.gd` resolution verification (planner hotfix, out-of-band from the factory).**
  The 3a harness printed a HARDCODED `res=1920x1080` and only did `root.size = 1920x1080`, which
  on a real multi-monitor display leaves the OS window at Godot's 1152×648 default (window !=
  viewport) and can drop a too-wide window onto a smaller secondary — so the first task-3b run
  measured at an unknown, non-1080p resolution. Fix: on a real display the harness now (a) places
  the window on a screen that fits the target (auto, or `CARPET_PERF_SCREEN=<i>`), (b) forces
  `DisplayServer.window_set_size(1920×1080)` + pins `content_scale_factor=1` so window == viewport,
  (c) reads the TRUE size back and treats any mismatch as a STRUCTURE failure (`CARPET_PERF_RESULT
  FAIL`, exit 1) rather than reporting a resolution it never checked; the startup line now prints
  the real `res=WxH`. **Headless path byte-identical** (dummy renderer keeps the target verbatim,
  gate SKIPPED). Enabled the verified task-3b result — `docs/2026-07-18-perf-3b-findings.md`.

## [0.24.0] — 2026-07-18
- **M4 task 3a — `carpet_perf.gd` frame-time HARNESS** (`tasks/2026-07-18-m4-carpet-authoring.md`).
  Godot-side only; no PLY schema change; GDGS untouched. Builds the perf measurement tool; the real
  ≥60 fps @1080p measurement is task 3b, a SCHEDULED GPU one-shot on `DISPLAY=:0` (NOT a factory gate).
- **`godot/relight/tools/carpet_perf.gd`** (new): loads a carpet via the shipped
  `CarpetLoader.load_carpet`, drives a FIXED DETERMINISTIC camera orbit (union-AABB bounding sphere,
  one revolution as the timed window), and prints a machine-readable
  `CARPET_PERF count=<Σ point_count> frame-ms=<mean> fps=<derived>` line. Carpet resolution:
  `CARPET_JSON` env (3b points this at the real decimated fleet) → else a 3×3 hero grid when both
  heroes are present → else a tiny synthetic 3×3 grid that runs anywhere. `CARPET_PERF_SYNTHETIC=1`
  forces the light synthetic path; `CARPET_PERF_REQUIRE_ASSET=1` fails closed when no real carpet exists.
- **Headless is honest about the dummy renderer**: `--headless` does not rasterize, so its frame time
  is meaningless. The harness marks it `HEADLESS — frame time not authoritative` and NEVER fabricates
  or gates on it. The `CARPET_PERF_RESULT PASS/FAIL` sentinel is driven by a STRUCTURE self-check ONLY
  (load ok · ≥1 instance · ≥1 variant · `node_variant` parity · Σ count > 0 · exact 9 for self-authored
  carpets); the `PERF_FPS_MIN` (default 60) assert-scaffold enforces the budget and exits nonzero ONLY
  on a real display (`DisplayServer.get_name() != "headless"`). A real-display perf miss drives the exit
  code alone — the sentinel stays structure-only so 3b can distinguish "harness worked" from "perf passed".
- **Verification**: medium panel (correctness / regression / flow-verifier), all green; 1 borderline
  MINOR (sentinel/perf conflation on a real display) found + fixed + re-verified. Additive-only (suite
  141 passed; sibling `carpet_smoke.gd` still PASS; no shared `user://` fixture collision).

## [0.23.0] — 2026-07-18
- **M4 task 1 — THE SPINE: multi-variant carpet instancing** (`tasks/2026-07-18-m4-carpet-authoring.md`).
  De-risks the one fragile coupling all three M4 design proposals flagged. Godot-side only; GDGS
  untouched; no PLY schema change.
- **`RelightPass.set_materials_multi(resources) -> bool`** (`godot/relight/relight_pass.gd`, additive):
  concatenates each unique resource's `attr_data_byte` in array (= registry first-seen) order and sets
  `_material_count = Σ point_count`. Fail-closed: aborts without mutating any static state on a
  null / non-`RelightGaussianResource` element or an `attr_data_byte`/`point_count` size mismatch.
  Byte-identical to `set_materials` for a single-element array (single-asset path unchanged).
- **`godot/relight/carpet_loader.gd`** (new): `CarpetLoader.load_carpet(json_path, parent)` instances a
  hand-written `instances.json` (schema `splat_carpet 1`, frame `godot`) into GaussianSplatNodes that
  SHARE Gaussian data by resource-object identity (one VRAM upload per unique variant, cached by path),
  registering concatenated per-variant materials so the shader's `materials[si.y]` resolves to the
  correct variant. TRS-only (pos + Y-yaw + uniform scale), transform set AFTER `add_child` (D3).
  **All-or-nothing**: a full validation pass (variant resolve, lazy resource load, `pos`/`yaw`/`scale`
  numeric-type + finiteness checks via a shared `_as_number` guard) runs before any `add_child` or
  RelightPass mutation — any bad instance returns `{ok:false}` having changed nothing.
- **The coupling — verified**: material-concat order MUST equal GDGS's registry first-seen (node
  add_child) order or splats past the first variant silently mis-shade. Flow-verified on the hard cases
  the happy-path smoke can't isolate — first-instance-references-later-declared-variant (`[B,A]`),
  interleaved reuse, declared-but-unused variant (excluded, offsets unshifted), and two ids sharing one
  path (deduped) — by decoding each node's albedo out of the concatenated buffer at its `si.y`.
- **Verification**: 4-lens panel (correctness / regression / fail-closed / flow-verifier) + 2 fix→verify
  cycles. Fixed a non-atomic-partial-spawn BLOCKER and pos/yaw/scale input-validation gaps found by the
  fail-closed lens. Headless gate `godot/relight/tools/carpet_smoke.gd` (synthetic coupling + atomicity/
  wrong-type failure gates + the real 2.4M/2.0M hero happy-path); `relight_smoke.gd` regression PASS;
  pytest 141 passed. Remaining M4 slices (Splat Studio, cleanup-select mode, Blender addon, perf) OPEN.

## [0.22.0] — 2026-07-18
- **M4 task 2 — `precompute/tools/clean_relight.py`** (`tasks/2026-07-18-m4-carpet-authoring.md`):
  new CLI tool that reads one extended `.relightply` asset, applies removal filters, and writes a
  smaller cleaned asset + `metrics_clean.json`. Doubles as the variant-minting decimator that turns
  a 2.4M hero into a carpet-block variant (verified: 2.08M → 1.07M in one pass). Precompute-side
  only; nothing under `godot/` touched; no PLY schema change.
- **Filters** (all combine by logical AND on one keep mask): floater prune (reuses
  `stages.export.floater_prune_mask` verbatim — opacity/scale-std/isolation-std), AABB crop
  (keep-inside) / exclude (drop-inside) with per-axis unbounded components, label keep/drop
  whitelist/blacklist, and an explicit `--keep-index` selection (JSON array or newline ints) that
  INTERSECTS the rest — the feed for the later Godot cleanup mode (task 5).
- **Fail-closed**: a range/NaN/non-unit-normal/out-of-schema-label/out-of-range-index violation, or
  a zero-splat result without `--allow-empty`, exits nonzero and writes NOTHING (no-clobber of any
  pre-existing `--out`); every gate runs before `write_asset_ply`. All PLY bytes go through
  `core/ply_io.py`; `--in`/`--out` are required with no source-pointing defaults.
- **Verification**: adversarial panel green (correctness + regression + flow-verifier); flow-verifier
  exercised 6 filter cases with independently-computed keep-counts + a real 2.08M-asset decimation.
  Golden tests `precompute/tests/test_clean_relight.py` (20); full suite 141 passed.

## [0.21.0] — 2026-07-18
- **GDGS fullscreen/zoom tile-dropout FIXED** (`tasks/2026-07-18-gdgs-tile-dropout.md`;
  root-cause `docs/2026-07-18-gdgs-tile-dropout-report.md`). At fullscreen/4K the rasterizer
  dropped rectangular 16px-tile-aligned holes to background. Cause: GDGS sizes the radix-sort
  tile-gaussian **pair** buffers by splat count only (`point_count*10`), but the pair count is
  resolution/zoom-dependent → the unchecked `atomicAdd` allocator wrote out of bounds
  (silently discarded under `robustBufferAccess`) → those tiles read `num_splats=0` and
  rendered `final_alpha=0`. Our relight pass was exonerated (per-splat, resolution-independent).
- **Vendored GDGS diff — 3 coordinated edits (logged; re-apply on any re-vendor):**
  (1) `runtime/render/gaussian_gpu_state_cache.gd` — sort-pair budget now scales by
  `maxf(1.0, tile_grid_area / REFERENCE_TILE_COUNT=3600)` (1280×720 grid), floored to the
  original budget below the reference grid; stored in `RenderState.sort_capacity_per_half`.
  (2) `runtime/render/gaussian_renderer.gd` — the radix ping-pong half-stride now uses
  `sort_capacity_per_half` (load-bearing: must match (1) or the sort reads the wrong half →
  scrambled depth); trailing uniform slot carries the capacity. (3)
  `shaders/compute/gsplat_projection.glsl` — Uniforms pad → `int sort_capacity` + a safety-net
  clamp after the atomicAdd so any residual overflow is a clean tile drop, not an OOB write.
- **Empirical proof (DoD)** on the real 3090 (`relight/tools/render_probe.gd` extended to read
  back `sort_buffer_size` + count interior 16px holes): repro over the old capacity dropped
  ~750–800 tiles; post-fix same demand fits under capacity (≥3.3× headroom at the overflowing
  resolutions) → 0 holes. Reverting the 3 files reintroduces the holes (causal proof).
  Controlled re-validation at 1280×720 (demo render resolution) + deep zoom: max ratio 0.68
  (~1.5× headroom), 0 holes — the "zoomed in" symptom is covered at demo resolution.
  Worst-case VRAM ~8.6 GB (1.5M splats × 4K × 4 cached states), fine on the 24 GB 3090.
  `smoke_test.gd` PASS; `pytest precompute/tests` 120 passed. Full detail +
  `docs/decisions.md` paste-ready diff record: `docs/2026-07-18-gdgs-tile-dropout-validation.md`.
- Upstream report/PR to `ReconWorldLab/godot-gaussian-splatting` remains owner-gated (external).

## [0.20.0] — 2026-07-18
- **MILESTONE M3 (transmission — code): backlit grass/leaf glow stage + runtime A/B**
  (`tasks/2026-07-17-m3-transmission.md`). Gate opened by M2✓ + D5✓ + D7 DECIDED (keep
  signed, which un-breaks the `dot(−N,L)` backlit term). Ships the code deliverable; hero
  re-export on real data and the owner a-vs-b eyeball are the orchestrator/owner acceptance
  steps that follow.
- **New `precompute/stages/transmission.py`** — v1 CONSTANT-PER-LABEL `trans` (CLAUDE.md
  stage 5 accepts this; the thin-leaf backlit-residual estimate is a deliberately-deferred
  stretch). leaf(2)/grass(1) → configurable `--trans-leaf`/`--trans-grass` (default 0.5);
  bark(3)/ground(0) and any out-of-schema label stay exactly 0. Operates on the built
  extended `asset.ply` post-export (trans is a scalar, no coordinate conversion → frame-safe);
  reads/writes PLY bytes ONLY via `core.ply_io`. No schema change (`trans` already exists).
- **`metrics_transmission.json` with a non-vacuous fail-if-broken metric** (invariant #7):
  besides per-label counts / range / NaN and the opaque-label guard, a POSITIVE
  landed-assignment gate asserts that each requested constant > 0 with ≥1 Gaussian of that
  label actually landed (`trans_min == trans_max == expected`, exact f32) — the guard that
  fires on real (uniformly-leaf) pipeline data where the bark/ground==0 check is vacuous.
  Plus total-consistency accounting (`n_other_label`, `counts_consistent`). All gates
  fail-closed (`raise SystemExit`) pre-write → a broken run never clobbers a prior good asset.
- **`run.py`**: `transmission` wired into `STAGE_ORDER` after `export`; `--trans-leaf` /
  `--trans-grass` passthrough. NOTE: `--stages all` now appends transmission, so an
  end-to-end rebuild produces transmissive (leaf trans=0.5) assets — `metrics_export.json`
  (trans=0) is superseded by `metrics_transmission.json` afterward.
- **Runtime backlit A/B** (`godot/relight/relight.glsl`, `relight_pass.gd`,
  `tools/orbit_viewer.gd`): backlit term factored into `back_lobe(N,L,V,trans,wrap_power,
  trans_mode)` used at BOTH the sun and flashlight-loop sites. `trans_mode` on binding-5
  `meta.w` (was free; push constant untouched): **mode 0 TRANS_WRAP** = shipped
  `trans*pow(max(dot(−N,L),0)*0.5+0.5,wrap_power)`, **byte-identical** default; **mode 1
  TRANS_PHASE** = Frostbite view–light phase `trans*pow(clamp(dot(V,−normalize(L+0.3·N)),0,1),
  wrap_power)` (sign-robust, view-driven — does not inherit the D7 ~30% wrong-sign noise).
  Viewer key **T** cycles the formula (+ "trans lobe" dropdown); default mode 0. GDGS untouched.
- Suite: 120 passed (118 prior + 2 new, incl. a negative-proof test that fails if the
  landed-assignment gate is removed).

## [0.19.1] — 2026-07-17
- **quality-pass slice 4: GDGS −180°Z neutralization in the demo/gif render tools**
  (`recurring-quality-pass.md`). `render_orbit.gd` and `render_sparkle.gd` now set
  `gs.transform = Transform3D.IDENTITY` after `add_child`, mirroring the already-proven
  `render_matrix.gd:210` pattern, so GDGS's conditional −180°Z node correction (meant for
  raw y-down 3DGS plys) does NOT fire on our already-Godot-convention `.relightply` grounded
  heroes (D3 rule; the correction previously flipped grounded assets upside down).
  Deliberately left untouched: `render_probe.gd` (vanilla cactus ply — needs the correction),
  `relight_render_gate.gd` (aggregate-luma gate, orientation-invariant, green), `render_foliage.gd`
  (vanilla plys). Verified on the real GPU: render_orbit RELIGHT_ORBIT_RESULT PASS + 48
  non-empty frames, render_sparkle 24 frames exit 0, render_matrix regression green
  (sphere_consistency + raw_invariance), pytest 114. **Unblocks slice-5 demo/gif regen** on
  grounded assets (still owner-eyeball-gated for right-side-up correctness).

## [0.19.0] — 2026-07-17
- **sign-agnostic-prototype: D7 shading experiment behind a live `sign_mode` toggle
  (`tasks/2026-07-17-sign-agnostic-prototype.md`).** Runtime-only, additive, default OFF —
  produces the owner A/B eyeball evidence for the OPEN D7 decision; does NOT decide D7.
- **`sign_mode` uniform in the relight pass** (`godot/relight/relight.glsl`,
  `relight_pass.gd`) with a `direct_lobe()` helper both the sun and flashlight direct terms
  route through. Modes match `docs/d7-synthesis-2026-07-17.md` §4:
  - **0 signed** — `max(dot(N,L),0)`, the shipped v0.18.0 path, **byte-identical** when off.
  - **1 sign-free WRAP** — `clamp((abs(dot(N,L))+w)/(1+w),0,1)/(1+w)`, w≈0.4 (abs first;
    NOT half-Lambert, NOT plain abs). Live-tweakable via `,`/`.` while in mode 1.
  - **2 flip-toward-camera** — `N' = dot(N,V)>=0 ? N : -N` then signed; V = splat→camera
    from the camera world pos added to the binding-5 UBO (208→224 B; push constant untouched).
  - **3 confidence-blend — SKIPPED**: per-splat covariance scales aren't in any buffer the
    pass binds, and extending the material buffer for a prototype is forbidden by the Gate.
- **Viewer key `N`** cycles modes live with a HUD label (`godot/relight/tools/orbit_viewer.gd`).
- **Analytic sign gate** (`relight_sign_gate.gd`): closed-form per-mode check on a synthetic
  ±Z splat cluster; each formula proven by fault injection (drop abs / drop flip → gate FAILs),
  plus a raw-invariance check (raw output invariant to `sign_mode`). Per-mode perf probe
  (`relight_sign_perf.gd`): signed 7.95 / wrap 7.76 / flip 7.75 ms @ 2.4M splats, 1080p (~free).
- Verified on the real GPU (DISPLAY=:0, 3090): SIGN_GATE + RELIGHT_RENDER + FLASH_GATE +
  RELIGHT_SMOKE PASS; pytest 114 passed. **Remainder: owner A/B eyeball in sun-only mode D on
  both heroes = the D7 decision evidence** (do patch shadows die in mode 1/2? any mode-2 orbit
  silhouette pop or ground/bark direction degrade?).

## [0.18.0] — 2026-07-17
- **grazing-normal-resolver: D6 hybrid sign resolver + two gate-defect fixes
  (`tasks/2026-07-16-grazing-normal-resolver.md`).** Ships the resolver INFRASTRUCTURE and the
  bugfixes; the real-data efficacy target is **REFUTED** (see below) — assets UNCHANGED (fail-closed).
- **Hybrid sign resolver (cue a + cue b), replacing the k_cam nearest-camera vote as the default
  decompose sign pass** (`core/normals.py`: `visibility_weighted_reference`, `voxel_sign_field`,
  `resolve_normal_signs`; wired into `decompose.py` at init + post-solve). Cue (a): orient each
  Gaussian toward its MOST-face-on view (`d_peak`, the peak visibility witness), confident only when
  the face-on-emphasised aggregate `ref` corroborates it — a crowd of one-sided grazing views can no
  longer drag the sign to the wrong hemisphere (the confidently-wrong-domain failure). Cue (b):
  coarse-voxel majority sign field for the low-confidence residual (no MST/BFS, O(N)). CLI knobs:
  `--sign-vis-min-face`, `--sign-vis-min-coherence`, `--sign-voxel-mult`, `--sign-voxel-passes`.
  Falls back to the v0.16.0 `make_normals_sign_consistent` path when per-view projection data is absent.
- **EFFICACY REFUTED on real foliage.** Re-decompose of pxl_144634 (2.4M splats): 8-NN opposition
  **30.03%** / adaptive **37.65%** at default balance; **29.13% / 37.81%** voxel-dominant
  (`--sign-vis-min-coherence 0.9`). The ~30% floor is **balance-invariant** and matches the pre-fix
  v0.16.0 camera-hemisphere result — visibility-witness orientations are high-confidence but
  neighbor-inconsistent on real grazing normals, and neither camera- nor voxel-dominant balance
  resolves the front/back ambiguity. The <5% gate correctly REFUSED (fail-closed); hero assets left
  untouched. **D6 reopened as D7** for the next approach (or an accept-the-look decision). M3 stays gated.
- **Gate defect #1 — fail-open exit (FIXED):** a FATAL sign/PSNR-gate refusal now exits a NONZERO
  integer (`GATE_REFUSED_EXIT=3`; any string/0/None code normalized), so automation (`run.py`) cannot
  read a refusal as success. The FATAL reason is mirrored to stderr as well as stdout.
- **Gate defect #2 — metrics clobber (FIXED):** the tracked `metrics_decompose.json` describes the
  SHIPPED artifacts, so a refused run now writes `metrics_decompose_refused.json` (gitignored) and
  leaves the tracked file byte-identical; the tracked file is written only after all gates pass, and a
  stale refused file is unlinked on the next success. Both defects proven fail-closed in production by
  the two real re-decompose runs (both refused, exit 3, no clobber).
- Tests: `test_resolver_orients_by_peak_witness_not_aggregate` (genuine aggregate-vs-witness trap that
  fault-injects), refused-run nonzero-exit + no-clobber tests. Suite 107 → 114.

## [0.17.0] — 2026-07-16
- **flashlight-orb: aggressive local lighting (point/spot) + engine-lit reference orb
  (`tasks/2026-07-15-flashlight-orb.md`). First change to the relight shading contract since M2a.**
  Owner request (post-D5 eyeball): "more aggressive lighting options like flashlight, and a reference
  orb." Strategically this is the Moon-Stone-demo point-light prerequisite (fireballs) pulled forward
  as a viewer feature — same shading math, one camera-attached local light.
- **Per-splat world position (the task's premise was wrong — corrected):** the pass had NO world
  position available (it binds only the screen-space culled buffer + material/instance buffers). Added
  per-Gaussian OBJECT-SPACE position to OUR material GPU buffer (grown 2→3 vec4, 32→48 B; new
  `pos_label` slot, xyz = centered object-space position, filled from the already-parsed loader
  positions) and transform it to world in the shader with the SAME `instance_model_matrices[si.x]`
  already used for the normal. NOT a PLY schema change — `.relightply` already stores x/y/z; this is a
  runtime GPU-buffer layout addition only (no `SCHEMA_VERSION` bump; ply_io.py untouched).
- **Shader (`relight.glsl`):** additive point/spot term after the RAW early-return —
  `L = normalize(flash_pos - pos_ws)`, inverse-square × smooth range window, `smoothstep` spot cone —
  reusing the same albedo/normal/trans as the directional term. Light params live in a NEW binding-5
  storage buffer (`ivec4 meta` + fixed `FlashLight[4]` array, N=1 now); the push constant stays exactly
  48 B / 3 vec4. Layout documented as the N=2–4 fireball extension point (adding lights is a CPU-setter
  change only — no shader/descriptor churn).
- **Viewer (`orbit_viewer.gd`):** `F` toggles a camera-attached flashlight (warm white, tight cone),
  `O` toggles a gray Lambert reference orb (engine-lit by the same DirectionalLight3D) + a real
  `SpotLight3D` mirroring the flashlight so the orb stays honest in flashlight mode; HUD shows
  `flash=`/`orb=`. Shared `orb_placement()` helper (reused by the sphere_consistency check).
- **Gates:** new `relight_flashlight_gate.gd` (synthetic closed-form analytic gate for the point-light
  term) + two always-on tail phases in `relight_render_gate.gd` (RAW-with-flashlight no-leak;
  relit-with-flashlight adds-light); `flashlight_perf.gd` frame-time probe. Raw-mode invariance provably
  holds with the flashlight ON.
- **Gate hardened fail-closed (verification cycle):** the analytic gate was initially fail-OPEN on the
  range/falloff term (its only splat sat at range_win≈0.98, hiding a dropped range clamp under
  tolerance). Fixed with a non-trivial-range phase (range_win≈0.31) + a dedicated out-of-range→0 hard
  discriminator; re-verified by fault injection (`falloff = inv_sq;` now FAILS with a 10× tolerance
  margin). Also clamped the cone `smoothstep` to avoid a NaN when inner==outer (the fireball extension
  path) and bumped SETTLE to 40 to kill cold-cache false-fails.
- **Frame-time baseline (Moon-Stone fireball budget):** flashlight on/off delta is within noise at
  2.4M splats / 1080p (~8 ms/frame; GDGS sort/rasterize dominates one extra local light) —
  `docs/validation-flashlight-orb-2026-07-16.md`.
- **Verified (never self-reviewed):** high-tier panel (correctness + fail-closed + regression +
  security/invariants + flow-verifier), then a dedicated fail-closed re-verify after fix cycle 1.
  render_matrix 10/10; suite 107; world-position correctness confirmed spatially (lit blob tracks the
  light). No GDGS edits, no schema bump, push constant unchanged.

## [0.16.0] — 2026-07-16
- **normal-sign-consistency: sign-consistency infrastructure + fail-closed multi-scale domain gate
  (`tasks/2026-07-15-normal-sign-consistency.md`). Ships the SUBSTRATE, not a proven patch-shadow fix.**
  Owner report (viewer, sun-only): patchy fake shadows on foliage, "splats not synchronized in angle."
  Audit: 28.5–29.2% of 8-NN neighbor normal pairs sign-opposed in decompose output; sign-naive
  `smooth_normals_knn` coalesced them into ~0.1-unit random-signed DOMAINS (the patch shadows).
- **Root cause:** `shortest_axis_normals` init used an arbitrary per-Gaussian eigenvector sign and never
  oriented to the dominant camera hemisphere (contradicting the CLAUDE.md gotcha); stage-1's per-view
  depth-normal targets don't enforce a global sign.
- **Change:** orient init + post-solve normals to the camera hemisphere (`make_normals_sign_consistent`,
  default-on); `smooth_normals_knn` is now SIGN-AWARE (flip each neighbor to self before averaging — no
  longer byte-identical to the old gaussian_twinkle preview); tripwire folded to sign-independent
  `folded_coherence`; new multi-scale sign metrics (`signed_opposition_frac` at 8-NN + a PER-POINT
  ADAPTIVE domain radius = 4× each point's own 8-NN spacing) with a coverage-fraction floor; a
  fail-closed gate raises before any artifact write when opposition ≥5%, sign-aware degenerate-mean
  ≥0.5%, or <90% of points can be certified at their own domain scale. PSNR budget unchanged, still
  load-bearing.
- **Gate hardened density-invariant + fail-closed over 3 verification cycles:** verification caught and
  drove out a uniform off-gauge fail-open (fixed world-unit radius → asset-relative) and a
  density-nonuniform fail-open (a dense-ground majority "verified" the gate while sparse foliage went
  unmeasured → per-point adaptive radius + coverage-fraction floor). Re-verify confirms a foliage-dominant
  broken cloud is caught at 33.4% adaptive / 13.1% 8-NN, and CASE-D / duplicate-heavy raise through the
  real gate; the good path still ships.
- **KNOWN LIMITATION / efficacy UNPROVEN (tasks/DECISIONS D6):** camera-hemisphere orientation resolves
  only the along-view sign component. Synthetic evidence at hero coherence with realistic grazing /
  away-facing foliage normals shows 17–49% residual opposition — the approach ALONE is likely
  insufficient to eliminate the owner's patch shadows, and the scalable global resolver (MST) does not
  scale to million-Gaussian assets. The always-on fail-closed gate makes deferral safe: the SCHEDULED
  re-decompose is the arbiter — if the heroes exceed 5% it REFUSES to ship (built/mirrored viewer assets
  stay as-is). In-loop fixtures prove the MECHANISM (camera-resolvable regime → ~1–2%) and honestly
  RECORD the hard-regime residual; they are NOT evidence the heroes pass.
- **Verified (never self-reviewed):** correctness + fail-closed + regression + flow-verifier panel, then
  re-verify panels after two fix passes (fail-closed re-verified a third time). Golden green (MAE 0.0011,
  CUDA), suite 107 passed.

## [0.15.0] — 2026-07-16
- **relit-energy: DC-normalize the env-SH ambient to the ambient slider
  (`tasks/2026-07-15-relit-energy.md`).** Owner report (both heroes): relit looked like "bloom with
  extra saturation" — made-up light/shadow patches + hue shift. Root cause: `relight.glsl` applied the
  recovered env-SH ambient at weight 1.0 (`ambient_rgb = ambient_sh(N)`), IGNORING the ambient slider,
  while the sidecar coeffs are the FULL recovered capture illumination — so relit ≈ unit sun + full
  capture light ≈ ~4× energy (audit: env ambient luma 0.84–0.88 = 4.2–4.4× the 0.2 flat design; 23–27%
  of splats clipping >1.0 → the hue-shift/bloom). Flow-verifier measured the pre-fix multiplier at 4.01×.
- **Fix (runtime-side only):** `RelightPass.set_env_sh` now scales all 9 c_lm by `1/(SH_C0·luma(c00))`
  so the sphere-mean luma of `ambient_sh(N)` == 1.0 (every l≥1 SH band integrates to zero over the
  sphere ⇒ the mean is exactly `SH_C0·c00`); `relight.glsl` multiplies the env branch by the ambient
  slider (`pc.light_color.w · ambient_sh(N)`). The slider now drives env strength exactly like the flat
  fallback (same energy budget); the env contributes only directional shape + relative tint.
  `sh_env.py`, the `*_env_sh.json` sidecar bytes, and the export A_l·π folding are UNTOUCHED — exports
  stay engine-agnostic ground truth; normalization is runtime-only. (Recalibrates D4's runtime wiring;
  the data contract is unchanged — planner to log the D4 note in `docs/decisions.md`.)
- **Gates:** new headless data gate in `relight_smoke.gd` asserts unit sphere-mean luma on the BOUND
  coeffs (synthetic + real sidecar) via an exact 6-point octahedral quadrature; `relight_render_gate.gd`
  rewritten — the old "env must DIFFER from flat" assertion was INVERTED by this fix (env now MATCHES the
  flat energy budget by design), replaced by an energy-budget-match check (|env−flat| ≤ 0.05; a
  regression to weight-1.0 reads ~0.34) plus a new phase-6 slider-scaling probe (env@0.5 − env@0.2 ≥
  0.03; pre-fix the env ignored the slider). `render_matrix.gd` re-passes 10/10 on the 3090 (deterministic
  ×2); env-on grid luma dropped from bloomy (~4×) to 0.15–0.30. Suite 95 passed.
- **Verified (never self-reviewed):** correctness + regression + flow-verifier panel, all green.
  Correctness hand-derived the SH sphere-mean identity; regression confirmed the cactus/raw/flat paths
  stay byte-identical and the push constant is unchanged (48 B); the flow-verifier ran all four gates on
  the real RTX 3090 after a forced shader reimport (a `.glsl` edit needs `godot --headless --import`
  before a `--script` render or the run uses the stale cached import — noted for CI).

## [0.14.0] — 2026-07-15
- **lighting-stability harness (`tasks/2026-07-14-lighting-stability.md`).** Finished the run #5 WIP
  `godot/relight/tools/render_matrix.gd` into a legitimate, repeatable **10/10** offline gate. A FIXED
  camera renders a **53-condition** matrix of the M2 relight pass on the grounded `pxl_144634.relightply`
  (elevation×azimuth grid + energy/ambient/color 1-D sweeps × {raw, relit, relit+trans_on}) and emits
  per-check pass/fail into `godot/shots/lighting_stability/lighting_stability.json`. One greppable line
  `LIGHTING_STABILITY_RESULT PASS|FAIL`; exit code mirrors it. Real renderer only (`DISPLAY=:0`, NO
  `--headless`), ~23 s on the 3090.
- **10 machine-checkable checks:** no-NaN, min-coverage (two-tier: RAW footprint + universal blank floor),
  relit luma bounds, raw-invariance (light must not leak into the albedo-only path), trans-inertness
  (relit == relit+trans_on while asset trans==0), azimuth-360° return (no state drift), energy-linearity
  (luma(2E)/luma(E)≈2, env off + ambient 0), elevation smoothness, ambient floor, and an engine
  cross-model sphere-consistency check (our `light_dir_ws` agrees in sign with the engine
  DirectionalLight3D). **No engine finding surfaced** — all four previously-failing checks were
  harness-logic/threshold bugs; no `tasks/DECISIONS.md` row.
- **Verified (never self-reviewed):** correctness + regression + flow-verifier panel. The correctness
  judge caught the first implementer pass having lowered two PSNR floors (`RAW` 55→45, `TRANS` 55→40)
  *below* their measured operating point on a false rationale; the fix pass corrected them to `RAW 50` /
  `TRANS 55` — margin under the measured worsts (raw 55.4–56.9 dB, trans 62.7–64.2 dB over 4–5 runs),
  the false comments replaced with the flow-verifier's fault-injection numbers (a subtle ~2% raw leak
  reads 36 dB, gross 4.5 dB — the loosened check still fires on a real fault), and the degenerate
  `trans_inertness` self-compares removed (`n_pairs` 28→11 genuine pairs). Suite unchanged at 88.
  Full analysis: `docs/validation-lighting-stability-2026-07-15.md`.

## [0.13.0] — 2026-07-15
- **normal-quality FIX (`tasks/2026-07-13-normal-quality.md`, D5 — STEP 2 of 2).** k-NN normal
  smoothing that removes the orbit "sparkle" step 1 attributed to spatial neighbour-normal
  incoherence. Folded into `decompose` (not export) so decompose's own fail-closed held-out
  re-render PSNR gate (invariant #8) validates the SHIPPED normals — no new renderer, no
  duplicated gate. Opt-in `--smooth-normals-iters` (default **0 = exact no-op**, a normal run
  stays byte-identical) / `--smooth-normals-knn` (default 8).
- **New `precompute/core/normals.py`** — `smooth_normals_knn` (average each unit normal over its
  self+k-NN neighbourhood + renormalize, iterated; byte-for-byte the step-1 `gaussian_twinkle.py`
  preview transform), `local_coherence` (over-smoothing tripwire), `knn_indices`,
  `mean_normal_norm`. numpy+scipy, CPU, chunked; rigid-equivariant so export's single
  COLMAP→Godot rotation is unaffected.
- **Validated on a real re-decompose of `pxl_144634`** (`--smooth-normals-iters 2`): held-out
  PSNR **21.572 dB, −0.11 dB** vs train_base (≤1.5 dB budget ✓, `budget_ok:true`); neighbour
  shimmer on the shipped normals **48.77 ×1000, −75.3%** vs the 197.53 baseline (≤98.8 ✓); local
  coherence **0.579→0.922** without saturating the 0.985 over-smoothing ceiling
  (`over_smooth_suspect:false`); appearance preserved (unsmoothed decompose was 21.639 dB → cost
  0.067 dB), albedo untouched, normals unit. Reproduces the step-1 numpy preview exactly on a
  genuine re-solve. Full analysis: `docs/validation-normal-quality-step2-2026-07-15.md`.
- **Corrected gate satisfied** (per step 1): `shimmer ≤ 98.8` is *necessary-not-sufficient*
  (gameable by over-smoothing) → paired with the load-bearing held-out re-render PSNR ≤1.5 dB on
  the smoothed/shipped normals + an anti-over-smoothing coherence tripwire. Suite 78→88 (+10).
- **Rollout deferred** (recurring-quality-pass slice 5, now unblocked): the fix is default-off, so
  the built/mirrored `pxl_144634.relightply` the viewer loads is unchanged; re-shipping the built +
  mirrored assets with smoothed normals (+ `pxl_131945`, + demo/gif regen) is the next unit. The
  validated smoothed decompose is preserved at `.perf/normalsmooth/pxl_144634/`.

## [0.12.0] — 2026-07-14
- **normal-quality DIAGNOSIS (`tasks/2026-07-13-normal-quality.md`, D5 — STEP 1 of 2, fix NOT included).**
  Attributes the orbit "sparkle" the owner flagged. **Verdict: SHADING class = spatial neighbour-normal
  incoherence** from the near-isotropic decompose normals. Sort/aliasing RULED OUT (a RAW baked orbit is
  temporally flat, 0.135 ×1000 → renderer is deterministic, not a GDGS-side sort/AA issue → no owner/GDGS
  decision needed); floaters RULED OUT (opacity-0.02 prune moved the metric ~0%).
- **New render-free measurement tooling** — `precompute/tools/gaussian_twinkle.py`: a quantization-free,
  float, per-Gaussian **neighbour-shimmer** metric (std over the orbit of each Gaussian's local shading
  contrast vs its k-NN), replicating `relight.glsl` + the `render_orbit` light path in numpy (no GPU).
  Baseline **shimmer = 197.53 (×1000)**, frame-count-stable, and normal-attributable (r=+0.53 vs normal
  noise, monotonic across noise deciles; a numpy k-NN smoothing preview drops it −75% while appearance
  holds). Superseded a first screen-space metric that was confounded by **8-bit PNG quantization** (it
  measured quantization of the smooth relight ramp, not twinkle — caught by adversarial verification).
  `godot/relight/tools/render_sparkle.gd` (single-mode orbit dumper) + `sparkle_metric.py` retained for
  the qualitative RAW-flatness (sort/aliasing) check. Frame-guard refuses an exported `asset.ply`
  (COLMAP-frame `decompose.ply` only). Suite 76→78.
- **Step 2 (the fix) is seeded, not built** — it is the expensive-real-data unit. Candidate first move:
  export-time k-NN normal smoothing (or a decompose-side neighbour regularizer). **Corrected gate:**
  `shimmer ≤ 98.8` is *necessary but not sufficient* (gameable by over-smoothing garbage), so Step 2
  MUST also validate held-out re-render PSNR (≤1.5 dB) on the smoothed/shipped normals **and** an
  anti-over-smoothing guard. Full analysis: `docs/validation-normal-quality-diagnosis-2026-07-14.md`.

## [0.11.0] — 2026-07-14
- **ground-alignment stage** (`tasks/2026-07-13-ground-alignment.md`, owner viewer feedback: assets
  render tilted because SfM has no gravity). `export` now estimates world-up from the camera rig
  (LS plane fit through camera centers via new `core/orient.py`; sign from the mean camera up-vector;
  degenerate/collinear fallback to camera-up; confidence + residual emitted) and composes that
  rotation INTO the single COLMAP→Godot conversion — still exactly ONE transform in ONE place
  (`C = M @ R_align` in `ply_io.colmap_to_godot`). New `--sparse` input, `--no-align` (byte-identical
  A/B), `--strict-align` (opt-in fail-closed on doubt).
- **env-SH sidecar rotates IDENTICALLY with the asset** — added a real degree-2 SH rotation
  (`core/sh_env.sh_rotation_matrix`/`rotate_env_sh`, built from the sampling identity, block-diagonal
  1+3+5) composed with the same `C`, so a grounded asset is never lit from the wrong side. Physical
  invariance verified to <1e-9 (rotating asset+env together leaves the relit result invariant).
  `flip_env_sh_colmap_to_godot` retained for the `--no-align` path (numerically identical to before).
- **Fail-closed hardening (from the adversarial panel):** env-SH sidecar is now loaded, rotated, and
  validated (shape/NaN/Inf/magnitude) BEFORE any write — a bad `--env-sh` can no longer clobber a
  prior good `asset.ply`. `ring_normal_dot_up` is computed through the real conversion (catches a
  C-matrix transform regression) and fail-closes on the aligned path (`< 0.98` → `SystemExit`).
  Sidecar reconciliation: a run that writes no sidecar deletes any stale `<out>_env_sh.json`, so
  `asset.ply` and its sidecar can never disagree on frame. Aligned decompose export requires `--env-sh`.
- **Suspect-alignment telemetry:** `metrics_export.alignment` now records `up_camera_disagreement_deg`,
  both candidate ups (`up_colmap` plane-normal + `mean_camera_up_colmap`), confidence, residual, and
  `alignment_suspect`; a LOUD stderr warning fires when suspect (degenerate OR confidence<0.5 OR
  disagreement>25°). **pxl_144634 flags suspect (43.5° plane-vs-camera-up split) — the physical
  "does the ground read level" call is the owner's eyeball** (seeded to DECISIONS; both cues recorded
  so it can be revisited without re-running decompose). pxl_131945 not suspect (22.0°). SCHEMA_VERSION
  unchanged (1). Suite 45→76. Validation: `docs/validation-ground-alignment-2026-07-14.md`.
- **Deferred (owner-eyeball-gated):** demo video + README gif regeneration on the grounded asset (and
  re-mirroring `godot/gs_assets`) — premature until the alignment is confirmed correct on pxl_144634.

## [0.10.0] — 2026-07-12
- **relight-orbit demo video** (`tasks/2026-07-12-relight-orbit-video.md`, owner request — the
  run finale): the M2 relighting, finally SEEN moving. New `godot/relight/tools/render_orbit.gd`
  (real-GPU, no-`--headless` orbit render) → `docs/media/relight_orbit.mp4` + `.gif`, embedded in
  the README Status section. Single take on the real phase-D decomposed `pxl_144634` asset with
  the recovered **env-SH ambient**: ~1 s RAW (baked) then a RELIT 360° light orbit — the cut
  itself shows relighting is live.
- **Orbit shape is deliberate (DECISIONS D5 in action):** the light does one 360° azimuth turn
  *while* its elevation sweeps grazing→overhead→grazing. A pure-azimuth orbit would read as
  near-static because the real decomposed foliage normals are near-isotropic (global-mean luma is
  ~azimuth-invariant); the elevation sweep is what makes the relighting visibly respond.
- **Machine gates (video beauty is the owner's eyeball call):** `RELIGHT_ORBIT_RESULT PASS`,
  180 frames, env-SH used; relit covered-luma std **0.0287** (≫ 0.003 floor; ~18% swing over the
  orbit — the data evidence that relighting responds), raw→relit spatial cut MAD **0.078** (≫ 0.02),
  no black/popping frames. ffmpeg exit 0 both; **gif 0.33 MB** (README deliverable, clears the size
  floor), **mp4 0.105 MB** — below the task's 0.2 MB floor but a valid h264 clip (compact because
  the sparse foliage sits on a static dark background; encoder not inflated, nothing re-rendered).
  Independently re-verified by a flow-verifier (gate re-run + ffprobe + regression).
- **No product change** — no PLY schema change (SCHEMA_VERSION 1), no shading/relight-pass edit, no
  vendored `addons/gdgs/` edit; the only code is the new render tool. `pytest` → 45 passed.

## [0.9.0] — 2026-07-12
- **env-SH runtime ambient (DECISIONS D4)** (`tasks/2026-07-12-env-sh-runtime.md`): the Godot
  runtime now shades with the environment light M2b `decompose` recovered instead of a flat
  constant. A new `godot/relight/relight_env_sh.gd` reads the `asset_env_sh.json` sidecar
  (`frame: godot_post_flip`, deg-2 real-SH, RGB) written next to the asset; `relight.glsl`
  evaluates `ambient_sh(N)=Σ c_lm Y_lm(N)` and the ambient term is now `albedo·ambient_sh(N)`
  (CLAUDE.md shading model). The sidecar coeffs already fold in `A_l/π` and are pre-flipped, so
  the shader applies the SH basis and **nothing else** — no coordinate re-flip, no re-`A_l/π`
  (the #1 correctness trap); the reader **refuses** any non-`godot_post_flip` sidecar.
- **Flat fallback, byte-identical.** Missing / unreadable / non-finite / wrong-frame sidecar →
  the existing flat ambient constant, logged once via `push_warning`, never crashes. A
  push-constant flag (`misc.w`) toggles env-vs-flat; the 27 floats reach the shader via a
  dedicated 144-byte std430 storage buffer at binding 4 (9×`vec4`, packed by `RelightPass.
  set_env_sh`) — the push-constant (48 B) has no room. Fallback path is byte-identical M2a.
- **Constants unit-checked.** New `precompute/tests/test_godot_env_sh_constants.py` dumps the
  SH basis constants + 9-term band order from `core/sh_env.py` (single source of truth) and
  asserts the `relight.glsl` literals match to float32 — a drifted constant or swapped band
  silently tints the ambient, so this fails closed.
- **Gates.** Headless data gate (`relight_smoke.gd`): sidecar parses to 27 finite coeffs.
  Render gate (`relight_render_gate.gd`, 3090/`DISPLAY=:0`): relit-with-sidecar ≠
  flat-fallback (**|ΔL|=0.243**, env override toggles the sidecar off) and the ambient floor
  holds with the light behind (env shadow p2=0.098 ≥ 0.01). `pytest precompute/tests` →
  **45 passed** (3 new); cactus M0 `smoke_test.gd` + `relight_smoke.gd` still PASS.
- **Directional-assertion recalibration.** The gate's env-independent "shading responds to
  light direction" check compared two too-similar OBLIQUE angles; the real decomposed asset's
  near-isotropic foliage normals (‖mean-normal‖≈0.2, CLAUDE.md "foliage normals are noisy")
  make the global-mean luminance proxy insensitive to that small arc (|Δ|≈0.004 ≤ 0.01 tol).
  Recalibrated to a **well-separated** OVERHEAD-vs-GRAZING pair where the response genuinely
  differs (|Δ|=0.056, 5.5× the 0.01 tol) — the tolerance was NOT weakened. The normal-isotropy
  itself is flagged as a decompose-normal-quality question for a DECISIONS row.
- **No schema change** — SCHEMA_VERSION stays 1 (asset schema + Godot importer untouched); no
  vendored `addons/gdgs/` edit (the relight pass is our existing one-seam insertion). Code
  confined to `godot/relight/` + one read-only `precompute/tests/` unit check.

## [0.8.0] — 2026-07-12
- **M2b Phase D — real-asset decompose validation + relightable-asset export**
  (`tasks/2026-07-11-m2-decompose.md`): completes M2b (all four phases A/B/C/D done). The
  held-out re-render **PSNR budget gate** (invariant #8, default-ON at 1.5 dB) PASSes on both
  real photogrammetry scenes — decompose reproduces the held-out views within **≤0.52 dB** of
  `train_base` on a **like-for-like full-frame** measure: **pxl_131945** 25.22→24.70 dB
  (2,075,806 Gaussians; masked diagnostic 24.71), **pxl_144634** 21.68→21.64 dB (2,405,519;
  masked 21.64). This resolves the "synthetic golden = inverse crime" open question with
  real-data evidence.
- **`export --from-decompose`** run for both assets — overwrites the M1 neutral `asset.ply` with
  the real relightable asset (real albedo/normal/roughness, COLMAP→Godot conversion once in
  export) + flipped `asset_env_sh.json` sidecar. Exported ranges in contract: albedo ⊂ [0.029,
  0.984], roughness ⊂ [0.026, 0.963], `normal_unit_err` 1.79e-07, 0 NaN/Inf, each `element
  vertex` count == its decompose N.
- **Gate/contract fixes** (found by the phase-D verification panel; both were latent defects in
  the v0.7.0 decompose stage, surfaced by real-data use):
  - *(MAJOR, correctness)* the budget comparison was **not like-for-like** — `train_base` scored
    held-out PSNR full-frame but `decompose` scored it over the foreground (alpha>τ) mask only.
    `decompose` now gates on a **full-frame** PSNR matching `train_base` exactly (`held_out_psnr`);
    the foreground value is retained as a non-gated `psnr_heldout_masked_db` diagnostic.
  - *(MAJOR, fail-closed)* a gate-**failed** `decompose.ply` used to be written *before* the gates
    (consumable by a manual `export --from-decompose`). `decompose` now writes the `.ply`/`env_sh`
    **only after every fail-closed + budget gate passes** (`finalize_decompose`); metrics (with a
    new tri-state `budget_ok`) are still written first so a failure stays inspectable.
  - *(MINOR, fail-closed)* the baseline PSNR was trusted blindly from `metrics_train_base.json`;
    `decompose` now **refuses** if that file's `n_gaussians` disagrees with the loaded
    `train_base.ply` count (`read_verified_baseline_psnr`) — the exact class of the clobber below,
    checked early before burning GPU.
  - *(MINOR, regression)* added a committed test fencing M1 **neutral-export byte-identity**.
- **Finding:** pxl_144634's `train_base.ply` had been clobbered with a degenerate 48,023-Gaussian
  (init-only) model while its metrics still claimed 2.39M — this confounded the first decompose
  (19.89 dB). Caught, corrupt file + stale metrics preserved as evidence, `train_base`
  regenerated (2,405,519, 21.68 dB), decompose re-run (the PASS above). The new baseline
  consistency check now guards this class at decompose time. Details:
  `docs/validation-m2b-phaseD-2026-07-12.md`.
- **No schema change** — SCHEMA_VERSION stays 1 (asset schema + Godot importer untouched); code
  changes are confined to `precompute/stages/decompose.py` + tests. `pytest precompute/tests` →
  **42 passed** (5 new gate/contract tests; CUDA golden MAE 0.0011); `smoke.sh` → SMOKE OK.

## [0.7.0] — 2026-07-12
- **M2b Phase C — `decompose` stage** (`tasks/2026-07-11-m2-decompose.md`): the real
  inverse-rendering solve that replaces M1's placeholder attributes. Ports GI-GS's
  two-stage decomposition (geometry/normal → PBR material/env) onto the gsplat N-channel
  G-buffer proven in phase B, with a **pure-PyTorch degree-2 SH environment light** replacing
  the excluded nvdiffrast/nvdiffrec split-sum. Recovers per-Gaussian albedo (SH deg-0,
  light-free) / normal / roughness + a scene env-SH. **No new CUDA; everything authored is
  Python/PyTorch.**
- **License:** only GI-GS's clean-MIT layer is vendored — `precompute/vendor/gigs/` = MIT
  LICENSE + NOTICE + `pbr_math.py` (8 import-free functions, extracted verbatim). The Inria
  `diff-gaussian-rasterization` fork, `nvdiffrast`, and `nvdiffrec` are NEVER copied
  (reference build stays in gitignored `scaffold/`); verified no restricted code in the tree
  or history.
- **Golden test** (`test_decompose.py`): ~50-Gaussian synthetic scene, known albedo under a
  known SH env, env DC pinned — decompose recovers albedo to **MAE 0.0010/channel** (<0.05).
  Plus a depth→normal world-frame test and 3 fail-closed/guard tests (tests 30→37). All gates
  are `-O`-safe; the held-out re-render **PSNR budget is default-ON** (invariant #8); the
  frozen-albedo guard is per-channel; export gates run **before** the write (no clobber).
- **Wiring:** `decompose` is between `train_base` and `export` in STAGE_ORDER; `export
  --from-decompose` consumes real attributes (FIELD_RANGES albedo tightened to [0,1] on that
  path) and writes a flipped env-SH sidecar, else keeps the M1 neutral path **byte-identical**.
  Schema unchanged (SCHEMA_VERSION 1). Phase D (real-asset dB budget) is the remaining phase.

## [0.6.0] — 2026-07-12
- **M2a — relight runtime in Godot** (`tasks/2026-07-12-m2-relight-runtime.md`): the visible
  half of milestone M2. Extended-PLY importer + one shading compute pass + demo scene, built
  entirely in `godot/relight/` with the vendored GDGS plugin touched at **exactly one seam**
  (a `RelightPass.run(state, point_count)` call in `gaussian_renderer.gd` between the
  projection and sort passes — writes the per-splat `culled_splats.color` the rasterizer
  consumes; early-returns with no materials so standard splats are byte-identical).
- `relight_ply_loader.gd` + `RelightGaussianResource` read `splat_relight_schema 1` (reusing
  GDGS's binary reader/builder verbatim, no double-activation) into a std430 material buffer;
  `relight.glsl` implements the CLAUDE.md shading model verbatim (direct + wrap-translucency,
  inert at trans=0 until M3, + a flat ambient floor); `single_asset.tscn` (previously missing
  → the `--import` error, now fixed) with an orbiting `DirectionalLight3D` and a raw/relit UI
  toggle. No `precompute/` changes; verifies on the existing placeholder-attribute asset.
- **Gates** (the factory can't see pixels): headless `relight_smoke.gd` (schema/ranges/NaN,
  albedo bound [0,4]) + GPU `relight_render_gate.gd` on `DISPLAY=:0` — proves relit≠raw
  (|ΔL|=0.335), light-orbit changes shading (|ΔL|=0.058), and an ambient luminance floor
  (0.027 ≥ 0.01, no black shadows). Cactus M0 gate still PASSes. Verified by a
  correctness+regression+flow panel (GPU byte-compare confirmed the OFF-path unchanged).

## [0.5.0] — 2026-07-12
- **Gaussian-budget tooling** (`tasks/2026-07-11-perf-budget.md`) toward the ≤1.5M-whole-carpet
  target. `train_base` gains `CappedDefaultStrategy` (`--max-gaussians` hard cap — stops
  densification growth + trims tail overshoot; uncapped path byte-identical to stock),
  plus `--grow-grad2d`/`--refine-stop-iter`. `export` gains a documented, metric'd
  `floater_prune_mask` (opacity / kNN-isolation / extreme-scale, all default OFF; pre/post
  counts in metrics). Both add `-O`-safe gates; an all-pruned export now fails closed
  BEFORE writing (no clobber of a prior asset). +4 prune tests (25→29 total).
- **Count-vs-PSNR sweep on `pxl_144634`** → `docs/validation-perf-budget-2026-07-12.md`
  (the data for DECISIONS D2): 200k→16.88 dB · 350k→18.91 dB (knee) · 500k→19.51 dB ·
  uncapped 2.39M→21.71 dB. opacity-0.02 prune trims ~14% of splats for ~0 dB; isolation/scale
  pruning is harmful for foliage and left off.
- **Finding:** the provisional gate ≤500k @ ≥20.7 dB is physically **unachievable** for this
  foliage (20.7 dB needs ~1.1–1.2M) — an honest outcome that feeds D2. The committed M1 asset
  is deliberately left untouched (not re-baked to a sub-gate budget); D2 sets the final budget.

## [0.4.0] — 2026-07-12
- **`precompute/smoke.sh`** — one-command end-to-end pipeline health check (owner mandate:
  "a working automatic debugging loop"). Three stages: `pytest` → 400-step
  `train_base,export` on `pxl_144634` (the hardened `-O`-safe stage gates are the pass/fail
  signal, `--min-psnr 12` floor) → Godot `smoke_test.gd` data gate on the fresh artifact.
  `set -Eeuo pipefail` + ERR/EXIT trap: on any failure exits nonzero naming the stage + last
  30 log lines; on success prints `SMOKE OK (<N>s)` (~22 s on the 3090).
- **Clean-tree by construction.** All smoke outputs route to a gitignored `.smoke/` via a new
  backward-compatible `run.py --out-root` override (default `assets/built`), so the tracked
  M1 metrics are never clobbered — required because this becomes the pre-commit `commands.build`
  gate. `git status` is byte-identical before/after every run, including the failure path.
- **Skip-friendly, but gate-safe.** Absent local asset → loud `SMOKE SKIPPED` (exit 0) for
  CI-less clones; `SMOKE_REQUIRE_ASSET=1` turns a would-be skip into a HARD FAILURE so the
  commit gate can never report green without actually running.
- `run.py` also gained `--min-psnr` passthrough and an empty-`--out-root` reject.

## [0.3.0] — 2026-07-12
Hardening pass on the M0/M1 code — 15 confirmed silent-failure/diagnostic/structure
fixes from the pre-arming review (`tasks/2026-07-12-code-hardening.md`). Tests **5 → 25**.
- **Fail-closed stages (`-O`-safe).** Every pipeline-stage metric gate is now
  `raise SystemExit`, not bare `assert` (asserts are stripped under `python -O`, which
  would silently restore "exit 0 when broken"). `train_base` asserts `n_final>0`,
  finite PSNR, `psnr>=--min-psnr` (default 15.0); `export` asserts no-NaN, unit normals,
  non-negative albedo, and `schema.validate_ranges` (now a real consumer of `FIELD_RANGES`).
- **Loud failures instead of silent-wrong.** `read_asset_ply` enforces the
  `splat_relight_schema` header (rejects foreign/version-mismatched PLYs); distorted
  (OPENCV) COLMAP models are rejected naming the `dense/sparse_txt` convention;
  `run.py` rejects unknown flags, normalizes `--asset`, and gates its raw-dir check on
  raw-reading stages only; `images.txt` parser fixed for empty-POINTS2D lines and
  filenames with spaces.
- **Faithful export.** Albedo is no longer clamped (pre-decompose base color legitimately
  exceeds 1; live max 1.823); `FIELD_RANGES` albedo bound widened to `[0,4.0]` as a
  garbage-net. M2/decompose will tighten it to `[0,1]` once albedo is true reflectance.
- **Structure + tests.** quat→R / `SH_C0` consolidated into `core/gaussmath.py`; new
  tests for the schema gate, channel-major `f_rest` ordering, colmap_io parsing, gaussmath
  round-trips, and `shortest_axis_normals`. Godot tools: env-configurable output dirs,
  `SHOT_SAVED`/exit only on verified save.
- Item 14: the false `ply_io.py` GDGS-orientation NOTE corrected to measured reality (a
  180°-about-Y net map: up-preserved, azimuth yaw-flipped — an M4 identity-vs-scatter-basis
  inconsistency, seeded as DECISIONS **D3**). decisions.md entry + CLAUDE.md `--all-assets`
  wording (item 15) are planner-lane, reconciled at the run's wrap-up.

## [0.2.0] — 2026-07-12
- **`ingest` stage** — formalized the validated COLMAP recipe (`prototype/*.sh`) into
  `precompute/stages/ingest.py` and wired it as the first stage in `run.py`'s `STAGE_ORDER`,
  so one command drives ingest→train_base→export end to end (video → frames → GPU-SIFT SfM →
  sequential match → mapper → PINHOLE undistort → TXT model). Input: `--video` + `--asset`
  (name auto-derived from the clip; clip auto-discovered under `datasets/` by anchored
  `PXL_<date>_<HHMMSS>` token, ambiguity refused).
- **Resumable + fail-closed.** Per-step completion sentinels (`.frames.done`/`.features.done`/
  `.match.done`, each written only after its step exits 0) drive resume; a `model_complete`
  short-circuit skips all SfM for model-only checkouts (needs neither the clip nor the colmap
  env — the trader batch box). A forced re-extract invalidates all frame-derived state
  (db/sparse/dense/sentinels) so it genuinely rebuilds rather than shipping a stale model.
  `metrics_ingest.json` fails the stage (nonzero, `-O`-safe) on zero registration, non-finite
  or ≥2.0 px reproj, or `dense/images ≠ registered_frames`.
- Proven on the fresh "spider's-nest" clip `pxl_131945`: **145/145 frames registered @
  0.6425 px** reproj → train_base **25.22 dB** held-out → export schema 1, end to end.

## [0.1.0] — 2026-07-11
Foundational milestones, built before the factory was set up:
- **M0** — GDGS render path in Godot 4.7 + bidirectional splat/mesh depth occlusion
  (required a GDGS↔Godot-4.7 push-constant patch; see `docs/decisions.md`).
- **M1** — precompute pipeline end to end: frames → COLMAP SfM → undistort → gsplat
  `train_base` → `export` (extended schema). Proven on `pxl_144634` foliage
  (204/204 frames registered, 2.39M gaussians, 21.71 dB held-out PSNR).
- Precompute scaffold: `schema.py` contract, `ply_io.py` (+ golden tests 5/5),
  `colmap_io.py`, `train_base.py`, `export.py`, `run.py`.
- Toolchain on the local 3090: Godot 4.7, torch/gsplat cu124, COLMAP (isolated env).
