# godot/ — the relight demo (Godot 4.7, Forward+)

Renders Gaussian splats composited against meshes (depth-aware) via the vendored GDGS
plugin, plus our relight compute pass (M2+). Requires the Forward+ backend.

| Path | What |
|---|---|
| `addons/gdgs/` | **VENDORED** GDGS @ `be61f8f` (v2.2.0, MIT). Do NOT edit except via diffs logged in `docs/decisions.md`. |
| `relight/` | Our compute shaders (`.glsl`) + GDScript glue + tools (`smoke_test.gd`, `relight_smoke.gd`, `carpet_smoke.gd`, `splat_studio_smoke.gd`, `string_guard_gate.gd`, `ply_loader_gate.gd`, `run_gates.sh`, `render_*.gd`, `*_perf.gd`). |
| `scenes/` | `single_asset.tscn`, `viewer.tscn` (the carpet is built at runtime by `relight/carpet_loader.gd`). |
| `gs_assets/` | Local sample / trained `.ply` splats (gitignored). |

## Gotchas / rules
- **GDGS was patched for Godot 4.7 push-constants** (`create_push_constant` + per-pass
  radix-sort sizing). Any GDGS re-vendor must reapply it — see `docs/decisions.md`.
- GDGS imports `.ply` / `.compressed.ply` / `.splat` / `.sog` → a `GaussianResource`
  (`point_count`, `aabb`). Node = `GaussianSplatNode` with an `@export var gaussian`.
- GDGS **centers** imported data and applies a **conditional −180° Z correction** to new
  nodes (`gaussian_splat_node.gd::_apply_default_orientation_if_needed` — fires in
  `_enter_tree` ONLY if the node transform is ≈identity; meant for raw y-down 3DGS plys).
  Our `.vply` is already Godot-convention, so every relight code path MUST set
  `transform = Transform3D.IDENTITY` AFTER `add_child` to suppress it (D3 rule; controller
  fixed 2026-07-14 after the grounded asset rendered upside down). This is node-side scene
  setup, not a plugin patch — the export matrix stays the ONE data conversion; a wrong-DATA
  orientation is still always export's bug.
- Standard 3DGS `.ply` is GDGS-readable; our **extended schema is NOT** (needs the M2 relight
  importer / compute pass to consume albedo/normal/rough/trans/emission).
- `--headless` uses the dummy renderer (no GPU) → good only for data gates (`smoke_test.gd`).
  Real rendering needs `DISPLAY=:0` (the 3090). Screenshots are eyeball-only, never a gate.
- Gates (each: exit 0 and no `SCRIPT ERROR` line): `~/godot/godot --path godot --headless --script
  res://relight/tools/<gate>.gd` for `smoke_test`, `relight_smoke`, `carpet_smoke`, `splat_studio_smoke`,
  `string_guard_gate`, `ply_loader_gate` (PLY loader refusal gate; success line `[ply_loader_gate] OK: ...`).
  All six in one command: `godot/relight/tools/run_gates.sh` (any cwd; prints `RUN_GATES_RESULT PASS|FAIL`;
  `GATES="a b"` subset — `GATES=""` is a FAIL, unset = all six; `GODOT_BIN`, `GATE_TIMEOUT`). `run_gates.sh` regenerates the `smoke_test` import cache (a failed fresh import FAILS the run), so a concurrent direct `godot --script res://relight/tools/smoke_test.gd` can fail transiently while it runs.

## Instancing & VRAM (the M4 carpet's whole memory story)
Placing N instances of one variant costs ~1× the heavy data, not N×. `GaussianSceneRegistry.
_sync_scene_resources` (`addons/gdgs/runtime/render/gaussian_scene_registry.gd`) dedupes by
**resource-object identity** (`unique_resources` dict keyed on the node's `gaussian` resource):
- **Heavy Gaussian data** (60 floats = **240 B/splat**: pos/scale/rot/opacity/SH) is uploaded to
  VRAM **once per unique resource** (`:90-93`); every further instance reuses `resource_start_index`
  — no re-upload. **Our relight material buffer** (albedo/normal/rough/trans/object-space-centered-pos/emission, 64 B/splat, schema v2 — world pos is reconstructed per-instance from the model matrix, which is why this buffer is shareable)
  is likewise **per unique resource, NOT per instance** (`relight_pass.gd:139`, `set_materials_multi` at `:156`).
- What DOES scale with instance count: a per-rendered-point **indirection array** = 2×int32 =
  **8 B/point/instance** (`:98-105`, maps each on-screen splat → which transform + which shared
  splat), plus a 64 B transform per instance. The indirection is unavoidable — it feeds the GLOBAL
  depth-correct alpha sort across all instances.
- Net VRAM ≈ `(unique splat data + unique materials)` + `(total_rendered_points × 8 B)`. A 100k
  variant placed 250× ≈ ~29 MB shared, not ~7 GB.

**THE RULE:** load each variant's `.vply` **once** and share the resource object across all its
instances — use the `instances.json` / `carpet_loader.gd` path (D-INSTANCES-CONTRACT). A re-load =
a NEW resource object = the dedupe misses = duplicate VRAM upload + wrong offsets.
**Proven:** 3b perf ran a 1.45M-splat instanced carpet @ 277 fps on the 3090
(`docs/2026-07-18-perf-3b-findings.md`). **Open caveat (D9):** `set_materials_multi` overwrites the
single global material buffer, so MIXED scenes (carpet + other material-owners) have an unresolved
ownership question (gated to Moon-Stone); a pure carpet of your own nodes is fine today.

**Status:** M0 (render path + occlusion), M2 (relight compute pass + `.vply` importer), M3 (transmission)
and M4 (instanced carpet) mechanism shipped; M5 (wind, mode B) is stretch. Ranked open work: `tasks/QUEUE.md`.
