> **STATUS (2026-08-14): RESIDUALS SHIPPED as v0.32.0** — items **A** (`carpet_loader.gd`
> `String()`→`str()` crash fix + TYPE GUARD), **6** (realpath metrics-out gate), **8**
> (`--allow-shortfall` opt-in + `shortfall` sidecar field), **5** (Blender operator `region`
> block). Suite 281 → **298**; 5/5 Godot smokes PASS; build gate `SMOKE OK`. The adversarial
> panel (correctness + fail-closed + regression + flow-verifier) returned no BLOCKER/MAJOR; its
> 2 MINORs (a `str({})` comment typo; a Python↔Godot `str()` mirror gap that let `validate_doc`
> accept a non-string id the loader refused) were FIXED by a TYPE GUARD in both validators.
> **REMAINDERS still OPEN:** items 12/13 + notes 9/11 (documented standing notes, not code);
> D11 (owner call). **NEW seed:** the same `String()`-on-doc hazard class also lives in
> `scatter_core.gd` / `splat_studio.gd` (item A was loader-scoped per the queue) — a future task.
> **Two process incidents disclosed:** (1) a panel judge's in-tree mutation proof reverted
> `carpet_loader.gd` mid-panel and wasn't restored — caught via the stop_gate's file-count drop
> 6→5, restored by hand, `git diff --stat` re-verified; new discipline = re-check tree integrity
> after every panel round. (2) the fix implementer hit an API usage limit mid-MINOR-pass; the
> orchestrator completed + verified directly (the loader-side mutation proof IS the gate, by
> construction). See CHANGELOG [0.32.0] + `.dark-factory/verdicts/current.json`. The v0.31.0
> banner below remains authoritative for items 1/2/3/10.

---

