> **STATUS (2026-07-26): SHIPPED as v0.29.0.** Schema v1→v2 additive `emission_r/g/b` channel —
> `SCHEMA_VERSION` bump + `core/schema.py` + `core/ply_io.py` (back-compat reader, purely additive
> writer) + `stages/export.py` (emission metric gate) + Godot importer (`relight_ply_loader.gd`,
> material buffer 48→64 B) + `relight.glsl` (unlit additive `color += emission`) — all in ONE commit.
> emission=0 ⇒ byte-identical render; nothing populates emission yet (scope held). Suite **163 passed**
> (155 + 8 new). Independently panel-verified GREEN (correctness + regression + fail-closed judges +
> flow-verifier, no BLOCKER/MAJOR; byte-additivity + version fail-close reproduced on real
> `pxl_131945`/`pxl_144634`). Handoff `docs/2026-07-26-handoff-schema-v2-emission-v0.29.0.md`.
> **Planner follow-ups:** fold the buffer layout into `docs/decisions.md`; re-export heroes to v2
> (emission=0). Nothing pushed (`allow_push:false`).

# Schema v2 — add per-Gaussian `emission` channel (format provisioning)

**Size/risk:** M / medium-high (SCHEMA-VERSION bump — the contract invariant; touches `core/schema.py`
+ `core/ply_io.py` + `stages/export.py` + Godot importer + `relight.glsl` + tests, ALL in one
commit). **Status:** READY — owner-authorized schema change 2026-07-25 (see `docs/decisions.md`
2026-07-25 schema-v2 entry). **Why:** provision the material format so a future data-labeling /
group-assignment path can populate transmission AND emission without format churn. `trans` already
exists + renders; this adds `emission` and keeps both render-supported. Values stay 0 for now
(nothing populates emission yet — authored later, or faked at runtime with a real emissive object).

## THE CONTRACT INVARIANT (non-negotiable — this is why it's one task)
Per CLAUDE.md / `.dark-factory/config.json`: **a schema change bumps `schema.SCHEMA_VERSION` AND
updates BOTH the exporter and the Godot importer in the SAME commit.** All PLY byte read/write stays
in `core/ply_io.py`. Do not split this across commits.

## Deliverables (one commit)
1. **`core/schema.py`:** add `("emission_r","f4"),("emission_g","f4"),("emission_b","f4")` to
   `MATERIAL_FIELDS` (after `trans`). `SCHEMA_VERSION = 2`; `HEADER_COMMENT` follows automatically.
   `FIELD_RANGES`: emission_* = lower bound 0.0, upper unbounded (finite/NaN checked, not clamped to
   1 — emissive radiance can exceed 1). Update the file's version-history comment.
2. **`core/ply_io.py`:** `write_asset_ply` always writes v2 (emission columns, default 0 when the
   caller passes none). `read_asset_ply` is **back-compatible**: v1 files (no emission columns, or
   header `splat_relight_schema 1`) load with `emission = zeros(N,3)`; v2 files read the columns.
   Mirror the optional-column pattern already used for the decompose `label` column. The returned
   asset struct/namedtuple gains `emission`. Byte layout: emission appended after existing material
   columns so a v1→v2 diff is purely additive.
3. **`stages/export.py`:** thread emission through (default `zeros`), write v2. No behavior change
   for callers that don't set it. Metrics: include emission range in the export metrics
   (finite/NaN/≥0 check — a stage metric that would fail if emission went bad).
4. **Godot importer + `relight_ply_loader.gd`:** parse the emission columns (default 0 if absent so
   the loader accepts BOTH v1 and v2 `.vply`); carry emission into the per-Gaussian material buffer
   (grow the buffer one vec4 or repack the existing 48 B / 3×vec4 layout — document the exact new
   layout in `docs/decisions.md`). Update `MATERIAL_BYTES` + the buffer-packing comment.
5. **`relight.glsl`:** add an **unlit additive emission term** — `color += emission` — AFTER the
   `direct + back + ambient` sum, NOT multiplied by light/normal/ambient. With emission=0 the output
   is **byte-for-byte identical** to today (this is the key regression guarantee).
6. **`relight_smoke.gd`:** assert the emission field is present, finite, ≥0, defaults 0 on a v1
   asset; smoke stays PASS.

## Gates (non-vacuous)
1. **ply_io round-trip (v2):** write an asset with nonzero emission → read back → emission arrays
   identical; and a v1 asset (no emission) reads back with emission all-zero (a test that fails if
   the reader can't load v1 or drops emission on v2).
2. **Additive byte-compat:** a v1 asset re-exported as v2 with emission=0 has the SAME non-emission
   columns byte-identical to the v1 file (emission columns are purely appended).
3. **Render regression:** `relight_smoke.gd` PASS; and a check that emission=0 leaves the shaded
   color unchanged vs the pre-change shader (the additive term is a true no-op at 0). A second check
   that a nonzero emission Gaussian gets `color += emission` independent of light direction.
4. **Existing suite green** (currently 155) + the new schema/round-trip tests.

## Scope / stop
- Format + render support ONLY. Do NOT populate emission from any stage (no estimator, no labeler —
  that waits on the deferred labeling path). Do NOT touch the transmission estimation (survey-deferred).
- One commit honoring the contract invariant. Stop for planner reconcile.
- After it ships, the planner re-exports the heroes to v2 (emission=0) so built assets carry the new
  header; existing v1 mirrors still load via the back-compat reader in the meantime.
