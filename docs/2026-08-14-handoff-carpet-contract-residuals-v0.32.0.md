# Handoff — carpet-contract hardening RESIDUALS, v0.32.0 (2026-08-14)

**Queue row #1** of `tasks/QUEUE.md` → `tasks/2026-07-27-carpet-contract-hardening.md` residuals.
Dark-factory run, armed → shipped → disarmed. **Nothing pushed** (`allow_push:false`).

## Shipped (pytest 281 → **298**; 5/5 Godot smokes PASS; build `SMOKE OK`)

| Item | What | Gate |
|---|---|---|
| **A** | `carpet_loader.gd`: `String()`→`str()` at all 5 doc-controlled sites (schema/frame/id/path/variant), then hardened to a **TYPE GUARD** — refuse present-but-non-string by type, in BOTH `load_carpet` and `validate_doc`. Fixes a hard SCRIPT-ERROR crash on a wrong-typed header AND closes the Python↔Godot `str()` mirror gap. | `carpet_smoke::_test_wrong_typed_header` + `_test_wrong_typed_identity` (bool cases) + structural text-gate; `validate_doc` mirror gates (12) |
| **6** | Test for the already-shipped `realpath` metrics-out fix (v0.31.0 shipped the fix without a test). | `test_metrics_out_is_resolved_through_a_symlinked_directory` |
| **8** | `--allow-shortfall` opt-in CLI flag + new sidecar `shortfall` field. Default UNCHANGED (hard-fail); with the flag, a saturated scatter RECORDS-and-continues. CLI-only (operator stays strict). Gates ONLY shortfall — other validation problems still fail. | 3 tests in `test_carpet_export_core.py` |
| **5** | Blender UI operator derives a `region` block from the proxies' bbox (min/max XY, `ground_y`=min Z), making operator/CLI output interchangeable. | extended `test_ui_operator_exports_and_rejects_non_uniform_scale` (real `bpy.ops` headless) |
| **MINOR-1** | Corrected two `str({})=="{}"` comments → `"{  }"` (Godot's actual output). | — |
| **MINOR-2** | The TYPE GUARD (above) — closes the fail-closed lens's mirror-gap finding. | (part of item A gates) |

## Verification
4-lens adversarial panel (correctness + fail-closed + regression + flow-verifier, all sonnet):
**no BLOCKER/MAJOR**. flow-verifier exercised every changed flow end-to-end on scratch copies
(real-blender `--allow-shortfall`, operator `bpy.ops`, concurrent exports, hand-crafted
`schema:{}` probe). The 2 MINORs were fixed in one pass and re-verified. Orchestrator
independently re-ran: pytest 298 (twice), all 5 Godot smokes, first-hand `str()` output probe
(confirming no value collides with a legitimate schema/frame/id string), diff audited line-by-line.

## Two process incidents (disclosed — both recoverable, both caught)
1. **Tree corruption mid-panel.** A panel judge ran its mutation proof by editing
   `carpet_loader.gd` in the SHARED working tree (reverting `str()`→`String()`), was killed
   mid-run, and didn't restore — silently reverting the headline fix. Caught because the
   stop_gate's dirty-file count dropped 6→5 (`carpet_loader.gd` reappeared at HEAD). Restored
   precisely by hand; `git diff --stat` re-confirmed identical to the implementer's state.
   **New discipline:** re-verify `git diff --stat` integrity after EVERY panel round; judges run
   mutation proofs on COPIES, never the shared tree (front-loaded into the re-run correctness
   brief, which honored it).
2. **Fix-implementer API limit.** The fix-pass implementer hit a 5-hour usage limit (429) and
   died mid-MINOR-pass (validator mutation proof done RED12→GREEN41; died on the final loader
   mutation proof). The orchestrator completed + verified directly. The loader-side mutation
   proof IS the gate by construction: `_test_wrong_typed_identity` uses `bool` because Godot
   `str(true)`=`"true"` matches a declared `"true"` id, so without the guard the doc loads
   `ok:true` → gate RED. **MINOR-2 was orchestrator-verified (diff+suite+smoke+construction),
   not re-panel-verified** (API limit blocked subagents) → flagged for the planner's independent
   verify.

## Where it stands / next
- **Factory disarmed**, clean tree, nothing pushed (commits `c90afe0`..HEAD at v0.31.0; this
  run's commits + tag `v0.32.0` are LOCAL, awaiting owner review/push).
- **REMAINDERS still OPEN** (ranked row #1 may be re-groomed): items **12** (proxy zero-padding
  caps at 99,999 — cosmetic/far-future), **13** (`over_budget` is a flag, intentional), notes
  **9** (`CARPET_EXPORT_RESULT` is PASS-positive) and **11** (`metrics.ok` ≠ "last export
  succeeded") — all documented standing notes in the task file + addon docstrings, not code.
- **NEW seed (future task):** the same `String()`-on-doc-value hazard class lives in
  `godot/relight/scatter_core.gd` and `godot/relight/splat_studio.gd` (found by the correctness
  lens). Item A was loader-scoped per the queue; Splat Studio's item-1 replayability refusal
  keeps hostile values from most of those sites, but tightening them is a natural follow-up.
- **D11** (our loader yaw map vs Blender glTF's, 180° apart) is still the owner's call; matters
  only for a mixed "carpet + mesh props" Blender scene.

## The 1–2 questions that unblock the highest-value track
1. **Re-panel MINOR-2?** It's small, green, and orchestrator-verified, but was not re-run
   through the adversarial panel (API limit). Want a planner-side independent verify, or accept
   the orchestrator verification?
2. **Next run = the scatter_core/splat_studio `String()` hazard** (the seeded follow-up), or
   **D11** (the yaw convention owner call), or re-groom the remaining documented notes out of
   the queue? The factory-eligible work is thin until the owner picks a track.
