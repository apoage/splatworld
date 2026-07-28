# Handoff — M4 task 6: Blender carpet-export addon (v0.30.0)

**Date:** 2026-07-27 · **Task:** `tasks/2026-07-27-m4-blender-carpet-export.md` ·
**Scoped run:** take ONLY task 6, then stop for planner reconcile.

---

## What shipped

`blender/splat_carpet_export.py` — the **secondary** carpet producer (the Godot Splat Studio,
task 4, stays the WYSIWYG primary). It scatters lightweight PROXIES in Blender, reads back their
transforms, and emits the existing `instances.json` contract (`schema "splat_carpet 1"`,
`frame:"blender_zup"`). **Blender never loads heavy `.vply` splat data** — that is the whole
"handles big splats" property, and it is verified empirically, not asserted (see below).

Two entry paths over ONE core:
- **headless CLI** (what the gates drive):
  `blender --background --python blender/splat_carpet_export.py -- --variants a.vply,b.vply --region=-8,-8,8,8 --count 10 --seed 7 --out meadow.instances.json`
- **addon operators** (Add Proxy / Export Carpet) + sidebar panel — the path the owner clicks.

## Files

| File | Why |
|---|---|
| `blender/splat_carpet_export.py` (new) | the deliverable: bpy addon + `--background --python` CLI, thin wrappers over the core |
| `precompute/tools/carpet_export_core.py` (new) | stdlib-only emitter core — contract build/validate/serialize, seeded scatter, proxy-TRS validation, metrics. Stdlib-only so BOTH pytest and Blender's bundled interpreter import it |
| `precompute/core/ply_header.py` (new) | the ONE PLY header parser, extracted from `ply_io` so Blender shares it without numpy |
| `precompute/tests/test_carpet_export_core.py` (new) | in-process gates |
| `precompute/tests/test_blender_carpet_export.py` (new) | two-runner gates (real Blender + real Godot) |
| `godot/relight/carpet_loader.gd` | accepts `frame:"blender_zup"`, applies the ONE conversion |
| `godot/relight/tools/carpet_smoke.gd` | 5 new gate sections + PID-suffixed fixtures (pure insertions/renames) |
| `precompute/core/ply_io.py` | delegates header parsing to `ply_header` (no behavior change) |
| `CLAUDE.md`, `precompute/CLAUDE.md` | reconciled: TWO conversion sites; `ply_io` owns vertex BYTES, `ply_header` owns the header |
| `.gitignore` | derived `metrics_carpet_export.json` |

---

## The conversion (the crux, verified three ways independently)

Blender = Z-up, −Y forward; Godot = Y-up, −Z forward. Three constraints pin the change of basis:
(1) `+Z_b→+Y_g` (up→up), (2) `−Y_b→−Z_g` (forward→forward), (3) `det = +1` — a **proper** rotation,
mandatory because `relight.glsl` transforms normals with the rotation-only `mat3(model)` and no
quaternion represents a reflection. (1)+(2) fix two columns; (3) then **forces** the third:

```
M = [[-1,0,0],[0,0,1],[0,1,0]]        p_godot = (-x_b, z_b, y_b)
det = +1, trace = -1  =>  180° about (0,1,1)/√2 ;  M = Mᵀ = M⁻¹  (an involution)
```

**Yaw sign is preserved (+1) — a result, not a shortcut.** Conjugation by a proper rotation carries
the axis and keeps the angle: `M·R_z(t)·M⁻¹ = [[c,0,s],[0,1,0],[-s,0,c]] = R_y(t)`, and
`M(+Z_b) = +Y_g`, so the Godot basis is exactly `Basis(Vector3.UP, t)`.

Confirmed independently by three parties: the orchestrator derived it by hand; the correctness judge
computed the conjugation **live inside Godot 4.7** against the real `Basis(axis,angle)` direction
(`conj == Basis(UP,+t)`, `!= Basis(UP,−t)`); the flow-verifier recomputed expected TRS for every node
of three emitted carpets without touching the loader's helper (all match < 2e-6).

**No mirroring.** det(M)=+1 with up preserved ⇒ ground-plane chirality preserved. Handedness
cross-check: an object facing −Y_b has right = −X_b; facing −Z_g has right = +X_g, and M maps
−X_b→+X_g — right maps to right. The mirrored candidate `(x,z,y)` has det=−1 **and** flips the yaw
sign, so the gate catches it three independent ways.

