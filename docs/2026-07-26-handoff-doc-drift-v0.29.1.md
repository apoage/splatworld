# Handoff — doc-drift sweep (CLAUDE.md ↔ schema v2 + `4=opaque`), v0.29.1

**Date:** 2026-07-26 · **Factory run:** recurring-quality-pass, doc-drift lens · **Ship:** v0.29.1
(`5e1b78e` + tag) · **Pushed:** no (`allow_push:false`).

## Why this slice
The Ready queue is thin — every non-struck row is shipped or owner-attended, and the OPEN
DECISIONS walls (D10 multiline, D9 mixed-scene buffer, D3 settled) are not factory-takeable. Recon
of the two newest stages (`label.py`, `transmission.py`) confirmed they fully honor the
metrics-fail-if-broken + fail-closed invariants, and emission is thoroughly tested — no code-lane
gap. The one real, concrete finding was **doc-drift**: the human-read contract summaries had lagged
two shipped changes and needed no human decision (code is the source of truth), so the doc-drift
lens of `tasks/recurring-quality-pass.md` (which explicitly scopes "CLAUDE.md root + subtree") was
the correct pickup.

## What shipped
Docs-only, zero code/test delta. Every corrected claim verified against code by an independent
correctness judge.

**`CLAUDE.md` (root)** — the schema contract summary:
- schema table gains the `emission_r/g/b` row (additive unlit radiance, lower-bounded 0 / upper
  UNBOUNDED, zero for all current assets) — matches `schema.py` `MATERIAL_FIELDS` + `FIELD_RANGES`.
- `label` row `…3=bark` → `…3=bark 4=opaque` — matches `schema.py` `LABELS`.
- PLY header-comment reference `splat_relight_schema 1` → `2` — matches `SCHEMA_VERSION`.
- runtime-shading pseudocode appends `color += emission  # v2: unlit additive, 0 today` — matches
  `relight.glsl:241` (after the direct+back+ambient sum, unmultiplied, RAW mode returns before it).

**`godot/CLAUDE.md`** — the instancing/VRAM story:
- relight material buffer `48 B` → `64 B/splat, schema v2` (emission = 4th vec4) — matches
  `relight_pass.gd:164` (`pc * 64` stride assert) + `relight_ply_loader.gd` `MATERIAL_FLOATS = 16`.
- 3rd vec4 relabeled `world-pos` → `object-space-centered-pos` (world position is reconstructed
  per-instance from the model matrix — which is *why* the buffer is shareable per unique resource).
  Judge-caught pre-existing mislabel on the same edited line; confirmed against `relight.glsl:39` +
  `relight_ply_loader.gd:226-234`.
- compute-pass input prose now lists `emission`.

## Verification
Low risk tier (docs-only). One independent `dark-factory-judge` (correctness lens) checked all five
edited claims against code source-of-truth — no BLOCKER/MAJOR; two MINOR (the `world-pos` mislabel +
line-27 prose omission) both fixed and re-confirmed. pytest not run (zero code delta, surface
unaffected — same rationale as the docs-guide v0.26.0 run); `smoke.sh` not required (no pipeline
behavior change).

## Remaining / next
- **Out of this slice's scope** (a later *code-comment* lens, not CLAUDE.md contract docs): stale
  `*48` comments at `godot/relight/tools/carpet_smoke.gd:13` + `godot/relight/relight_ply_loader.gd:130`
  (already flagged in the v0.29.0 verdict).
- **Factory queue remains thin.** The high-value tracks (M3 emission/backlit payoff, transmission
  survey build, Moon-Stone runtime rows) are owner-gated or need a human decision on the OPEN walls.
  Next unattended factory pickup is another recurring-quality-pass slice (e.g. the code-comment drift
  above, or a test-coverage nibble) or the pixel5 scheduled one-shot.
