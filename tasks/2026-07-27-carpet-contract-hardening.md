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

## 3. MINOR — `carpet_perf.gd` has the `user://` fixture race that `carpet_smoke.gd` just fixed
`godot/relight/tools/carpet_perf.gd` writes fixed `user://carpet_perf_tiny_a/b.vply`. Same class of
bug as the reproduced `carpet_smoke` collision (concurrent runs overwrite each other's fixtures
mid-parse → spurious RED). Fix: PID-suffix them, exactly as `carpet_smoke.gd` now does.

## 4. MINOR — the test suite OVERWRITES a real export metrics sidecar
`precompute/tests/test_blender_carpet_export.py` no longer *deletes* a pre-existing
`godot/gs_assets/metrics_carpet_export.json` (fixed), but the export it runs still **overwrites** it
while running. Fix: save/restore around the run, or point the e2e export at a scratch dir.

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

## 7. MINOR — `_cleanup_targets` is TOCTOU, not a guarantee
`precompute/tests/test_blender_carpet_export.py`. It snapshots which paths are absent BEFORE the test
creates anything, which fixes the reported deletion bug — but if the owner exports a real carpet into
`godot/gs_assets/` *between* the snapshot and the `finally`, the suite still deletes their
`metrics_carpet_export.json`. Subsumed if item 4 moves the e2e export to a scratch dir. (The variant
and carpet fixtures themselves are now PID-suffixed, so only the shared sidecar name is exposed.)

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