**Because M is an involution, "unconverted" and "double-converted" both land on the input** — which is
exactly why the gate uses an *externally computed* expected position rather than a round-trip.

### Where the conversion lives (the one-conversion discipline)
Two producers now feed the runtime, each with exactly ONE conversion site:
1. splat **DATA**: COLMAP→Godot in `export` (`ply_io.colmap_to_godot`)
2. carpet **instance TRS**: Blender→Godot in `carpet_loader.load_carpet` (`frame:"blender_zup"` only)

Independent by construction — (2) moves per-instance placement and never touches `.vply` bytes. The
producer has **no pre-convert option, by design**. A mirrored/rotated Blender carpet is a loader bug,
never patched producer-side. `CLAUDE.md` §Coordinate systems was updated from "one conversion, one
place" to document both sites, since this change made the old claim false.

---

## No AABB — deliberate, and don't "fix" it

There is no AABB in our PLY header (`write_asset_ply` writes only `comment splat_relight_schema N` +
the property list), and computing one would mean reading the body — the exact thing this tool must not
do. So the proxy footprint comes from `--proxy-size` / the operator field (unit default). The header
read proves only what it can: the path resolves, the file is one of our binary PLYs, its declared
schema version and property list are ones the **loader** would accept, and its declared vertex count
(for the perf-budget metric). Both module docstrings say explicitly: do not fix this by inventing a
schema field, adding a sidecar, or reading the body.

## Invariant #2 — resolved by extraction, not by exception