> **STATUS (2026-08-04): SHIPPED as v0.31.0** — items **1, 2, 3, 10** only, after **three fix
> cycles**. Suite 262 → **281**; `carpet_smoke` / `splat_studio_smoke` / `carpet_perf` /
> `relight_smoke` / `smoke_test` PASS; build gate `SMOKE OK`; 6/6 + 10/10 concurrent studio smokes
> clean. Read the CORRECTION notes under each item, not the first-cut claims — the panel refuted the
> headline claim of items 1 and 10, and the orchestrator re-verified the BLOCKER and both MAJOR
> predicates by hand.
> **REMAINDERS (planner/owner, NOT shipped):** items **5, 8, 12, 13** and notes **9, 11** remain
> OPEN and untouched; items **4 + 7 are SUBSUMED** by item 10. **D11 is still the owner's call.**
> Known-and-disclosed residuals: a carpet a human hand-places at a `*.metrics.json` name is still
> overwritable (the exporter can no longer create that precondition); two concurrent exports of the
> SAME carpet stem still race; the Blender UI operator yields the append-branch sidecar
> (`meadow.json.metrics.json`) and never names it; `carpet_loader.gd:153/:186` still use the
> `String()` constructor on doc-controlled values (a hard SCRIPT ERROR on a wrong-TYPED header →
> `load_carpet` returns an empty dict; callers fail closed by accident, with an empty diagnostic);
> and the per-process gate's regex is still bypassable by a split literal (`"user:" + "//x.json"`),
> documented beside its four other known bypasses.
>
> ✅ **SCOPED RUN IMPLEMENTED (2026-07-29): items 1, 2, 3, 10 DONE** — then FIX PASS applied after a
> 4-member adversarial panel found 1 BLOCKER + 3 MAJORs in it (1 not-injective + deleted-refusal
> sidecar derivation, an emitter/loader mirror that blessed docs the loader refuses, a frame-keyed
> item-1 guard that left the destroy live for godot-frame instances-only carpets, and a gate harness
> with no per-process fixtures). Every DONE note below carries the CORRECTION; read those, not the
> first-cut claims. Awaiting planner verification.
> Suite 262 → 266 → **278 passed**; `carpet_smoke` / `splat_studio_smoke` / `carpet_perf` /
> `relight_smoke` / `smoke_test` all PASS.
> Items **4 and 7 are SUBSUMED by item 10** (marked below, not implemented separately).
> Items 5, 6, 8, 12, 13 and notes 9, 11 remain OPEN and untouched; **D11** is still the owner's call.
> Gates added (each mutation-proven RED — mutations listed in the implementer report):
> - item 1 → `splat_studio_smoke.gd::_check_foreign_frame_fail_closed` + 6 new `_check_hostile_json` rows
> - item 2 → `carpet_smoke.gd::_test_missing_yaw_scale` / `_test_duplicate_variant_ids` /
>   `_test_empty_instances`, plus `test_blender_carpet_export::test_empty_carpet_load_LOGS_a_warning`
>   (the WARNING itself, which GDScript cannot observe about itself)
> - item 3 → `test_blender_carpet_export::test_carpet_perf_user_paths_are_ALL_per_process`
> - item 10 → `test_carpet_export_core::test_sidecar_is_named_after_the_carpet` +
>   `test_TWO_carpets_in_ONE_directory_get_TWO_distinct_sidecars`
> Gates added by the FIX PASS (each mutation-proven RED — mutations in the implementer report):
> - item 1 (the real predicate) → `splat_studio_smoke.gd::_check_instances_only_fail_closed`
> - item 2 (the emitter mirror) → 4 new `test_validate_doc_catches_every_broken_field` rows;
>   the empty-carpet warning gate extended to assert it does NOT fire for a REFUSED doc
> - item 3 (gate integrity) → `test_blender_carpet_export::test_splat_studio_user_paths_are_ALL_per_process`
> - item 10 → `test_carpet_export_core::test_the_sidecar_derivation_is_INJECTIVE` +
>   `test_a_carpet_named_like_a_SIDECAR_is_refused_and_SURVIVES` (the deleted rows, restored as a
>   refusal) + `test_TWO_carpets_in_ONE_directory_get_TWO_distinct_sidecars` parametrized onto the
>   same-stem pairs + `test_export_sidecars_are_GITIGNORED`
> NOT done by the implementer (orchestrator owns the release ritual): `VERSION` bump + `CHANGELOG.md`.
>
> ⟢ **PLANNER-VERIFIED GREEN (2026-08-04):** re-ran in the MAIN tree — pytest 281, five Godot gates
> PASS; the two headline predicates mutation-proven RED→GREEN by hand (item 1: destroy-guard removed →
> `op_count 2→0 / children 2→0 / materials 5→0`; item 10: `.metrics.json` reservation removed →
> `test_a_carpet_named_like_a_SIDECAR_is_refused_and_SURVIVES` RED). Both restored clean. Reconciled
> to `tasks/QUEUE.md` (residuals + the `carpet_loader.gd` `String()` seed → ranked row #1). The
> STATUS banner below is the implementer's and remains authoritative.
>
> 🎯 **SCOPED RUN (2026-07-29): take ONLY items 1, 2, 3, 10 below.** Owner-armed. The reachable
> fail-opens + one net-simplifying rename. Each needs a non-vacuous, mutation-provable gate.
> **IN SCOPE:**
> - **Item 1 (MAJOR)** — Splat Studio must FAIL CLOSED on a non-`godot` frame. `open_doc`
>   (`scatter_core.gd:571`) + `load_from` (`splat_studio.gd:240`) validate `schema` AND `frame`;
>   a `blender_zup` doc handed to Splat Studio refuses LOUDLY (never silently drops instances +
>   re-emits a frame-lying `godot` doc). **Gate:** a real `blender_zup` carpet → Splat Studio
>   load/open refuses (fail-closed), mutation-proven (guard removed → the silent-destroy reproduces).
> - **Item 2** — loader strictness (`carpet_loader.gd`): REJECT duplicate variant ids (loud, no
>   legitimate use — silent wrong-data today); REQUIRE `scale` and `yaw` explicitly (refuse if
>   missing, don't default); `instances: []` stays loadable but LOGS. **Gates:** dup-id refused;
>   missing scale/yaw refused; `instances:[]` logs. Each mutation-proven.
> - **Item 3** — `carpet_perf.gd` `user://` fixtures PID-suffixed (kill the fixed-name race, exactly
>   as `carpet_smoke.gd` already does). **Gate:** no fixed `user://carpet_perf_*` fixture name
>   remains (repo check); perf smoke still PASS.
> - **Item 10** — rename the export sidecar `metrics_carpet_export.json` → **`<carpet-stem>.metrics.json`**
>   (`carpet_export_core.py` + `.gitignore` + `carpet_smoke.gd`/tests that reference the old name).
>   This **subsumes items 4 and 7** (delete/rework them) and makes the out↔sidecar aliasing class
>   STRUCTURAL (two carpets in one dir get distinct sidecars). **Gates:** sidecar name tracks the
>   carpet stem; two carpets in one directory produce two distinct sidecars; existing aliasing +
>   two-phase tests still green (updated to the new name); suite green.
> **OUT OF SCOPE this run:** items 5, 6, 8, 12, 13 (minor/cosmetic/opt-in), items 9 & 11
> (already-documented gate-author notes), and **D11** (owner convention call, `tasks/DECISIONS.md`).
> Do NOT touch GDGS, the PLY schema, or `relight.glsl`. One scoped run; stop for planner reconcile.

# Carpet-contract hardening — cross-producer fail-open + loader strictness asymmetries

**Size/risk:** S–M / medium. **Status:** SEEDED 2026-07-27 by the M4-task-6 verification panel
(NOT started). Every item below was found while verifying `tasks/2026-07-27-m4-blender-carpet-export.md`
and was deliberately left OUT of that task's scope (the task file said "Do NOT touch the Godot Splat
Studio", and the loader items are pre-existing task-1 behavior, not task-6 regressions).

Now that a SECOND producer exists (`blender/splat_carpet_export.py` alongside Splat Studio), the M4
spec's own risk line — *"two producers = schema-drift risk; enforce the instances.json schema version
on load"* — is live and only half-enforced.

## 1. MAJOR — Splat Studio fails OPEN on a `blender_zup` carpet
`godot/relight/scatter_core.gd:571` (`open_doc`) checks neither `schema` nor `frame`;
`godot/relight/splat_studio.gd:240` (`load_from`) reads only `studio.strokes` / `variants` / `region`.

Reproduced (flow-verifier, on a real 10-instance Blender-emitted carpet):
`load_from ok=true children=0 mats=0`, `open_doc ok=true integrity=true` — **all 10 Blender-authored
instances silently dropped**, the Blender-frame `region` adopted verbatim, and `save_to` re-emits:
```json
{"frame": "godot", "instances": [], "region": {"ground_y":0.0,"max":[8,8],"min":[-8,-8]}, …}
```
i.e. an empty carpet **mislabelled as the Godot frame**, with a Blender-frame region inside it. A user
who opens a Blender carpet in Splat Studio and saves has silently destroyed it and produced a
frame-lying document.

**Fix direction:** `open_doc` must validate `schema` AND `frame`, and refuse (or explicitly convert)
anything it cannot round-trip. At minimum: refuse a non-`godot` frame loudly rather than adopting its
region and dropping its instances. Gate: a `blender_zup` doc handed to Splat Studio must fail closed.

**DONE 2026-07-29 — refused, never converted.** `ScatterCore.doc_header_error(doc)` is the single
predicate (schema must equal `SCHEMA`, frame must equal `FRAME`); `open_doc` refuses with
`push_error` and an EMPTY `doc` so no caller can adopt any part of it, and `SplatStudio.load_from`
re-checks it at the entry point where the destroy actually ran. Converting was deliberately NOT
chosen: `carpet_loader.blender_to_godot_pos` is the ONE Blender→Godot site per CLAUDE.md, and a
conversion here would be the forbidden second one. `carpet_loader` still loads and converts these
carpets — the refusal is EDITOR-scoped, and the gate asserts that too.

**CORRECTION (fix pass, same day): the first cut guarded the wrong predicate and the destroy stayed
LIVE for the majority of real carpets.** Keying on `frame` closed only the Blender spelling; a
GODOT-frame **instances-only** carpet has a flawless header, and `open_doc` hardcoded
`integrity: true` on its no-`studio` path, so `load_from` still adopted it. Reproduced by the
flow-verifier on a real 9-instance `perf_carpet_budget.instances.json`: `load_from` true, 0 children,
`save_to` re-emitting `instances: []` — and it also ZEROED the author's live session (ops 2→0,
children 5→0, materials 5→0) before any save, which this task file never predicted. The class is
"anything `carpet_perf` generates or a human hand-authors" (those files are gitignored, not tracked).
Fixed by moving the predicate to REPLAYABILITY: `open_doc` now computes `integrity` honestly on
every path (an empty replay does not match a non-empty `instances[]`) and stays a reader, while
`load_from` REFUSES on `integrity == false` — which also makes the formerly-dead `load_from`
re-check a live, independently mutation-provable guard. Consequence, stated plainly: **Splat Studio
opens only documents it can replay, i.e. ones carrying a `studio` block it authored.** That is not a
capability regression — it never could EDIT a foreign instances-only carpet, it silently destroyed
it. Such carpets remain fully usable through `carpet_loader.load_carpet`. Nothing is converted.
Gate: `splat_studio_smoke.gd::_check_instances_only_fail_closed` (refusal + session/source bytes
intact + `carpet_loader` still loads all 9 + an over-refusal control proving the studio's own saved
doc still loads).

**CORRECTION (round-3 fix pass): the line above — "Splat Studio opens only documents it can
replay, i.e. ones carrying a `studio` block it authored" — OVER-STATED the predicate, and
`load_from`'s refusal on any `integrity == false` shipped that over-statement as code, not just
prose.** An authored `studio` block is NECESSARY for a doc to be replayable; it is NOT SUFFICIENT
for `load_from` to refuse on any disagreement with it. Reproduced: `drift.json` — a doc the studio
itself authored (`build_doc`→`save_doc`) with ONE `instances[0].pos` hand-nudged in the saved file
and the `studio` block untouched and fully replayable — refused to load (`open_doc` reports
`replayed 2, doc holds 2`, i.e. the replay WORKED), even though `_rebuild()` derives instances from
`_ops`/the replay and never reads `doc["instances"]`, so nothing would actually have been dropped.
That made every previously-saved studio doc unopenable the day `apply_ops`/`fill_region`/the RNG
changes — a hard version-lock, not a safety refusal. Fixed by narrowing `load_from`'s refusal to the
ACTUAL destroy condition: refuse ONLY when the replay is EMPTY while the saved `instances[]` is
NON-EMPTY (nothing to replay, so every saved instance would be dropped and an empty carpet written
back — still exactly as fail-closed and atomic as before). The DRIFT case (replay non-empty but
disagreeing with the saved `instances[]`) now LOADS, as at HEAD, but no longer silently:
`push_warning`s that the saved `instances[]` disagrees with the strokes and will be REPLACED by the
replay next time the session saves. `open_doc`'s `integrity` computation is unchanged and still
correct as diagnostics — only `load_from`'s ACTION on a false `integrity` now distinguishes the two
predicates. Gate: `splat_studio_smoke.gd::_check_drifted_studio_doc_loads_and_warns` (loads, ops
+children restored from the replay) +
`test_blender_carpet_export::test_splat_studio_drifted_instances_logs_a_warning` (the warning,
which GDScript cannot observe about itself), both mutation-proven in both directions: reverting to
refusing on any `integrity == false` turns the new drift row RED; widening the refusal to also
accept an empty-replay-with-instances doc turns the existing `_check_instances_only_fail_closed`
row RED.

## 2. Loader strictness asymmetries (pre-existing; producer refuses, loader accepts)
`godot/relight/carpet_loader.gd`. Each is a hand-edited/foreign-doc path — the Blender emitter and
Splat Studio both refuse these, so they only bite an author editing JSON by hand.
- **Missing `scale`/`yaw` silently defaulted** (`inst.get("scale", 1.0)`): `ok=true`, scale 1.0 / yaw 0.
- **`instances: []` loads OK and WIPES the material buffer** (`_material_count` 5→0). The producer
  refuses to emit a zero-instance carpet; the loader accepts one and clears global relight materials.
- **Duplicate variant ids: last-write-wins, silently wrong data.** Two `variants[]` entries sharing an
  id → the doc loads and renders the WRONG variant's splats for that id (verified: `leafy` got
  `grassy`'s data). Documented in the loader; the emitter rejects it.

**Decide per item:** tighten the loader (risk: breaks a hand-authored carpet someone relies on) vs
document as contract-author's responsibility. Recommendation: reject duplicate ids (no legitimate use)
and require `scale`/`yaw` explicitly; leave `instances: []` as-is but make it log.

**DONE 2026-07-29, exactly as recommended.** Dup ids and absent `yaw`/`scale` are loud `_err`
refusals (atomic — 0 nodes parented, `RelightPass` untouched); `instances: []` still loads and now
`push_warning`s that it CLEARS the global material buffer. Both in-repo carpets
(`godot/gs_assets/perf_carpet_{baseline,budget}.instances.json`) and every producer-emitted doc
already carry `yaw`+`scale` and unique ids, so nothing in the project regressed.

**CORRECTIONS (fix pass, same day):**
- The **emitter mirror was NOT actually symmetric**: `carpet_export_core.validate_doc` read
  `yaw`/`scale` with defaults, so an instance carrying NEITHER key returned `[]` — the export wrote
  the carpet, flipped its sidecar GREEN and printed PASS for a doc the newly-strict loader REFUSES,
  falsifying that function's own "anything this accepts the loader accepts" docstring. Presence is
  now a `validate_doc` problem, mirroring the loader field for field (4 new rows in
  `test_validate_doc_catches_every_broken_field`).
- The zero-instance warning claimed PROVENANCE it cannot know ("both producers refuse to emit a
  zero-instance carpet, so this doc was hand-authored" — also the seeded line above). FALSE: Splat
  Studio's own autosave emits one whenever a committed op list expands to zero instances
  (`commit_fill` → `_rebuild` → `build_doc` → `load_carpet`). Reworded to state only what it did.
- The warning also fired BEFORE the dup-id refusal could return, so it could claim it "CLEARS the
  global material buffer" for a document that was then rejected and cleared nothing. It now fires
  only once the load is committed; gated from pytest (no warning may name the refused doc, and the
  accepted one must still be named so the check cannot pass vacuously).

## 3. MINOR — `carpet_perf.gd` has the `user://` fixture race that `carpet_smoke.gd` just fixed
`godot/relight/tools/carpet_perf.gd` writes fixed `user://carpet_perf_tiny_a/b.vply`. Same class of
bug as the reproduced `carpet_smoke` collision (concurrent runs overwrite each other's fixtures
mid-parse → spurious RED). Fix: PID-suffix them, exactly as `carpet_smoke.gd` now does.

**DONE 2026-07-29.** All FOUR of its `user://` scratch paths (`tiny_a.vply`, `tiny_b.vply`,
`tiny.json`, `hero.json`) are now `var … % _pid`, and `_finish` removes this run's files so they no
longer accumulate one set per invocation. The gate is `carpet_smoke`'s own structural check,
factored into `_assert_every_user_path_is_per_process(gd_name, min_occurrences)` and applied to
BOTH harnesses — so all six live bypasses that gate has already survived are inherited verbatim
rather than re-derived weaker.

**EXTENDED (fix pass, same day) — `splat_studio_smoke.gd` had this bug in its most damaging form.**
It carried ZERO per-process suffixing (no `OS.get_process_id()` at all, ~14 fixed `user://` paths,
four of them added by this run) while item 1's own mutation proof byte-compares two saves through a
FIXED `user://_ss_foreign_after.json` — and this ONE launcher run concurrently with itself is enough
to let a mutant read a clean run's bytes, so item 1's gate could go GREEN with the destroy present. A
gate's own fixtures must be per-process or the gate is not evidence. All its scratch paths now route
through `_scratch_json` / three PID-suffixed `TINY_*` vars, `_finish` removes them, and the same
structural check is applied as a THIRD harness (`min_occurrences=5`).

**ROUND-2 CORRECTION + residue (2026-08-04):** the sentence above originally said "pytest launches
this harness too" — false; `test_blender_carpet_export.py` never subprocesses `splat_studio_smoke.gd`,
it only reads the file as TEXT for the structural gate. Corrected in both the task prose and the two
places that repeated it (`splat_studio_smoke.gd`'s own top-of-file comment, and this structural
gate's docstring in `test_blender_carpet_export.py`) — G3 in the round-2 fix-pass spec.

Round-2 also found the PID-suffixing above had missed PRODUCT code sharing the same `user://`
directory: `godot/relight/splat_studio.gd::_rebuild`'s scratch autosave
(`user://splat_studio_autosave.json`) was still a FIXED, machine-wide name, and — because every
commit in every live Splat Studio session funnels through it — this is what actually caused the
concurrent-run flakiness the judge measured (1/6, 5/10, 2/3 spurious failures), landing INSIDE the
very refusal gates item 1 added (`[carpet] user://splat_studio_autosave.json: not a JSON object`
from another process's partial write → `_rebuild` false → `load_from` false). **G1 (MAJOR), fixed**:
PID-suffixed (`user://splat_studio_%d_autosave.json % _pid`); the structural per-process gate
(`_assert_every_user_path_is_per_process`) generalized to take a path relative to `relight/` (not
just `relight/tools/`) and applied to `splat_studio.gd` directly
(`test_splat_studio_product_user_paths_are_ALL_per_process`, `min_occurrences=1`). This is gate
RELIABILITY, not evidence integrity — it cannot make a gate spuriously GREEN (mutant vs. clean
concurrent runs stayed RED throughout), only spuriously RED, which was already bad enough to slander
item 1's own fix.

**G2 (MINOR), fixed**: a doc with NO `studio` block and NO `instances` key at all (distinct from
`instances: null` / `{}`, which are correctly refused) passed `open_doc`'s integrity check honestly
(empty replay matches a defaulted-empty `instances`) and so was never refused by `load_from` — correct,
since refusing would also break re-opening a legitimately empty studio session — but adoption silently
cleared whatever session was live, with no diagnostic. Now logged (`push_warning`, mirroring
`carpet_loader`'s own `instances: []` warning), only when it actually clears something. Gate:
`splat_studio_smoke.gd::_check_absent_instances_clears_session` (behavioral half) +
`test_blender_carpet_export.py::test_splat_studio_absent_instances_logs_a_warning` (the warning
itself, which GDScript cannot observe about its own process, same split as item 2's warning gate).

**G4 (MINOR, pre-existing, documented not fixed)**: the structural per-process gate's regex anchors
on `['"]user:/`, so a literal split across concatenation (`"user:" + "//x.json"`) would sail through
undetected — the same class as the gate's own documented bypass #3. Left as a documented bypass
(`_assert_every_user_path_is_per_process`'s docstring) rather than rewritten into a general
expression evaluator, per the round-2 fix spec's explicit "fix only if cheap" instruction.

## 4. ~~MINOR — the test suite OVERWRITES a real export metrics sidecar~~ — **SUBSUMED by item 10 (2026-07-29)**
~~`precompute/tests/test_blender_carpet_export.py` no longer *deletes* a pre-existing
`godot/gs_assets/metrics_carpet_export.json` (fixed), but the export it runs still **overwrites** it
while running. Fix: save/restore around the run, or point the e2e export at a scratch dir.~~

**Resolved by the rename, not by a save/restore.** The sidecar is named after its carpet
(`<carpet-stem>.metrics.json`), and the suite's e2e carpet is already PID-suffixed
(`_carpet_gate_<pid>.instances.json`), so its sidecar is `_carpet_gate_<pid>.metrics.json` — a
per-run name. There is no longer a shared sidecar name for the suite to overwrite, so nothing
to save/restore and no need to move the export off `godot/gs_assets/` (it must stay there: the
gate has to hand `carpet_smoke` a `res://` path).

## 5. MINOR — UI operator emits no `region` block
`blender/splat_carpet_export.py`: the panel has no Region field, so operator-authored carpets omit
`region` (the CLI always writes one). Harmless today — the loader ignores `region` — but it makes
operator and CLI output non-interchangeable. Fix: derive region from the proxy bounding box, or add
the field.

## 6. MINOR — `metrics["out"]` uses `abspath` while the write target now uses `realpath`
`precompute/tools/carpet_export_core.py` (`build_metrics`). After the symlink fix, the protected-root
guard resolves symlinks but the metrics *report* field does not, so for a symlinked out dir the two
can disagree about where the carpet went. Harmless today (report field only; `main()` also prints
abspath) but it makes the sidecar's provenance claim inaccurate. Fix: report the resolved path.

**DONE in passing 2026-07-29 (fix pass)** — the fix spec authorized it explicitly *iff* it was a
one-line change, and it was: `"out": os.path.realpath(out_path)`. Not separately gated (no test
asserted the lexical form either; the existing assertions compare through `os.path.realpath`), so
if the planner wants a gate for it, that is the remaining half of this item.

## 7. ~~MINOR — `_cleanup_targets` is TOCTOU, not a guarantee~~ — **SUBSUMED by item 10 (2026-07-29)**
~~`precompute/tests/test_blender_carpet_export.py`. It snapshots which paths are absent BEFORE the test
creates anything, which fixes the reported deletion bug — but if the owner exports a real carpet into
`godot/gs_assets/` *between* the snapshot and the `finally`, the suite still deletes their
`metrics_carpet_export.json`. Subsumed if item 4 moves the e2e export to a scratch dir. (The variant
and carpet fixtures themselves are now PID-suffixed, so only the shared sidecar name is exposed.)~~

**The TOCTOU window no longer reaches anything.** It was only ever exposed by the ONE shared name
in the cleanup list; with the sidecar named after its (PID-suffixed) carpet, every path the suite
snapshots and unlinks is per-run, so no interleaving of the owner's own export can put a file of
theirs into this suite's cleanup set. `_cleanup_targets` is kept (it is still the right discipline
for a shared gitignored directory) with its docstring corrected to say exactly this.

## 8. MINOR — saturated scatter has no partial-accept escape hatch
A >10% placement shortfall now fails the export outright (nothing written, exit 1). Threshold measured
sane — placement is 100% up to ~50% of hex-packing capacity, and only shortfalls past ~65% fill trip
it — but an author deliberately working at high density gets nothing and must re-run by hand. Consider
an explicit `--allow-shortfall` opt-in rather than loosening the default.

## 9. Note for gate authors — `CARPET_EXPORT_RESULT` is PASS-positive, not FAIL-complete
Two exits the script cannot control carry no sentinel: `blender -b -P script.py --variants …` with the
`--` separator forgotten (rc=1, Blender's own argv error, the script never runs) and a bare
`blender -b -P script.py` (rc=0, the intended UI-registration path). So any wrapper must require
`CARPET_EXPORT_RESULT PASS`, never merely the absence of `FAIL`. Documented in the addon; repeated here
because it is easy to get wrong in a new gate.

## 10. MAJOR (upgraded 2026-07-28) — one sidecar name per directory
`metrics_carpet_export.json` is a fixed name, so two carpets exported into the same directory share
one sidecar and it describes only the newest. The `out` field discloses which carpet it belongs to, so
a consumer must CHECK that field rather than assume the sidecar describes the carpet next to it.

**Upgraded from MINOR after the round-5 lens reproduced the CONCURRENT case deterministically:** two
exports into one directory (process A stalled before its green flip, B completing inside the stall)
leave `sidecar ok=true instance_count=400` beside a carpet holding **7** instances, both processes
exiting 0. That is verbatim the condition `test_a_FILE_SIZE_LIMIT_…` asserts is a violation — i.e. the
two-phase guarantee ("an `ok:true` sidecar implies the carpet beside it landed") holds per-process but
NOT under concurrent same-directory export. The v0.30.1 aliasing guard does not address this.

**Fix: name the sidecar after the carpet (`<carpet-stem>.metrics.json`).** That is the root fix — it
also removes items 4 and 7, and makes the aliasing class structurally impossible rather than guarded.
Do this before anything automated consumes the sidecar, or before the carpet export is ever scripted
to run in parallel.

**DONE 2026-07-29.** `carpet_export_core.METRICS_SUFFIX` + `metrics_path_for(out_path)`;
`write_metrics(metrics, out_path)` now takes the CARPET path (not its directory), and
`export_instances` derives all three sidecar writes from the RESOLVED carpet target. `.gitignore`
tracks `godot/gs_assets/*.metrics.json` **and** the pre-rename fixed name (the glob does not match
it, and an un-ignored leftover dirties the tree the commit gate requires clean). The SYMLINK
spelling of the aliasing class is still reachable and still refused in `doc_target`.

**CORRECTION (fix pass, same day) — the first cut of the rename was NOT structural, and it DELETED a
shipped refusal.** Two defects, both reproduced:
- `metrics_path_for` was **not injective**: `os.path.splitext` sent `meadow.instances.json`,
  `meadow.json` and `meadow.instances.JSON` all to `meadow.metrics.json`, so two carpets in one
  directory could still share a sidecar — and destructively, since a derived sidecar is a real
  filename: with a real carpet at `meadow.metrics.json`, exporting `meadow.json` resolved its sidecar
  onto that carpet and destroyed it at exit 0 / PASS. The code comment claimed the class was
  "structurally impossible" while this was live.
- It **removed** the pre-change protection (the deleted `test_carpet_export_core` rows where a carpet
  named like the sidecar had to survive), trading a guarded collision for an unguarded destructive
  one.
Fixed by both halves, either alone being insufficient: (1) the derivation is now INJECTIVE — the
canonical `<stem>.instances.json` tail keeps the pretty pairing (matched case-SENSITIVELY, and only
when the stem is not itself `.json`-tailed), every other legal name APPENDS to the full name
(`meadow.json` → `meadow.json.metrics.json`); proof in the `metrics_path_for` docstring; (2)
`doc_target` RESERVES the suffix — an `--out` ending in `.metrics.json` is REFUSED (both the written
and the resolved spelling), so the sidecar namespace is disjoint from the carpet namespace and no
carpet this tool was ever allowed to write can be a sidecar's target. **What is NOT claimed:** a
carpet a human hand-places at a sidecar name is still overwritable — the reservation is a contract on
what the exporter accepts, not a filesystem lock.
**Still true after the rename (unchanged, and NOT claimed to be fixed):** two concurrent exports of
the *same* carpet still race each other — they are writing the same two files by definition. Only
the *different-carpets-one-directory* case became structural.

## 11. Consumer guidance — `metrics.ok` is NOT "did the last export succeed"
Failures that abort BEFORE `export_instances` (bad `--region`, `--proxy-size nan`, unresolvable
variant, non-`.json` `--out`) write nothing at all, so the on-disk sidecar remains the previous
SUCCESSFUL run's `ok:true`. That is consistent — nothing was written, so the sidecar still describes
the carpet that is on disk — but it means a gate must key on rc / `CARPET_EXPORT_RESULT PASS`, never on
`metrics.ok`. Worth stating wherever a future gate consumes the sidecar.

## 12. MINOR (cosmetic, far-future) — proxy name zero-padding caps clean ordering at 99,999
`build_proxies` names proxies `carpet_%05d`, and the emitted order comes from a lexical name sort, so
`sorted(['carpet_99999','carpet_100000'])` permutes past 100k instances. Still deterministic and
self-consistent (seeds ride on the objects); only the "name sort reproduces scatter order" comment
stops being true. Far above any realistic carpet (budget is 1.5M *splats*, not instances).

## 13. Note — `over_budget` is a flag, not a failure
A carpet whose declared `rendered_points` is multiples of the 1.5M budget still exits 0 / PASS with
`over_budget:true` in the sidecar. Intentional (the owner may author big and cull later, task 7), but a
caller gating on rc alone will happily accept a 4× over-budget carpet. If the carpet ever feeds an
automated perf gate, that gate must read `over_budget`.

## Not in scope here
The **D11** convention call (our `(-x,z,y)` vs Blender glTF's `(x,z,-y)`, 180° apart) is an owner
decision, not hardening — see `tasks/DECISIONS.md` D11.
