# QUEUE — the ranked dark-factory work order

The factory's single entry point (planner-maintained). STATUS banners on task files remain the
truth for what's done; this file only orders what's OPEN. The factory takes from the top, skips
gated rows (noting why), and treats FILLER rows as parallel/anytime slices. Rows under
**Parked — owner-gated** are NOT factory work: never take them.

> ✅ **ORCHESTRATED HARDENING RUN DONE (2026-12-04): SHIPPED v0.33.0** (T5–T38, shas in
> `CHANGELOG.md` [0.33.0]). Silent skips closed (`REQUIRE_BLENDER/CUDA/GODOT`), export/transmission/
> train_base/refresh_baseline gates fail closed and publish-after-gate, `run.py` stage-order +
> export-overwrite refusal (`--neutral`), GDScript format-specifier scanner, gate matrix
> (`docs/gate-matrix.md`). No GDGS diffs. Nothing pushed (`allow_push:false`); tag cut by the
> orchestrator after merge. Parked/Gated rows untouched.

> ✅ **PRIOR SCOPED RUN DONE (2026-07-19, Kimi K3 alt-model eval #2): Paint cross-dab #1 SHIPPED
> v0.25.1** (`663a562` + tag, reconcile `35a3220`). Planner-reconciled + INDEPENDENTLY re-verified
> (mutation proof: gate red on buggy code 28/32, green on fix; pytest 141). No BLOCKER/MAJOR. Nothing
> pushed (`allow_push:false`).

> ✅ **SCOPED RUN DONE (2026-07-22): Splat Studio hygiene batch SHIPPED v0.25.2**
> (`tasks/2026-07-19-splat-studio-hygiene.md` — #2 op-key `id`/`target` alias, #3 resync
> `is_queued_for_deletion` guard, #4 smoke log/test honesty + the `%g`→`%.4f` latent). Commit
> `26a293e` + handoff `7534095`, tag v0.25.2. Planner INDEPENDENTLY verified GREEN: pytest 141,
> all 4 Godot smokes PASS, the two new gates (op-key alias + resync-qfree) mutation-proven
> red→green in the MAIN tree, `load_carpet` byte-identical, scope/lanes clean. Factory
> **disarmed** (`state.json` armed:false). Nothing pushed (`allow_push:false`).

> ✅ **SCOPED RUN DONE (2026-07-23): docs-guide SHIPPED v0.26.0**
> (`tasks/2026-07-12-docs-guide.md`). NEW `docs/pipeline.md` (clip → asset → Godot walkthrough,
> M1 reproducible from the guide alone), README "## Docs" section, `core/gaussmath.py` docstring
> brought current (other core docstrings verified current, untouched). Commit `476140a`, tag
> v0.26.0. Independent panel caught + fixed a BLOCKER (data gate used the M0 `smoke_test.gd` which
> can't load `.relightply` → `relight_smoke.gd`) and a MAJOR (mirrored decompose's pre-flip
> `env_sh.json`, which the reader refuses → export's post-flip `asset_env_sh.json`) + 2 MINOR.
> Planner re-verified GREEN: scope docstring-only in code, both fixes present in the shipped guide,
> guide claims checked against source (`STAGE_ORDER`, 1.5 dB budget, `RelightPlyLoader`), pytest
> 141. GPU `smoke.sh` skipped (docs + 1 docstring comment = no pipeline behavior change).
> Factory **disarmed**. Nothing pushed (`allow_push:false`).
> **LANE NOTE:** `docs/` is planner-lane; guide-docs are NOT in `implementer_doc_exceptions`
> (`["handoff","validation","status"]`), so this run needed a disarm/arm dance. Planner call =
> LEAVE IT — guide docs are planner-curated content (that's why "write guide first, then arm"),
> not routine factory output. Revisit only if the owner wants the factory maintaining guides
> unattended.

> ✅ **SCOPED RUN DONE (2026-07-23): .vply unify + cleanup round-trip SHIPPED v0.27.0**
> (`tasks/2026-07-23-vply-cleanup-roundtrip.md`, A/B/C). **(A)** `schema.ASSET_EXT="vply"`;
> `asset.ply`→`asset.vply`, `decompose.ply`→`decompose.vply` (train_base stays `.ply`); all 15
> Godot `.relightply`→`.vply`; no schema bump, bytes byte-identical, GDGS untouched. **(B)**
> `tools/refresh_baseline.py` + stem-tracked `baseline_metrics_path()` — 48k-clobber guard intact,
> fail-closed. **(C)** `tools/relight_to_vanilla.py` downgrade (explicit `--coord`). Commit
> `7b94a5d`, tag v0.27.0, handoff `docs/2026-07-23-handoff-vply-cleanup-roundtrip-v0.27.0.md`.
> Planner INDEPENDENTLY verified GREEN: pytest **149** (141 + 8 new) in the MAIN tree, zero actual
> `.relightply` extension strings (10 hits = the `_write_tiny_relightply` fn name, cosmetic),
> run.py live wiring → `asset.vply`/`decompose.vply`, baseline stem-tracking correct + guard
> untouched. Factory **disarmed**. Nothing pushed (`allow_push:false`). Planner also fixed the
> stale `docs/pipeline.md` Step-3 mirror commands (`.relightply`/`asset.ply`→`.vply`) — guide-doc,
> planner lane. **GPU STEP DONE (2026-07-24):** both cleaned heroes re-decomposed → relightable
> `asset.vply` (pxl_144634 1.41M / pxl_131945 1.03M). Re-render ABOVE the cleaned baseline (well
> inside the 1.5 dB budget: 17.3/20.7 masked vs 15.4; 18.8/23.3 masked vs 15.9); `relight_smoke.gd`
> PASS on both; env sidecars DC-normalized. Shipped with `--max-sign-opposition 0.35` (D7 debt
> recorded, `fb0e5ff`) — the 5% gate is stricter than D7's accepted ~30%. Also fixed a v0.27.0
> `.gitignore` gap (built `*.vply` heavy binaries were un-ignored).

> ✅ **SCOPED RUN DONE (2026-07-24): `label` material-classifier stage SHIPPED v0.28.0**
> (`tasks/2026-07-24-label-material-classifier.md`). New `precompute/stages/label.py` (height+color
> heuristic v1) + `STAGE_ORDER` slot (decompose→**label**→export→transmission) + export preserves
> real labels (`--label` = neutral fallback) + `transmission` `4=opaque` bucket + `schema.LABELS
> 4:opaque` (NO version bump — enum value, bytes unchanged). Commits `1663891`+`12ae0e3`, tag
> v0.28.0, handoff `docs/2026-07-24-handoff-label-stage-v0.28.0.md`. Independent panel caught+fixed
> **2 BLOCKERs**: (1) `run.py with_decompose` dropped label output on the `label,export,transmission`
> re-run; (2) `relight_smoke.gd` rejected the new `label>3` (cross-language invariant #2). Planner
> INDEPENDENTLY verified GREEN: pytest **155** in the MAIN tree, schema change legit (no version
> bump, all PLY I/O in `ply_io.py`), **gate 3 (pot-must-not-glow) mutation-proved RED** (pot glowing
> → SystemExit), both BLOCKER fixes confirmed present, no GDGS edit. Factory **disarmed**. Nothing
> pushed (`allow_push:false`). **NEXT (planner/owner, NOT factory):** run
> `label→export→transmission` on the heroes + cactus with default thresholds → eyeball each
> `metrics_label.json` histogram; then M3 demo/gif becomes meaningful (per-material glow, pot dark).

> ✅ **SCOPED RUN DONE (2026-07-26): SCHEMA v2 emission channel SHIPPED v0.29.0**
> (`tasks/2026-07-25-schema-v2-emission.md`). Added per-Gaussian `emission_r/g/b`, bumped
> `SCHEMA_VERSION 1→2`, wired exporter + Godot importer (buffer 48→64 B, emission = 4th vec4) +
> `relight.glsl` (unlit additive `color += emission`) **in ONE commit** (`8356650` + tag). Back-compat
> reader (v1→emission=0); default 0 ⇒ byte-identical render. Suite **163**. Planner INDEPENDENTLY
> verified GREEN: one-commit invariant held; pytest 163 in MAIN tree; additivity gate mutation-proved
> RED; real-Godot `relight_smoke` on the **v1** mirror PASS with `emission=[0,0]` + pos-slot err 0.
> Buffer layout + tracked MINOR (v2-header-missing-emission-columns hardening) folded into
> `docs/decisions.md`. Factory **disarmed**. Nothing pushed (`allow_push:false`). **Planner remainder
> (no rush):** re-export heroes to v2 (v1 mirrors keep loading via back-compat).

> ✅ **SCOPED RUN DONE (2026-07-28): M4 task 6 Blender carpet-export SHIPPED v0.30.0 + v0.30.1**
> (`tasks/2026-07-27-m4-blender-carpet-export.md`). `blender/splat_carpet_export.py` (bpy addon +
> headless CLI) + stdlib-only `precompute/tools/carpet_export_core.py` + `precompute/core/ply_header.py`
> (shared header parser) + the ONE `blender_zup→godot` conversion in `carpet_loader.gd`. Scatters
> proxies, never loads heavy `.vply` (big-splats rule). Commits `5109f0e`+`d4ca10d`, tag v0.30.1,
> handoff `docs/2026-07-27-handoff-m4-blender-carpet-export.md`. The owner's session ran 5
> verification rounds — round 5 caught a real **fail-open** (`--out` aliasing the sidecar → phase-3
> overwrote the carpet with the sidecar, rc0/PASS/no-carpet) + 2 gate bypasses + a docstring
> overclaim; all fixed. Planner INDEPENDENTLY verified GREEN: pytest **262** in MAIN tree; conversion
> confined to `carpet_loader.blender_to_godot_pos` (one site); **aliasing fail-open mutation-proved
> RED** (guard disabled → aliasing test fails). Factory **disarmed**. Nothing pushed. **Two OPEN
> follow-ups (owner calls):** (1) **D11** — our map vs Blender glTF differ 180° yaw (matters for
> "carpet + mesh objects"); (2) **`tasks/2026-07-27-carpet-contract-hardening.md`** (13 items, headed
> by a real cross-producer fail-open: Splat Studio silently destroys a `blender_zup` carpet) — next
> run? POST-M4 track recorded: Cycles→GS A/B asset harness (`docs/decisions.md` 2026-07-27).

> ✅ **SCOPED RUN DONE (2026-08-14): carpet-contract RESIDUALS items A/5/6/8 SHIPPED v0.32.0**
> (`tasks/2026-07-27-carpet-contract-hardening.md`). Item A `carpet_loader.gd` `String()`→`str()` at
> all 5 doc-controlled sites, hardened to a TYPE GUARD (refuse non-string schema/frame/id/path/variant
> by type) in BOTH `load_carpet` + Python `validate_doc`; item 6 gate for the already-shipped realpath
> metrics-out fix; item 8 `--allow-shortfall` opt-in + `shortfall` sidecar field (default unchanged);
> item 5 Blender operator derives `region` from proxy bbox. Commit `541e21b` + tag v0.32.0, handoff
> `4ccd3f2`. Panel (correctness+fail-closed+regression+flow-verifier) no BLOCKER/MAJOR; 2 MINORs (a
> `str({})` comment typo; a real Python↔Godot `str()` mirror gap where `validate_doc` accepted a
> non-string id the loader refused) FIXED by the type guard in one pass. Two disclosed process
> incidents: (1) a panel judge's in-tree mutation proof silently REVERTED `carpet_loader.gd` mid-panel
> — caught via stop_gate file-count 6→5, restored by hand (planner CONFIRMED the fix is in commit
> `541e21b`, not just the tree); (2) fix-implementer hit a 5h API limit, orchestrator completed +
> verified directly. Planner INDEPENDENTLY re-verified GREEN in the MAIN tree: pytest 298, carpet_smoke
> PASS; item A type guard mutation-proven (id guard neutered → `[id-bool] non-string id ACCEPTED`, gate
> RED) AND the Python mirror mutation-proven (`validate_doc` id `isinstance` neutered → 5 mirror tests
> RED); both restored clean. **MINOR-2 accepted — no re-panel** (planner-side independent verify done,
> both sides proven). Factory **disarmed**. Nothing pushed (`allow_push:false` — 2 commits + tag
> unpushed). Remainders: items 12/13 + notes 9/11 (documented standing notes, not code); D11 owner
> call; NEW seed — same `String()`-on-doc hazard class in `scatter_core.gd`/`splat_studio.gd` (item A
> was loader-scoped). Prior:
>
> ✅ **SCOPED RUN DONE (2026-08-04): carpet-contract hardening items 1/2/3/10 SHIPPED v0.31.0**
> (`tasks/2026-07-27-carpet-contract-hardening.md`, items 1/2/3/10). Item 1 Splat Studio fails closed
> on any UNREPLAYABLE doc (blender_zup frame AND godot-frame instances-only — the real predicate is
> replayability, not frame; drift LOADS+warns); item 2 loader requires yaw/scale + rejects dup ids
> (`validate_doc` mirrors it); item 3 `user://` fixtures PID-suffixed; item 10 sidecar →
> `<carpet-stem>.metrics.json` (injective derivation + `.metrics.json` RESERVED as an `--out` suffix;
> subsumes items 4+7; aliasing now structural). Commit `c90afe0` + tag v0.31.0, handoff
> `983311f`, config `5e78110`, arming lore `762c6bc`. Run took 3 fix cycles — first cut would have
> shipped TWO lies (item 1 guarded frame not unreplayability → instances-only carpet still zeroed the
> session; item 10 claimed structural while DELETING a v0.30.1 refusal). Round-3 regression (an
> over-broad "refuse on integrity==false" that would version-lock every saved studio doc) was the
> planner-spec's error, caught by the regression judge, recorded in the changelog. Planner
> INDEPENDENTLY re-verified GREEN in the MAIN tree: pytest 281, five Godot gates PASS; item 1
> mutation-proven (destroy-guard removed → `op_count 2→0 / children 2→0 / materials 5→0`, gate RED)
> and item 10 mutation-proven (`.metrics.json` reservation removed → sidecar-named carpet destroyed,
> `test_a_carpet_named_like_a_SIDECAR_is_refused_and_SURVIVES` RED); both restored clean. Factory
> **disarmed** (`state.json` armed:false). Nothing pushed (`allow_push:false` — 6 commits unpushed).
> Residuals: items 5/6/8/12/13 + notes 9/11 open (see task file); D11 still an OPEN owner call; NEW
> seed — `carpet_loader.gd:153/:186` use the `String()` constructor on doc-controlled schema/frame
> (hard SCRIPT ERROR on wrong-typed value → empty dict, callers fail closed by accident with an empty
> diagnostic); the new `scatter_core` code documents that exact hazard and uses `str()`, the loader's
> twin sites were left alone. Disclosed residuals: `docs/2026-08-04-handoff-carpet-contract-hardening-v0.31.0.md`.

Last groomed:
**2026-08-14 (residuals shipped + verified)** — carpet-contract residuals items A/5/6/8 SHIPPED
v0.32.0, planner-verified GREEN (pytest 298; item A type guard mutation-proven on BOTH the Godot
loader and the Python `validate_doc` mirror; factory disarmed). MINOR-2 (the mirror gap) accepted
without re-panel — planner did the independent verify. Confirmed the disclosed mid-panel revert of
`carpet_loader.gd` did NOT survive into commit `541e21b` (fix is really shipped). Ranked row #1 is now
the `scatter_core`/`splat_studio` `String()`-on-doc follow-up (same hazard class as item A). Carpet
hardening is effectively CLOSED bar documented standing notes (12/13, 9/11) + D11. **Owner calls still
OPEN:** D11 (glTF 180° yaw); post-M4 asset-quality track (Cycles→GS A/B). Prior:
**2026-08-04 (hardening shipped + verified)** — carpet-contract hardening items 1/2/3/10 SHIPPED
v0.31.0, planner-verified GREEN (pytest 281; items 1+10 mutation-proven RED→GREEN in the MAIN tree;
factory disarmed). Real item-1 predicate turned out to be replayability, not frame — the run caught
its own two first-cut lies over 3 fix cycles. Item 10 (sidecar rename) landed as planned (subsumes
items 4+7, aliasing structural). Residuals demoted to ranked row #1; the `carpet_loader.gd`
`String()` hazard the panel surfaced is folded in as the highest-value residual. **Owner calls still
OPEN:** D11 (glTF 180° yaw) + the post-M4 asset-quality track (Cycles→GS A/B). Prior:
**2026-07-29 (hardening armed)** — armed the scoped carpet-contract-hardening run (items 1/2/3/10)
after M4 task 6 shipped. Item 10 (sidecar rename) pulled IN despite the earlier "defer" because its
fix subsumes items 4+7 and makes aliasing structural — a net simplification, done before any
automated sidecar consumer exists. Also recorded the Blender-interop architecture (extended data
never round-trips Blender; instructions-only) in `docs/decisions.md`. Prior:
**2026-07-28 (M4 task 6 shipped)** — Blender carpet-export SHIPPED v0.30.0+v0.30.1, planner verified
GREEN (pytest 262; aliasing fail-open mutation-proved; one-site conversion). M4 producers now: Blender
export (task 6) DONE + factory-gateable; Godot Splat Studio (task 4b/5) owner-attended (WYSIWYG).
**Two owner calls OPEN:** D11 (glTF 180° yaw — decide before authoring a mixed Blender scene) +
whether the carpet-contract-hardening task (Splat-Studio-destroys-blender_zup-carpet fail-open) is
the next run. Post-M4 = Cycles→GS A/B asset harness (make assets look better). Prior:
**2026-07-27 (D10 out; refocus on splats)** — **D10 (dark-factory multiline) MOVED OUT to its own
project** (owner, 2026-07-27) — no longer a splatworld wall; splatworld stays Gaussian-splat focused.
Blender confirmed available (`/snap/bin/blender` 5.2.0 LTS, headless `--background --python`;
`bpy`-as-module NOT importable in the conda env — use blender's own python), which UNBLOCKS the two
remaining driveable splat tasks: **`tasks/2026-07-17-synthetic-plant-gt.md`** (synthetic known-GT
substrate — the validation bed the deferred transmission/SSS + D7 normal work will need; precedent
`precompute/synthetic/make_plant.py` exists) and **M4 task 6** (Blender secondary carpet producer).
M4's Godot Splat Studio scatter/cleanup (4b/5) is owner-attended because it is WYSIWYG-visual (can't
gate unattended) — NOT a procedural-vs-tools preference. **Correction: the earlier "authoring tools"
M4 steer was really about ASSET QUALITY** (the real-capture reconstructions look bad), per owner
2026-07-27. Doc-drift sweep v0.29.1 verified GREEN (prior turn).
FILLER: cosmetic stale `*48` comment at `carpet_smoke.gd:13`; quality-slice-7; pixel5 one-shot. Prior:
**2026-07-26 (schema v2 shipped)** — SCHEMA v2 emission channel SHIPPED v0.29.0, planner verified
GREEN (one-commit invariant held, pytest 163, additivity mutation-proved, real-Godot v1-back-compat
smoke PASS). Format now provisions BOTH trans + emission for a future labeling/assignment path.
Transmission/SSS estimation + emission population stay DEFERRED (survey addendum) pending that path.
Label-v2 classifier PARKED (reframe). Next factory-eligible OPEN work is thin — remaining tracks
(M3/emission payoff, transmission survey build) are owner-gated. Prior:
**2026-07-24 (label shipped)** — `label` material-classifier stage SHIPPED v0.28.0, planner verified
GREEN (pytest 155, gate 3 pot-must-not-glow mutation-proved RED, 2 panel-caught BLOCKERs confirmed
fixed), factory disarmed. M3 is now UNBLOCKED. Next = owner payoff run (`label→export→transmission`
on heroes+cactus, eyeball histograms, then threshold-tune [cheap] vs SAM v2 [ask-first]). Prior:
**2026-07-24 (vply/M3)** — owner GPU step DONE (both cleaned heroes re-decomposed → relightable
`asset.vply`, transmission `trans=0.5`, `relight_smoke` PASS, pushed `9f7b5ec`+`v0.27.0`). Owner
eyeball on cactus/foliage: M3 backlit A/B → picks **(b) Frostbite phase**; M3 is code-complete but
VALUE-GATED on the missing `label` stage (export blankets label=leaf → uniform trans, pot wrongly
glows). Seeded `tasks/2026-07-24-label-material-classifier.md` (heuristic v1, physical priors in the
gate) as the next OPEN factory row #1; DECISIONS 2026-07-24 M3 entry records the finding. Quality
slice 6 marked SUPERSEDED by the SuperSplat round-trip. Prior:
**2026-07-23 (latest)** — reconciled the **`.vply` + cleanup round-trip** scoped run: SHIPPED
v0.27.0 (`7b94a5d`), planner verified GREEN (pytest 149, zero `.relightply` extension, guard intact
+ stem-tracked), factory disarmed. Fixed stale `docs/pipeline.md` mirror commands (planner lane).
**Next = owner GPU step:** re-mirror heroes as `gs_assets/*.vply`, `refresh_baseline.py` each
`train_base_clean.ply`, re-decompose the cleaned clouds → `asset.vply`. Prior:
**2026-07-23 (late)** — owner cleaned both heroes in SuperSplat (`train_base_clean.ply` staged in
each `assets/built/<name>/`: pxl_144634 −42%, pxl_131945 −50%, originals intact, gitignored). Armed
the **`.vply` + cleanup round-trip** scoped run (A extension unify / B baseline-refresh helper / C
downgrade tool); `.vply` decision logged in `docs/decisions.md`. Prior:
**2026-07-23** — reconciled the docs-guide scoped run: SHIPPED v0.26.0, planner verified GREEN
(pytest 141, guide claims checked against source, both judge-caught defects present in the shipped
guide), factory disarmed. Remaining Ready rows (#5/#6 4b, M4 tasks 5/6) are owner-attended; leftover
filler = quality-pass slice 6/7 or the pixel5 GPU one-shot. Next strategic track = the
factory-worker MCP harness (owner design in flight, not yet a task). Prior:
**2026-07-22** — reconciled the Splat Studio hygiene scoped run: batch SHIPPED v0.25.2, planner
verified GREEN (mutation-proven), factory disarmed. Splat Studio follow-ups #1–#4 all DONE;
remaining #5/#6 owner-attended. Prior:
**2026-07-19** — scoped the Paint cross-dab fix (follow-up #1) as the next factory pickup. Prior: **2026-07-18 late** — reconciled **run #14** (task 3a harness **v0.24.0**) AND executed **task 3b**
(the real perf measurement, owner-greenlit GPU one-shot). **M4 task 3 is now FULLY CLOSED.**
Verified at true 1080p on the 3090: **1.45M budget carpet = 277 fps (4.6× the 60fps floor)**, full
2.4M hero = 180.6 fps — the "perf constant unmeasured" risk is RESOLVED and the ≤1.5M budget is
generous (`docs/2026-07-18-perf-3b-findings.md`). Found+fixed a harness resolution defect during
3b (hardcoded `res=1920x1080`, window landed at 1152×648) → **planner hotfix v0.24.1** (screen
placement + `window_set_size` + true-size readback gate; headless byte-identical). **Next M4 track =
authoring (tasks 4/5 Splat Studio), owner-attended WYSIWYG** — now unblocked with a known ≤1.5M cap;
NOT unattended-factory work. So the factory's next unattended pickup remains FILLER (quality-pass
slice 6/7, docs-guide) or the pixel5 one-shot. NEW wall **D9** (mixed-scene material-buffer
ownership) gated to Moon-Stone. Earlier: run #13 M4 spine v0.22/v0.23; run #12 GDGS v0.21.0; **D8
RATIFIED**; upstream GDGS report/PR = **parked pending owner cross-validation**. **Splat Studio 4a
core SHIPPED v0.25.0 (2026-07-19)** — the scoped alt-model run: GLM-5.2 implemented, Claude verified +
finalized after the worker died on a provider limit (commit `c4430eb`, tag v0.25.0 LOCAL, push held for
owner review); residuals → `tasks/2026-07-19-splat-studio-followups.md`. **Next direction: build the
factory-worker MCP harness** (Claude-orchestrator + provider-fleet workers + failover) — owner design in
flight, not yet a task.

## Ready — take from the top

> ✅ **SCOPED RUN COMPLETE (2026-07-19): Splat Studio 4a core SHIPPED v0.25.0** — GLM-5.2 (alt-model
> worker) implemented it, Claude verified + finalized (worker died on a provider limit pre-ritual).
> Alt-model eval result: strong — an adversarially-verified, regression-clean 4a core + Fill/Stamp in
> ~20 min, surviving 3 judge cycles. Commit `c4430eb`, tag v0.25.0 (LOCAL — push held for owner review).

| # | Task | Size | Note |
|---|------|------|------|
| ~~—~~ | ~~`tasks/2026-07-27-carpet-contract-hardening.md`~~ (items 1/2/3/10 + residuals A/5/6/8) | M | ✅ **SHIPPED v0.31.0 + v0.32.0 (planner-verified GREEN).** pytest 298; the four load-bearing predicates (item 1 destroy-guard, item 10 sidecar reservation, item A loader type guard, item A Python mirror) all mutation-proven RED→GREEN in the MAIN tree. `c90afe0`/`541e21b`+tags. Only documented standing notes (12/13, 9/11) + D11 remain. |
| ~~1~~ | ~~`String()`-on-doc hazard in `scatter_core.gd` / `splat_studio.gd`~~ | S | ✅ **SHIPPED v0.32.1 (T1 `a3ab797` + gate T4 `85b7c80`), extended to env-sh/ply loader (T8 `b3a4225`), env-sh cells (T11 `f8245af`), splat_studio numerics (T12 `62c11f4`).** Type guard + fail-closed; Logger-counted gate. |
| ~~—~~ | ~~`tasks/2026-07-27-m4-blender-carpet-export.md`~~ (M4 task 6 — Blender carpet-export) | M | ✅ **SHIPPED v0.30.0+v0.30.1 (2026-07-28, planner-verified GREEN).** `blender/splat_carpet_export.py` + `carpet_export_core.py` + `ply_header.py` + one loader conversion. 5 owner-session rounds caught+fixed a fail-open (out↔sidecar aliasing) + 2 bypasses. pytest 262; aliasing guard mutation-proved RED. `5109f0e`+`d4ca10d`. Opened D11 (glTF 180° yaw) + the hardening task above. |
| ~~1~~ | ~~`tasks/2026-07-25-schema-v2-emission.md`~~ (SCHEMA v2 — add `emission` channel) | M | ✅ **SHIPPED v0.29.0 (2026-07-26, planner-verified GREEN).** emission_r/g/b + SCHEMA_VERSION 1→2 + exporter + Godot importer (48→64 B) + relight.glsl (unlit additive) in ONE commit (`8356650`). Back-compat (v1→emission=0), default-0 byte-identical render. pytest 163; additivity mutation-proved RED; real-Godot smoke on v1 mirror PASS emission=[0,0]. Buffer layout + MINOR in `docs/decisions.md`. |
| ⏸ | ~~`tasks/2026-07-24-label-v2-segmodel.md`~~ (`label` v2 — open-vocab seg backend) | XL | ⏸ **PARKED 2026-07-25 — reframed.** The classifier→constant-trans chain is scaffolding around a v1 shortcut. `decompose` (GI-GS) ALREADY estimates opaque PBR (albedo/normal/rough); the ONLY gap a classifier addressed is **transmission/translucency**, which standard PBR/seg models don't output. Superseded by the transmission-estimation survey (`docs/decisions.md` 2026-07-25). Revisit only if per-Gaussian transmission needs a labeling assist. |
| ~~1~~ | ~~`tasks/2026-07-24-label-material-classifier.md`~~ (`label` stage — material classifier, heuristic v1) | M | ✅ **SHIPPED v0.28.0 (2026-07-24, planner-verified GREEN).** `stages/label.py` height+color classifier + `STAGE_ORDER` slot + export preserves labels + `transmission 4=opaque` + `schema.LABELS 4:opaque` (no version bump). pytest 155; gate 3 (pot-must-not-glow) mutation-proved RED; 2 BLOCKERs caught+fixed by the panel (run.py with_decompose on label; relight_smoke label>4). Commits `1663891`+`12ae0e3`. **Next = owner payoff run** (`--stages label,export,transmission` on heroes+cactus → eyeball histograms → threshold-tune vs SAM v2). |
| ~~1~~ | ~~`tasks/2026-07-23-vply-cleanup-roundtrip.md`~~ (.vply + cleanup round-trip) | M | ✅ **SHIPPED v0.27.0 (2026-07-23, planner-verified GREEN).** (A) `.vply` unify, (B) baseline-refresh helper, (C) `relight_to_vanilla.py`. pytest 149; guard intact. Commit `7b94a5d`. Owner GPU step DONE 2026-07-24: both cleaned heroes re-decomposed → relightable `asset.vply` + transmission `trans=0.5` (`9f7b5ec`). |
| ~~1~~ | ~~`tasks/2026-07-12-docs-guide.md`~~ (pipeline guide + core docstrings) | S | ✅ **SHIPPED v0.26.0 (2026-07-23, planner-verified).** NEW `docs/pipeline.md` (clip → asset → Godot, M1 reproducible from the guide alone) + README "## Docs" + `gaussmath.py` docstring. Panel caught+fixed a BLOCKER (M0 `smoke_test.gd` → `relight_smoke.gd` for the `.relightply` data gate) + a MAJOR (pre-flip `env_sh.json` → post-flip `asset_env_sh.json` mirror) + 2 MINOR. pytest 141; guide claims source-checked. `docs/2026-07-23-handoff-docs-guide-v0.26.0.md`. |
| ~~1~~ | ~~`tasks/2026-07-19-splat-studio-hygiene.md`~~ (Splat Studio followups #2+#3+#4 + %g) | S–M | ✅ **SHIPPED v0.25.2 (2026-07-22, planner-verified).** Op-key `id`/`target` alias (`_op_target_id` in `scatter_core.gd`), `resync_materials` `is_queued_for_deletion` guard (`carpet_loader.gd`), smoke log/test honesty (per-check OK-print gating, `!is_inside_tree()` spam killed via async `_check_resync`, middle-variant erase coverage) + `%g`→`%.4f`. Two new gates mutation-proven red→green in the MAIN tree; pytest 141. `docs/2026-07-22-handoff-splat-studio-hygiene-v0.25.2.md`. |
| ~~1~~ | ~~`tasks/2026-07-19-paint-cross-dab-spacing.md` (Splat Studio follow-up #1)~~ | S | ✅ **SHIPPED v0.25.1 (Kimi K3 alt-model eval #2, planner-verified).** One stroke-wide SpatialHash threaded through the paint branch (`shared_grid` param) — repro 28 violating pairs → 0 (32→19 instances); new `_check_paint_poisson` gate mutation-proven red→green; pytest 141. `docs/2026-07-19-handoff-paint-cross-dab-v0.25.1.md`. |
| ~~1~~ | ~~`tasks/2026-07-18-splat-studio.md` (M4 task 4 — Splat Studio)~~ | XL | ✅ **4a CORE SHIPPED v0.25.0 (GLM-5.2, Claude-verified).** `scatter_core.gd` toolkit + op/stroke model + `CarpetLoader.resync_materials` + `splat_studio_smoke.gd` (mutation-proven gate) + 4b Fill/Stamp. No BLOCKER/MAJOR from the 4-lens panel; smoke/carpet_smoke/carpet_perf PASS, pytest 141. Follow-ups (Paint cross-dab spacing [borderline-MAJOR] + gate gap, id/target drift, resync queue_free guard, log hygiene, viewer wiring, rest of 4b belt) → **`tasks/2026-07-19-splat-studio-followups.md`**. Banner on the task file. |
| — | **`tasks/2026-07-19-splat-studio-followups.md`** (Splat Studio residuals #2–#6) | S–M | #1 (Paint cross-dab) → SHIPPED v0.25.1. #2–4 (op-key drift, resync queue_free guard, log hygiene) → batched + SHIPPED v0.25.2. **Remaining #5/#6 = owner-attended 4b (viewer wiring + rest of belt) — NOT unattended-factory work.** |
| — | M4 tasks 5 (cleanup-select) / 6 (Blender addon) | M+M | Task 5 = owner-attended WYSIWYG; task 6 needs a headless-blender tooling check first. After Splat Studio follow-ups. |
| ~~—~~ | ~~**M4 task 3b — REAL perf measurement (GPU one-shot)**~~ | S | ✅ **DONE 2026-07-18 (owner-greenlit).** Verified true 1080p on the 3090: **budget carpet 1.45M = 277 fps (4.6×)**, full 2.4M hero = 180.6 fps — ≤1.5M budget clears 60fps with wide headroom. Minted stride-14 variants via `clean_relight.py`; found+fixed a harness resolution defect mid-run (**hotfix v0.24.1**). `docs/2026-07-18-perf-3b-findings.md` |
| ~~1~~ | ~~`tasks/2026-07-18-m4-carpet-authoring.md` (task 3a — perf harness)~~ | M | ✅ **SHIPPED v0.24.0 (run #14, 2026-07-18).** `godot/relight/tools/carpet_perf.gd` — deterministic union-AABB orbit, prints `CARPET_PERF count/frame-ms/fps` + a `PERF_FPS_MIN` (60) assert-scaffold. **DoD = the tool + a STRUCTURE self-check** (`CARPET_PERF_RESULT` = load/parity/count only); the fps gate enforces (nonzero exit) **only on a real display**, so headless never fabricates a number (MINOR fix: perf miss drives exit code alone, sentinel stays structure-only, so 3b tells "harness worked" from "perf passed"). Additive-only; GDGS/loader/relight_pass untouched. Real measurement = **task 3b** (above). `docs/2026-07-18-handoff-run14-carpet-perf.md` |
| ~~1~~ | ~~`tasks/2026-07-13-normal-quality.md` (STEP 2)~~ | M | ✅ **SHIPPED v0.13.0 (run #5, 2026-07-15).** D5 fix = k-NN normal smoothing folded into `decompose` (decompose-side, not export — reuses the trusted held-out-PSNR gate). Opt-in `--smooth-normals-iters` (default 0 = no-op). Real re-decompose of pxl_144634: PSNR −0.11 dB, shimmer 48.77 (−75%), coherence 0.579→0.922. **Fix is default-OFF ⇒ built/mirrored viewer asset UNCHANGED — rollout = filler slice 5 (now unblocked).** `docs/validation-normal-quality-step2-2026-07-15.md` |
| ~~2~~ | ~~`tasks/2026-07-14-lighting-stability.md`~~ | M | ✅ **SHIPPED v0.14.0 (run #6)** — repeatable 10/10 gate, 53 conditions, fault-injection-proven checks. Follow-on = quality-pass slice 7 (shimmer baseline table). `docs/validation-lighting-stability-2026-07-15.md` |
| ~~1~~ | ~~`tasks/2026-07-15-relit-energy.md`~~ | S–M | ✅ **SHIPPED v0.15.0 (run #7, 2026-07-16).** DC-normalized the env-SH ambient (unit sphere-mean) + scaled by the ambient slider in `relight.glsl`/`set_env_sh`; the ~4× "bloom" is gone. Panel green (correctness+regression+flow-verifier); render_matrix 10/10 on the 3090, `\|env-flat\|=0.00014`. **Remainders:** planner adds the D4-runtime note to docs/decisions.md; owner eyeball (V toggle = subtle shape/tint, not an energy jump). `docs/2026-07-16-handoff-7-run7.md` |
| ~~2~~ | ~~`tasks/2026-07-15-normal-sign-consistency.md`~~ | M | ✅ **SHIPPED v0.16.0 (run #7, 2026-07-16)** — sign-consistency INFRA (init+post-solve camera-hemisphere orient, sign-aware smoothing) + a density-invariant **fail-closed** multi-scale gate. Suite 107; verified across 3 fix/verify cycles (caught 2 gate fail-opens). **Efficacy on real foliage UNPROVEN** — camera-orient resolves only the along-view component; ~17–49% synthetic residual at grazing normals → gated on the scheduled re-decompose (**D6**, fail-closed). `docs/2026-07-16-handoff-7-run7.md` |
| ~~1~~ | ~~`tasks/2026-07-16-grazing-normal-resolver.md`~~ | M–L | ⚠️ **PARTIAL v0.18.0 (run #9)** — resolver infra + both gate-defect fixes SHIPPED (FATAL → exit 3; refused metrics → sidecar; both proven twice in production); **the D6 hybrid itself REFUTED on real foliage (~30% balance-invariant floor) → reopened as D7**. Assets untouched (fail-closed). Banner on the task file |
| ~~1~~ | ~~`tasks/2026-07-17-sign-agnostic-prototype.md`~~ | S–M | ✅ **SHIPPED v0.19.0 (run #10). D7 DECIDED = KEEP SIGNED** (owner eyeball 2026-07-17 overrode the sign-agnostic consensus; DECISIONS D7). Sign modes remain diagnostic tools |
| ~~1~~ | ~~`tasks/2026-07-17-m3-transmission.md`~~ | M | ✅ **CODE SHIPPED v0.20.0 (run #11, 2026-07-18).** New `transmission` stage (v1 constant-per-label trans, leaf/grass→0.5 default, bark/ground exactly 0; non-vacuous landed-assignment gate) + runtime backlit A/B (`back_lobe`, binding-5 `meta.w`: mode 0 shipped `dot(−N,L)` wrap byte-identical default, mode 1 sign-robust Frostbite phase; viewer key **T**). Suite 120 ✓, panel green. JAX contributor lane had NOT landed → factory built the torch/numpy fallback per the task's clause. **MILESTONE ACCEPTANCE still owner-gated** → see Parked. `docs/2026-07-18-handoff-run11-m3-transmission.md` |
| — | **demo/gif regen (NOW gated on the M3 a/b pick)** | S | Slice 4 fixed render_orbit/render_sparkle orientation (v0.19.1) → regenerate the demo video + README gif on the grounded/smoothed/energy-calibrated/D7-signed hero, **now showing M3 backlit glow**. Sequence AFTER the owner picks the a/b backlit formula (run #11 handoff remainder #4) — the fireball money-shot is a direct input to that call (formula (a) inherits the D7 ~30% wrong-sign mis-glow; (b) avoids it). Visible payoff |
| — | **sandbox / viewer A/B (planner tooling, stage 1 DONE 2026-07-17)** | M | Facing-debug overlay (key G, binding-5 meta.z) + light-from-below (sun el −1.55..1.55 + gimbal guard + key 6) + clickable A/B panel (toggles + az/el/energy/amb sliders + sign/dbg dropdowns) + WASD/arrows fly-through. Gates green, signed byte-identity held. **STAGES 2–3 (unbuilt, speced in the design workflow):** controlled synthetic known-orientation scene (dial wrong-sign fraction, A/B vs GT, two-sided grass) + numeric single-splat inspector. Overlaps `synthetic-plant-gt` (shared synthetic-GT substrate) |
| — | **weird-shadow diagnostic (owner report 2026-07-17, cheap)** | S | Owner: "weird shadows in sun az 180–359°." Planner hypothesis = sign-domain clustering when the sun swings to the back hemisphere. Self-check via G→N.L overlay sweeping az; if magenta blooms in 180–359 = the known D7 property, if uncorrelated = a real new bug (then investigate). Also: floater/tall-grass dark streaks = dot(N,L)<0 (same sign artifact) + stray floaters → floater half fixed by quality slice 6 opacity prune |
| ~~3~~ | ~~`tasks/2026-07-15-flashlight-orb.md`~~ | M | ✅ **SHIPPED v0.17.0 (run #8, 2026-07-16)** — camera point/spot + engine-lit reference orb; per-splat world pos added to OUR material buffer (32→48 B, no PLY/GDGS change); light params in a binding-5 UBO = the N=2–4 fireball extension point. Frame cost within noise @ 2.4M. **REMAINDER: owner F/O eyeball** (acceptance gate). `docs/validation-flashlight-orb-2026-07-16.md` |
| — | `tasks/2026-07-12-pixel5-variants.md` (**NOT this scoped run**) | M–L | **Run as a SCHEDULED overnight/idle one-shot** (validation-tier rule — full pipeline per clip, hours; run #6 handoff). D2 note: heroes keep full count; the 500k + opacity-0.02 budget applies to VARIANT exports (M4 carpet blocks). Decompose fresh with `--smooth-normals-iters 2` — **prefer AFTER Ready #2 ships so variants inherit sign-consistent normals**. **Drift (run #11): `--stages all` now APPENDS `transmission`** → an end-to-end rebuild yields leaf `trans=0.5` assets (`metrics_transmission.json` supersedes `metrics_export.json`'s trans=0). Intended M3 direction; and since export currently labels every Gaussian leaf(2), the WHOLE variant becomes trans=0.5 until a real `label` stage lands — fine for all-foliage clips |
| — | **recurring-quality-pass slice 5 — asset rollout DONE** | S–M | pxl_144634 (planner, reconcile #5) + pxl_131945 (factory run #6, rode the gate: −0.50 dB, headroom 0.48 — owner eyeball pending, trivially reversible via `.bak` + `git checkout` of 4 JSONs). **REMAINING: demo/gif regen — gated on slice 4** (the −180°Z sweep of the 4 remaining render tools). Doc-drift note: export docstring usage omits the required `--in` in the from-decompose example |
| — | **quality-pass slice 7** | S | per-condition **shimmer BASELINE table** (gaussian_twinkle over short orbit bursts at 3–4 matrix corners) — the de-scoped lighting-stability remainder, baseline-only, never a gate |
| ~~—~~ | ~~**quality-pass slice 6 (aesthetic splat cleanup)**~~ | S | ✅ **SUPERSEDED + DONE (2026-07-24) by the SuperSplat round-trip** — instead of export's prune flags, the owner cleaned both heroes interactively in SuperSplat (pxl_144634 −42%, pxl_131945 −50%), then re-decomposed via the v0.27.0 baseline-refresh path → cleaned relightable `asset.vply`. Owner eyeball: "gorgeous" (2026-07-24, DECISIONS D7 note f). Masked PSNR healthy (20.7/23.3); full-frame drop = background pruned, object intact. `9f7b5ec`. |

**Shipped in the 2026-07-12 factory runs (banners on task files):** ingest-stage (v0.2.0),
code-hardening (v0.3.0), smoke-loop (v0.4.0), perf-budget (v0.5.0), **M2a relight-runtime
(v0.6.0)**, **M2b decompose A/B/C (v0.7.0)**. See `docs/2026-07-12-handoff.md` + `-handoff-2-M2.md`.
**Run #3 (2026-07-12):** M2b phase D (v0.8.0), env-SH runtime (v0.9.0), relight-orbit video (v0.10.0)
— `docs/2026-07-12-handoff-3-run3.md`. **Run #4 (2026-07-14):** ground-alignment (v0.11.0),
normal-quality diagnosis / D5 step 1 (v0.12.0) — `docs/2026-07-14-handoff-4-run4.md`.
**Run #5 (2026-07-15):** normal-quality D5 fix / step 2 (v0.13.0); lighting-stability harness
drafted WIP (6/10 checks pass, 4 harness fixes pending) — `docs/2026-07-15-handoff-5-run5.md`.
**Run #6 (2026-07-15):** lighting-stability finished to 10/10 (v0.14.0) + pxl_131945 D5 rollout.
**Run #7 (2026-07-16):** relit-energy env-SH energy calibration (v0.15.0) + normal-sign infra +
fail-closed multi-scale gate (v0.16.0; efficacy gated on the D6 re-decompose) —
`docs/2026-07-16-handoff-7-run7.md`.
**Run #8 (2026-07-16):** flashlight-orb point/spot + reference orb (v0.17.0).
**Run #9 (2026-07-16):** grazing-normal resolver infra + gate-defect fixes (v0.18.0; D6 hybrid
REFUTED on real foliage → reopened D7).
**Run #10 (2026-07-17):** D7 sign-agnostic prototype (v0.19.0) + slice-4 orient fix (v0.19.1);
**D7 DECIDED = KEEP SIGNED** (owner eyeball).
**Run #11 (2026-07-18):** MILESTONE M3 transmission CODE (v0.20.0) — constant-per-label trans
stage + runtime backlit A/B; runtime stack now feature-complete in code —
`docs/2026-07-18-handoff-run11-m3-transmission.md`.
**Run #12 (2026-07-18):** GDGS fullscreen/zoom tile-dropout fix (v0.21.0) — resolution-aware
radix-sort pair buffers (3-file logged vendored diff); empirical proof 794 holes→0, 3.3× headroom
(`docs/2026-07-18-gdgs-tile-dropout-validation.md`). Our relight pass exonerated. **Upstream PR
parked pending owner cross-validation.**
**Run #13 (2026-07-18):** MILESTONE M4 spine — `RelightPass.set_materials_multi` +
`carpet_loader.gd` (v0.23.0) + `clean_relight.py` splat-cleanup/variant decimator (v0.22.0). The
multi-variant material-concat coupling (shader `materials[si.y]` ↔ registry first-seen order)
verified on all hard cases (B-first / interleaved / declared-unused / shared-path); all-or-nothing
fail-closed load. NEW finding → **D9** (mixed-scene buffer ownership) —
`docs/2026-07-18-handoff-run13-m4-spine-decimator.md`.
**Run #14 (2026-07-18):** M4 **task 3a** — `carpet_perf.gd` frame-time HARNESS (v0.24.0):
deterministic union-AABB orbit, `CARPET_PERF count/frame-ms/fps` + `PERF_FPS_MIN` scaffold; DoD =
tool + structure self-check (headless never fabricates fps; the gate enforces only on a real
display — MINOR fix separated the structure sentinel from the perf exit code). Additive-only.
Real ≥60 fps measurement = task 3b (scheduled GPU one-shot). `docs/2026-07-18-handoff-run14-carpet-perf.md`.
**Task 3b + hotfix v0.24.1 (2026-07-18, planner/owner, out-of-band from the factory):** executed the
real perf one-shot (owner-greenlit DISPLAY=:0) — **1.45M budget carpet = 277 fps, 2.4M hero = 180.6
fps, verified 1080p, ≤1.5M budget clears 60fps by 4.6×**. Mid-run found+fixed a harness resolution
defect (window landed 1152×648 not 1080p) → v0.24.1 (screen placement + `window_set_size` + true-size
readback gate; headless byte-identical). `docs/2026-07-18-perf-3b-findings.md`.
**Splat Studio 4a — v0.25.0 (2026-07-19, GLM-5.2 worker + Claude finalize):** M4 task 4 core —
`scatter_core.gd` toolkit + op/stroke model + `CarpetLoader.resync_materials` + mutation-proven
`splat_studio_smoke.gd` + 4b Fill/Stamp. First scoped ALT-MODEL run: GLM-5.2 built it, died on a
provider limit pre-ritual, Claude verified (4-lens panel, no BLOCKER/MAJOR) + finalized. Follow-ups →
`tasks/2026-07-19-splat-studio-followups.md`. `docs/2026-07-19-handoff-splat-studio-glm.md`.

## Filler — anytime, parallel-safe

> **NOT for the 2026-07-18 scoped Splat Studio run** — see the directive at the top of Ready. These
> resume as normal filler after the scoped run.

- `tasks/recurring-quality-pass.md` — **recurring** code-quality / structure / doc-drift sweep
  (owner mandate 2026-07-12). One bounded pass per pickup; banner with date; never "done".
  Seeded slices: (1) ~~broken `single_asset.tscn`~~ FIXED in v0.6.0; (2) **root-cause the
  train_base.ply silent clobber** found in run #3 (a 48k init-only model overwrote the 2.39M
  asset while metrics still claimed 2.39M — guarded now by a baseline consistency check, but
  the writer is unidentified: suspect list = interrupted re-run, --steps smoke leftover
  writing to tracked assets/built, or an out-root default regression; check shell history +
  `.smoke/`/`.perf/` out-root code paths); (3) M2a MINORs (data gate should verify
  material-buffer CONTENTS; render gate analytic-shading check); (4) **neutralize GDGS's
  conditional −180° Z node default in every `.relightply`-loading tool** (render_orbit,
  render_sparkle, relight_render_gate, render_probe if applicable — NOT render_foliage, which
  renders vanilla plys and needs the correction): set `transform = Transform3D.IDENTITY`
  AFTER `add_child`, per the D3 rule; `relight_controller.gd` already fixed 2026-07-14 (the
  correction flipped the grounded asset upside down — owner report). MUST land before any
  demo/gif regen on grounded assets; (5) **regen the demo video + README gif on the grounded
  asset** (orientation owner-confirmed level 2026-07-14) — after slice 4, ideally after
  Ready #1 ships so the footage shows smoothed normals.
- `tasks/2026-07-12-docs-guide.md` — `docs/pipeline.md` walkthrough (clip → asset → Godot)
  + core docstrings + README "Docs" section. Acceptance: a fresh reader reproduces M1 from
  the guide alone.

## External — contributor lane (NOT factory work unless the owner reassigns)

- `tasks/2026-07-12-jax-transmission.md` — M3 `transmission` stage implemented in **JAX**
  (owner's friend). Phase 1 (fitting core + golden test, own `env-jax.yml`, file contract)
  can start now; phase 2 (real assets) gated on M2b. The factory does NOT take this row;
  if M3 arrives and the contribution hasn't, the planner re-decides.

## Parked — owner-gated (NOT factory work; the owner/planner executes these)

- **GDGS upstream report/PR (owner postponed 2026-07-18)**: the v0.21.0 tile-dropout fix is
  validated (794 holes→0), and `docs/2026-07-18-gdgs-tile-dropout-report.md` already doubles as a
  paste-ready issue/PR to `ReconWorldLab/godot-gaussian-splatting`. Owner wants to **cross-validate
  it themselves before any external filing** — hold until the owner reviews and green-lights. External
  action (public issue/PR) regardless, so never factory work.
- **M3 acceptance — hero re-export + a-vs-b eyeball (THE milestone gate, run #11)**: (1) re-export
  the heroes with nonzero leaf trans (in-place overwrite was classifier-blocked in the factory →
  owner runs it; exact loop in `docs/2026-07-18-handoff-run11-m3-transmission.md` remainder #1);
  (2) viewer: pose **5** (backlit) + Transmission ON + key **T** to switch (a) `dot(−N,L)` wrap ↔
  (b) Frostbite phase — does backlit glow read right, which formula wins? `wrap_power` live-tunable
  (`,`/`.`), `TRANS_DISTORT=0.3` shader const. (3) GPU backlit render check (sun az≈180, needs
  `DISPLAY=:0`). The a/b pick then unblocks the demo/gif regen. Default `trans=0.5` for leaf is a
  starting strength — owner may want it dialed before the demo regen.
- **synthetic-plant-gt (owner idea 2026-07-17, `tasks/2026-07-17-synthetic-plant-gt.md`)**:
  Blender L-system plant (two-sided leaves, distinct adaxial/abaxial materials) → multi-view
  render under known sun → reconstruct via our pipeline → per-splat GT sign by nearest-face.
  The synthetic-ground-truth substrate the D7 sign-recovery research (M-0/M-C) needs + stage-2
  sandbox geometry. blender-mcp installed. Planner/owner track (interactive Blender), NOT the
  factory. SCOPED — confirm approach (which L-system, photorealism bar) before a Blender
  session (rabbit-hole risk). HIGH strategic value.
- **unreal-port (ON HOLD, owner 2026-07-14)**: future Unreal Engine implementation of the
  relight runtime, positioned as an **Epic MegaGrants candidate** (owner: "why not eventually").
  No work, no research until the owner reopens. The runtime contract is engine-agnostic by
  design (extended PLY + one compute shading pass); Godot stays the demo host. When reopened:
  M4 carpet footage is the natural centerpiece of a MegaGrants application.
- **data-release**: ⚠️ **clips embed GPS location + device tags — STRIP metadata
  (`ffmpeg -map_metadata -1 -c copy`, and exiftool the 4K JPG) before ANY public upload.**
  Attach `datasets/pixel4/PXL_20260711_144634633.LS.mp4` (~37 MB) as a
  GitHub Release asset + a README "Data" note, so M1 is reproducible. Deferred by owner;
  requires a remote write (`gh release`), which the factory's `allow_push: false` guard
  forbids by design. Data excluded from git for SIZE only (footage is the owner's; cactus
  samples are CC0).

## Gated — do NOT start (named gate must open first)

| Task | Gate |
|------|------|
| M3 — transmission (backlit grass/leaf glow + UI toggle) | M2 `decompose` shipped ✓ + normal-quality step 2 (Ready #1) — spec when both land |
| M4 — carpet (instanced blocks, 5–15 variants, hit 60fps@1080p). **Owner vision (2026-07-13): whole-scene coverage with distance-based splat decay (LOD) — challenges hero million-poly models; foliage "brushes". LOD = M4 stretch row when the gate opens.** **Demo north star (owner 2026-07-15, "Moon Stone Meadow" — doc in owner's HOME, not this repo): the M4 meadow doubles as the release-demo scene; day→night dusk lerp + player-cast fireballs. Implies NEW runtime rows when gate opens: point-light support in the relight pass (currently one directional; per-splat L dir + falloff, bounded N lights), touch-trigger + day/night state. Both day and night phases MUST run the relightable shader (honesty constraint)** | M2 shipped ✓ + asset variants ready (pixel5, Ready #3) |
| M5 — wind (shared noise field) + mode-B basis blend (stretch). Moon-Stone demo polish (fireball arcs, dusk sky) lands here if M4 ships lean | M4 shipped |

## Grooming rules
Planner re-ranks after each factory run + banners; a row leaves this file only by shipping
(banner) or being explicitly parked. If the factory finds the top row blocked in practice, it
takes the next and records why in its wrap-up. M3–M5 get their own `tasks/<date>-*.md` specs
when their gate opens.
