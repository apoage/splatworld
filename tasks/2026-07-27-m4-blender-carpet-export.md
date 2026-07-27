# M4 task 6 — Blender carpet-export addon (`splat_carpet_export.py`)

**Size/risk:** M / medium (new `blender/` producer; headless-testable; NO heavy-splat load in
Blender). **Status:** READY — owner-directed 2026-07-27 ("finish M4"; prefers a desktop/Blender
authoring path that handles BIG splats). Blender confirmed available (`/snap/bin/blender` 5.2.0 LTS,
headless `--background --python`; `bpy`-as-module NOT importable in the conda env). This is the
**secondary carpet producer** (M4 task 6); the Godot Splat Studio (task 4) stays the WYSIWYG primary.

## The big-splats design rule (why this is safe in Blender)
Blender NEVER imports the heavy `.vply` gaussian data (millions of splats would choke it). Each
variant is represented by a **lightweight PROXY** (its AABB as a box, or a single textured plane at
the variant's footprint — implementer's call, cheapest that scatters visibly). The addon scatters
PROXIES, reads back their transforms, and emits the `instances.json` contract. The heavy splats live
ONLY in the `.vply` files, loaded by Godot's `carpet_loader` at runtime. "Handles big splats" =
never touches them.

## Deliverable — `blender/splat_carpet_export.py`
Emits the existing **D-INSTANCES-CONTRACT** (`carpet/<name>.instances.json`,
`schema: "splat_carpet 1"`) — see `tasks/2026-07-18-m4-carpet-authoring.md` §Contract. Reuse it
verbatim; do NOT invent a new schema.
- **Frame:** emit `"frame": "blender_zup"`. Blender world = Z-up, −Y forward. The Godot
  `carpet_loader` already owns the ONE Blender(Z-up)→Godot(Y-up) conversion (mirrors
  `ply_io.colmap_to_godot`); the addon must NOT pre-convert — it writes Blender-frame TRS and lets
  the loader convert exactly once (same single-conversion discipline as `export`).
- **TRS-only per instance:** `pos [x,y,z]`, single `yaw`, SCALAR uniform `scale` (the contract
  structurally forbids shear/non-uniform — `relight.glsl` transforms normals rotation-only). Reject
  non-uniform proxy scale at export with a clear error rather than silently emitting bad TRS.
- **variants[]:** `{id, path}` per unique proxy source; instance rows reference variant id. Variant
  order authoritative (matches registry first-seen), as the contract requires.
- **Two entry paths:** (a) an interactive addon operator (owner scatters proxies in the Blender UI,
  clicks Export) AND (b) a **headless parametric scatter** (`blender --background --python
  splat_carpet_export.py -- --region ... --variants a.vply,b.vply --count N --seed S --out
  x.instances.json`) so the whole thing is gate-testable without a UI. The headless path is what the
  gate drives; the UI operator is a thin wrapper over the same export core.

## Gate (non-vacuous, headless)
1. **Contract validity:** headless run on a tiny parametric scatter (2 variants, ~10 instances)
   emits an `instances.json` that PASSES `carpet_loader`'s validation pass (variants resolve,
   TRS-only, schema tag correct). A test that fails if a required field is missing or a variant path
   doesn't resolve.
2. **Frame round-trip (the coordinate gate):** a proxy placed at a KNOWN Blender-frame position
   (e.g. +Z up, +X right) → after the loader's `blender_zup→godot` conversion → lands at the
   expected Godot-frame position within tolerance. Fails if the addon pre-converts (double
   conversion) or emits the wrong frame tag. This is the one-conversion-only invariant, enforced.
3. **No heavy load:** assert the addon never opens/parses a `.vply`'s vertex data (it only needs the
   path + AABB, which can come from the PLY header alone). A check that the export runs with a
   `.vply` whose body is absent/stubbed (header-only) — proves Blender isn't loading splats.
4. **`carpet_smoke.gd`** loads the emitted carpet (mirror the existing carpet_smoke fixture path) →
   PASS. Suite stays green.

## Scope / stop
- The export addon + headless core + gates ONLY. Do NOT touch GDGS, the PLY schema, `relight.glsl`,
  or the Godot Splat Studio (task 4). Do NOT build geometry-nodes weight-paint polish (owner-attended
  UI follow-on). Emit the EXISTING contract — no schema invention.
- One scoped run; stop for planner reconcile. Blender lane is new (`blender/`); keep it self-contained.
