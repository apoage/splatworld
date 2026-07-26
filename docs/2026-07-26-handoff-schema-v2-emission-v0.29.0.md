# Handoff — Schema v2 `emission` channel (v0.29.0)

**Task:** `tasks/2026-07-25-schema-v2-emission.md` (owner-authorized schema change 2026-07-25).
**Shipped:** v0.29.0, one commit honoring the contract invariant.
**Verified:** independent medium-high panel (correctness + regression + fail-closed judges +
flow-verifier), all read-and-run, no self-review. **No BLOCKER/MAJOR.** Suite **163 passed**
(155 baseline + 8 new). Byte-additivity, back-compat, and version fail-close reproduced against
real built assets (`pxl_131945`, `pxl_144634`) on Godot 4.7.stable.

---

## What shipped (one commit — the contract invariant)

- `schema.SCHEMA_VERSION` **1 → 2**; `HEADER_COMMENT` → `splat_relight_schema 2` (derived).
- `schema.MATERIAL_FIELDS` gains `emission_r/g/b` (f32), appended **after `trans`** (purely additive).
- `schema.FIELD_RANGES`: `emission_*` = **(0.0, None)** — lower-bounded 0, **upper UNBOUNDED**
  (finite/NaN/negative caught by `validate_ranges`; NOT clamped to 1 — radiance can exceed 1).
- `ply_io.read_asset_ply` back-compatible via `schema.SUPPORTED_READ_VERSIONS = {1, 2}`; emission
  read from columns when present, else `zeros(N,3)` (v1 files load fine). Unknown versions HARD-REJECT.
- `write_asset_ply` **always** writes v2 (emission columns; `None` → zeros).
- `stages/export.py` threads `emission=zeros`, adds emission to metrics + the finite/NaN/≥0 gate.
- `tools/clean_relight.py` carries emission through the keep-mask subset.
- Godot: `relight_ply_loader.gd` / `relight_gaussian_resource.gd` / `relight_pass.gd` +
  `relight.glsl` + all smoke/gate tools updated (material buffer 48 → 64 B).
- `relight.glsl`: `color += m.emission.rgb;` — unlit additive, AFTER the direct+back+ambient sum.
  **emission=0 ⇒ byte-for-byte identical render** to pre-change.

## On-disk PLY column order (v2 `asset.vply`, per vertex)

```
x,y,z, scale_0..2, rot_0..3, opacity,                  (geometry, unchanged)
albedo_r/g/b, nx,ny,nz, rough, trans,                  (material, unchanged)
emission_r, emission_g, emission_b,                    (NEW v2 — appended after trans)
label (uchar),                                         (unchanged; now follows emission)
[b{i}_r/g/b ... optional mode-B basis]                 (unchanged)
```

Per-column bytes of every NON-emission field are byte-identical to a v1 file for the same data —
verified on a copy of real `assets/built/pxl_131945/asset.vply` (data delta = exactly `N*3*4` bytes).

## Godot per-splat material buffer (std430) — grew 3 vec4 / 48 B → 4 vec4 / 64 B

```
vec4 albedo_rough : rgb = albedo (SH deg0),  w = roughness        floats  0..3   bytes  0..15
vec4 normal_trans : xyz = object-space normal, w = transmission   floats  4..7   bytes 16..31
vec4 pos_label    : xyz = object-space CENTERED position, w=label  floats  8..11  bytes 32..47
vec4 emission     : rgb = emissive radiance (v2), w = pad          floats 12..15  bytes 48..63
```

**emission appended as the 4th vec4** → `pos_label`'s byte offset (32) is UNCHANGED, so the
flashlight/point-light world-position transform and the `relight_smoke` pos-slot gate (offset 32)
keep working untouched. `MATERIAL_BYTES = 64` in `relight_smoke.gd`, `carpet_smoke.gd`,
`splat_studio_smoke.gd`; `relight_ply_loader.gd` uses `MATERIAL_FLOATS = 16`; `relight_pass.gd`
`set_materials_multi` checks `pc * 64`.

## Runtime shading (`relight.glsl`)

```
color += m.emission.rgb;   // after `color = albedo*(direct+back)*light_color + albedo*ambient`
```

Unlit additive term, NOT multiplied by light/normal/ambient. RAW mode + viz overlay `return`
before it (no leak). emission == 0 (every current asset) ⇒ byte-for-byte identical output.

---

## Planner follow-ups (NOT implementer lane)

1. **docs/decisions.md** — fold the Godot material-buffer layout above into `docs/decisions.md`
   (deliverable 4's doc portion is a planner-lane artifact; the scratch note was folded here and
   the scratch file removed). A schema-v2 decision entry is warranted.
2. **Re-export heroes to v2** (`emission=0`) so built assets carry the new `splat_relight_schema 2`
   header. Existing v1 mirrors keep loading via the back-compat reader meanwhile — no rush.
3. **MINOR hardening candidate** (fail-closed judge, not a blocker): a v2-headed file whose emission
   columns are ENTIRELY absent from the header currently silently loads `emission=zeros` rather than
   rejecting. No producer creates this state today and 0 is the safe value; a future slice could make
   the v2 reader require the emission columns when `ver == 2` (keep the zero-default only for `ver==1`).
4. **Cosmetic** stale `*48` doc comments: `carpet_smoke.gd:13`, `relight_ply_loader.gd:130` (history
   references to the old 48 B layout; every executable check uses 64).

## Scope held

Format + render support ONLY. **Nothing populates emission** (export writes zeros); the transmission
stage and any estimator/labeler are untouched. A future data-labeling / group-assignment path can
now populate `trans` AND `emission` without format churn.