The first implementation mirrored a ~30-line PLY header parser into the Blender-importable core
(Blender's interpreter has no numpy, so it cannot import `ply_io`) and guarded the copy with a
drift-pinning test. Both the orchestrator and the regression judge independently called that a breach
of invariant #2 ("all PLY byte read/write lives only in `precompute/core/ply_io.py`").

Resolved properly: `_parse_header` was already pure stdlib (`_PLY_TO_NP` values are plain dtype
strings) and `schema.py` has **zero imports**, so the parser moved to a new stdlib-only
`precompute/core/ply_header.py` that **`ply_io` itself consumes** as `_parse_header`. Verified under
Blender's bundled interpreter: `from precompute.core import ply_header, schema` succeeds with
**numpy never loaded**. There is now exactly ONE header parser and ONE provenance-marker constant,
rather than two copies and a test hoping they stay equal.

---

## Verification

Independent panel, never self-review — **four rounds**, because each round kept finding real defects
in the previous round's fixes. That is the story worth recording here.

| Round | Lenses | Outcome |
|---|---|---|
| 1 | correctness · regression · flow-verifier | crux held under attack; 4 MAJOR + 14 MINOR |
| 2 | fail-closed · regression | 7/8 fixes confirmed; **2 new MAJOR in the fix pass itself** |
| 3 | fail-closed · flow-verifier | **flow-verifier CLEAN (no BLOCKER, no MAJOR)**; fail-closed found 2 MAJOR |
| 4 | (final fixes + targeted re-verify) | see below |

### What the panel caught that mattered
- **The CLI exited 0 on failure.** A `ValueError` escaped the caught tuple, so a malformed
  `--yaw-range` printed a traceback, exited **0**, wrote nothing, and left a **stale carpet presented
  as fresh**. The project's own pytest gate checks the exit code — it would have recorded success.
- **The read-only-SOURCE guard failed open**, writing an 803-byte file *into* a directory named
  `datasets/` (invariant #4) from a relative `--out`. The first fix (`abspath`) still let a **symlink**
  through; only `realpath` closed it.
- **Write ordering was wrong in BOTH directions.** Carpet-first left a stale `ok:true` sidecar after a
  metrics failure; the "fix" to metrics-first produced the same defect with operands swapped (a green
  sidecar for a carpet that never landed — reproduced via SIGKILL in the window, and via an
  `RLIMIT_FSIZE` that admits the smaller green sidecar but rejects the larger red one). Resolved with a
  **two-phase sidecar** (`ok:false` → carpet → flip green last) so the only reachable inconsistency is
  a red sidecar over a good carpet.
- **Shear was silently accepted.** `Matrix.decompose()` discards shear by construction, so a proxy
  under a non-uniformly scaled parent decomposed to a plausible uniform scale and a yaw **1.25° wrong**.
  Only the raw 3×3 column dot products reveal it.
- **The emitter accepted `.vply` files the loader rejects** (any `schema N`, missing properties,
  0-splat) — now validated against `schema.SUPPORTED_READ_VERSIONS` + `field_layout()`, mirroring the
  loader without being stricter (all 11 real relightable assets, all v1, still export).
- **A gate that proved nothing.** The concurrency test stayed fully GREEN when the fixture-naming fix
  was reverted, because its regex missed a `%`-formatted path and the race is probabilistic — replaced
  with a structural assertion over every `user://` literal.

### What was established empirically (not asserted)
- **`frame:"godot"` is behaviourally identical to before**: the pre-change loader and the new one run
  side by side over 9 carpets, comparing all 12 basis+origin components at 1e-12, including every
  rejection/rollback path. Only delta = an error-string rewording nothing asserts on.
- **The `ply_io` → `ply_header` extraction is behaviour-preserving**: AST diff (body
  character-identical), sha256 over 10 real PLY/vply files, byte-identical write round-trips, and 13
  adversarial headers — all matching HEAD. (The blank-line `IndexError` is **pre-existing at HEAD**,
  not introduced.)
- **The big-splats rule**: export cost is identical across a 4-vertex file, a body-less 1M-vertex
  header, and an **8 GiB sparse `.vply`** (~1.8 s, ~310 MB RSS, ~140 FS inputs each) ⇒ zero body bytes
  read. `data_offset == filesize` on the header-only fixture.
- **One conversion only**: expected Godot TRS recomputed externally for 10-, 400- and 3-instance
  carpets (worst deviation 1.3e-7) without using the loader's helper. A *simulated pre-converting
  producer* turns the gate RED — the involution trap is genuinely caught.
- **Determinism**: same seed ⇒ byte-identical `instances.json` across runs; different seed differs.
- **Protected roots**: direct, symlinked-dir, symlinked-file, and relative-from-inside all refused,
  with `datasets/` byte-identical before and after (44-line recursive diff empty). No over-refusal
  across 13 legitimate destinations (`my_datasets_backup`, `datasetsX`, `a.datasets.b`, …).

### Final numbers
- **pytest: 260 passed, 0 skipped** (163 at session start; +97). No pre-existing test weakened or
  deleted — `git diff` on `precompute/tests/` shows only new files.
- **Five headless Godot gates rc=0:** `carpet_smoke`, `splat_studio_smoke`, `relight_smoke`,
  `carpet_perf`, `smoke_test` — all `*_RESULT PASS`.
- **`SMOKE_REQUIRE_ASSET=1 bash precompute/smoke.sh` → rc=0** (`SMOKE_RESULT PASS`).
- Round 3's flow-verifier additionally ran the real-GPU gates on `DISPLAY=:0` — `relight_render_gate`,
  `relight_sign_gate`, `relight_flashlight_gate` all rc=0 PASS. (`relight_sign_gate` fails under
  `--headless` with "empty viewport image" — that is the documented dummy-renderer path, not a
  regression.)

### Round 5 (2026-07-28) — the gap below was CLOSED, and it paid for itself

The limitation recorded in the next section was real, and closing it found three defects that four
prior rounds and every objective gate had missed. An independent fail-closed lens attacked round 4 and
found **2 MAJOR** — fixed in **v0.30.1**:

- **A fail-open that reported success while shipping nothing.** `export_instances` never checked that
  the carpet target and the sidecar were different files. When they aliased, **phase 3 (the green flip)
  wrote the sidecar over the carpet it was meant to certify** — rc 0, `CARPET_EXPORT_RESULT PASS`, an
  `ok:true` sidecar, and NO carpet on disk, destroying any carpet already at that path. It falsified
  the shipped invariant, and **round 4's phase order is what made it destructive** (under
  metrics-then-carpet the carpet survived). Reachable by a click: the operator's `filter_glob="*.json"`
  lists the sidecar beside the carpets. Now refused structurally in `doc_target`, compared on RESOLVED
  paths so it also catches a symlinked *sidecar* pointing at a normally-named carpet — the spelling a
  basename test misses.
- **The concurrency gate was bypassable a third time.** It matched double-quoted strings only; GDScript
  accepts single quotes, so an added `'user://carpet_smoke_shared_doc.json'` was invisible while the
  occurrence count stayed satisfied. Proven live — it wrote a machine-wide fixed name with the gate
  green. Also, the checked expression ran to end-of-line, so a `_pid` anywhere later on the line
  vouched for a fixed literal. Both closed and mutation-proven CAUGHT.

It also **upgraded hardening item 10 MINOR → MAJOR**: under *concurrent* same-directory export an
`ok:true` sidecar can still sit beside a carpet it never described (reproduced deterministically —
`instance_count=400` beside a 7-instance carpet, both processes exiting 0). The aliasing guard does not
address that; the root fix is `<carpet-stem>.metrics.json`. **Single-process export — every path the
gates and the owner currently use — is unaffected**, which is why it was deferred rather than blocking.

The lesson worth keeping: the two-phase sidecar was defended as "terminal" after round 4, and it had a
hole no objective gate could see. Green suites and green gates did not substitute for an adversary.

### Honest limitation on round 4 (superseded by round 5 above)
Rounds 1–3 were verified by independent lenses that never wrote the code. **Round 4 was not.** The
subagent budget was exhausted mid-round, so round 4's fixes were mutation-proven by the agent that
implemented them (weaker — the writing context is the weakest reviewer), plus the orchestrator's own
objective runs (suite, all five gates, `smoke.sh`) and one independent orchestrator-run mutation proof
of the **highest-risk** item: the concurrency gate that round 3 proved vacuous. That gate now goes RED
both on the exact previously-slipping regression and on a grep-defeating `_pid` decoy, with the real
file GREEN. **If you want one thing re-checked by a fresh lens, it is round 4's two-phase sidecar**
(`export_instances`) — the objective gates pass and the design is sound, but no independent reviewer
has attacked it.

---

## Owner-facing calls seeded (not guessed past)

- **`tasks/DECISIONS.md` D11 (NEW, OPEN) — the one worth your attention.** Our map `(-x,z,y)` and
  **Blender's own glTF exporter** `(x,z,-y)` are *both* det +1 and both yaw-sign-preserving; they
  differ by exactly a **180° yaw**. M4's deliverable is "carpet + a few mesh objects", so if you
  author both in one Blender scene and export the meshes via glTF, **the meshes land 180° rotated
  relative to the carpet**. Cheap to switch today (one line, one place, plus the smoke's expectation
  table); expensive once a scene is authored against the wrong one.
- **`tasks/2026-07-27-carpet-contract-hardening.md` (NEW, seeded not started)** — headed by a real
  cross-producer fail-open: **Splat Studio silently destroys a Blender carpet.** `open_doc` validates
  neither `schema` nor `frame`, so loading a `blender_zup` carpet drops all instances, adopts its
  Blender-frame `region`, and re-saves it stamped `frame:"godot"`. Task 6's scope said "do not touch
  Splat Studio", so it was seeded rather than fixed. Also carries loader strictness asymmetries
  (duplicate variant ids load the wrong variant's splats; `instances:[]` wipes the material buffer),
  the same `user://` race still latent in `carpet_perf.gd`, and two smaller items.

## Remainders / not built

- **Geometry-nodes / particle / collection-instance scatters are NOT exported.** Those are depsgraph
  instances, not objects; a GN `Instance on Points` scatter over a tagged proxy reads as **n=1**.
  Implementing depsgraph instancing is the owner-attended follow-on the task file excluded, so instead
  the docstring now says this plainly and the export **reports `scanned=/tagged=/hidden=` counts** so a
  silent n=1 is visible. `Shift+D`/`Alt+D` duplicates DO work (real objects). Hidden proxies **are**
  still exported (documented, behavior unchanged — didn't want to guess intent).
- **M5 note:** `build_proxies` writes the per-instance `seed` into a proxy custom property, so a proxy
  duplicated with `Shift+D` inherits its source's seed — two instances would share M5 wind phase.
  Harmless today (`seed` is reserved/unused); the wind task wants re-seed-on-duplicate or a
  position-derived seed.
- `region` is emitted in the **declared frame** under the existing key `ground_y` (no schema
  invention). The loader ignores `region`, so nothing breaks; any future `region` consumer must read
  `doc["frame"]` first.
- The interactive panel was exercised through `bpy.ops.splat.carpet_export` headless (same core), not
  by mouse. No `DISPLAY=:0` visual render of a Blender-authored carpet was in scope — headless
  `carpet_perf` is non-authoritative by design.
- Two Blender gotchas worth knowing, both cost real debugging time: a freshly linked object's
  `matrix_world` is **stale until `view_layer.update()`** (without it every instance exports at the
  origin), and `from __future__ import annotations` **breaks bpy operator property registration**
  (`NameError: name 'bpy' is not defined` at register time) — so that file must never carry the future
  import. There is a comment saying so.
