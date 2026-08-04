# Handoff — carpet-contract hardening ARMED (2026-07-29)

Previous: `lore/handoff_2026-07-23_vply-cleanup-roundtrip.md`

- **Branch:** main · **Working dir:** /home/lukas/splatworld
- **Session focus:** shipped + planner-verified a long run of splat work (label stage v0.28.0 →
  schema-v2 emission v0.29.0/.1 → M4 Blender carpet-export v0.30.0/.1); reframed material-quality
  (transmission/SSS + emission population DEFERRED pending the owner's labeling path); recorded the
  Blender-interop invariant; moved D10 out to its own project; pushed everything through v0.30.1;
  armed the scoped carpet-contract-hardening run (items 1/2/3/10) — **which will run in a FUTURE
  session, not this one.**

## Confirmed compaction rubric (chandoff 2026-07-29)

```
KEEP IN FULL:
- FACTORY ARMED (state.json armed:true, implementer_session:null) for the scoped
  carpet-contract-hardening run — WILL RUN IN A FUTURE SESSION, not this one.
  Scope = items 1/2/3/10 of tasks/2026-07-27-carpet-contract-hardening.md:
  (1) Splat Studio fail-closed on a blender_zup doc [MAJOR, the headline];
  (2) loader rejects dup variant ids + requires scale/yaw + logs instances:[];
  (3) carpet_perf user:// fixture PID-suffix; (10) sidecar rename
  metrics_carpet_export.json -> <carpet-stem>.metrics.json (SUBSUMES items 4+7,
  makes out-vs-sidecar aliasing STRUCTURAL). Deferred: 5/6/8/12/13, notes 9/11, D11.
  NEXT SESSION: check if it ran -> planner-verify GREEN (mutation-prove item 1: guard
  removed reproduces the silent-destroy) -> reconcile queue -> disarm.
- Material-quality is REFRAMED + DEFERRED: transmission/SSS per-Gaussian fit AND emission
  POPULATION both wait on the owner's data-labeling/value-assignment path (owner's design,
  not built). Format IS provisioned (trans + emission, schema v2). Post-M4 asset-quality
  track = controlled Cycles->GS A/B harness (author shapes -> Cycles GT -> reconstruct
  splats -> A/B vs GT -> patch -> apply to real). Reconstruction bets = 2DGS/MCMC in train_base.
- Blender-interop INVARIANT (docs/decisions.md 2026-07-28): extended per-splat data NEVER
  round-trips Blender; Blender emits INSTRUCTIONS only (layout instances.json / cleanup
  mask.json = select-not-edit by stable index), ply_io applies to the master .vply.
  Teach-Blender/Cycles-relit-render deferred; strip->reattach rejected (reattach fragile).
- OPEN owner call D11: Blender->Godot yaw vs glTF differ 180deg. Answer "glTF" (switch loader
  carpet_loader.blender_to_godot_pos to (x,z,-y)) or "keep" (shipped (-x,z,y) forward-to-forward).
  Decide BEFORE authoring a mixed Blender scene (carpet + glTF mesh props).

COMPRESS + POINT:
- Ship history v0.28.0 (label stage) / v0.29.0+v0.29.1 (schema-v2 emission + doc sweep) /
  v0.30.0+v0.30.1 (M4 Blender carpet-export, fail-open fixes) -> one line; detail in
  docs/decisions.md + per-version docs/*handoff*.md. All PUSHED through v0.30.1.
- D10 (dark-factory multiline) -> MOVED OUT to its own project 2026-07-27; no longer a
  splatworld wall (DECISIONS D10 row).
- Competitor MediaStorm/UGRS -> private memory reference-competitor-mediastorm-ugrs
  (their relighting = vaporware on our axis; public repo kept competitor-neutral).
- label-v2 segmodel classifier -> PARKED (reframe); heuristic label stage v0.28.0 stays a
  coarse dep-free labeler, NOT the transmission strategy.

DROP:
- the recurring "queue is dry / all owner-gated" status refrains.
- disarm/arm git-gate dance mechanics (known recurring pattern).
- the pre-push scan /media/lukas false-positive mechanics (paths already public in CLAUDE.md).
- cactus/foliage viewer launch-and-verify debugging.

VERBATIM ANCHORS:
- HEAD 6bd622d; origin/main pushed through afed34a; 2 unpushed (f495762 Blender-interop
  decision + 6bd622d hardening-arm). Tags on remote through v0.30.1.
- Frame maps: shipped loader = (-x_b, z_b, y_b); Blender glTF = (x_b, z_b, -y_b); differ 180deg yaw.

UNCERTAIN:
- Whether the hardening run will have already run (in the other session) before next planner turn.
- Item 10 pulled INTO the run despite the earlier "defer item 10" — flag in case the owner
  wanted it left out.
```

## Git state (safety net)
```
6bd622d (HEAD) Planner: arm scoped carpet-contract-hardening run (items 1/2/3/10)
f495762 docs: record Blender-interop architecture — extended data never round-trips Blender
afed34a Planner: reconcile queue — M4 task 6 (Blender carpet-export) SHIPPED v0.30.1 (planner-verified)
d4ca10d Fix two MAJOR findings from the fifth verification round (v0.30.1)
5109f0e M4 task 6: Blender carpet-export addon (v0.30.0)
```
`git status --short`: clean. **origin/main pushed through `afed34a`; 2 unpushed (`f495762`,
`6bd622d`)** (allow_push:false — owner pushes on request). Tags on remote through `v0.30.1`.
Factory **ARMED** (`state.json` armed:true, `implementer_session:null`) — the hardening run is
pending and will execute in a separate implementer session.

## Next action
Check whether the carpet-contract-hardening run (items 1/2/3/10) executed in the other session; if
so, planner-verify GREEN (mutation-prove item 1 = Splat-Studio-fail-closed-on-blender_zup: guard
removed → silent-destroy reproduces; item 10 sidecar rename genuinely subsumes 4+7; pytest green in
the MAIN tree), reconcile the queue banner, disarm. Then the two live threads are the D11 convention
call and the post-M4 asset-quality track (Cycles→GS A/B harness), the latter gated on the owner's
labeling-path design. Read order: CLAUDE.md + MEMORY.md → docs/decisions.md tail → tasks/QUEUE.md +
DECISIONS.md → this handoff.
