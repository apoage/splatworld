> ⏸ **PARKED 2026-07-25 — reframed, not built.** Owner course-correction: building an open-vocab
> classifier is scaffolding around the v1 "constant trans per label" shortcut. `decompose` (GI-GS)
> already estimates opaque PBR (albedo/normal/roughness); the ONLY channel a classifier ever
> addressed is **transmission/translucency**, and standard PBR/material/seg models don't output it.
> Superseded by a survey of per-Gaussian **transmission-estimation** approaches (extend the inverse
> rendering vs a relightable-GS model that models translucency) — `docs/decisions.md` 2026-07-25 +
> `docs/2026-07-25-transmission-survey.md`. Revisit this classifier only if the chosen transmission
> path needs a labeling assist.

# `label` stage v2 — open-vocab segmentation backend (scaffold-isolated)

**Size/risk:** XL / high (adds a ~2.5 GB model dep in an isolated scaffold, new 2D→3D label-fusion
code, GPU inference over all source views). **Status:** READY — owner-decided 2026-07-24 ("go
straight to build", dep OK in isolated scaffold). See `docs/decisions.md` 2026-07-24 label-v2 entry.
**Why:** heuristic v1 (v0.28.0) produces a suspicious split (bark dominant 28%/35%, pot 8%↔25%) and
its distribution gate can't catch a physically-wrong-but-non-degenerate labeling. Benchmark against
— and likely replace with — a real open-vocab segmenter.

## Non-negotiables
- **Backend-selectable, heuristic stays default.** Add `label --method {heuristic,segmodel}`
  (default `heuristic`). The dep-free heuristic path MUST remain byte-for-byte unchanged and fully
  working when the scaffold is absent. `segmodel` degrades with a CLEAR error if scaffold missing —
  never a silent blanket, never a crash mid-write (fail-closed pre-write like `transmission.py`).
- **Isolation.** Model code + weights live under gitignored `scaffold/` (mirror the GI-GS pattern).
  Nothing under `scaffold/` is committed. Record the exact model + **confirmed license** in the
  handoff before any future vendor step; do NOT vendor in this task.
- **Author-time only** — no runtime/Godot change, no schema change, no `SCHEMA_VERSION` bump. Reuses
  the existing `label` enum (incl. `4=opaque`). All PLY I/O stays in `core/ply_io.py`.

## Deliverable — `segmodel` backend inside `stages/label.py`
1. **Model:** LangSAM / Grounded-SAM (GroundingDINO + SAM) in `scaffold/`. Text prompts → per-pixel
   labeled masks. Taxonomy prompt→label map (make it a table, tunable):
   `pot/pottery/clay/rock → opaque(4)`, `leaf/foliage → leaf(2)`, `grass → grass(1)`,
   `soil/dirt/ground → ground(0)`, `stem/branch/trunk/wood/bark → bark(3)`.
2. **2D→3D fusion:** for each source view (`assets/raw/<name>/colmap/dense/images`, poses via
   `core/colmap_io`), run seg → labeled mask. Project each Gaussian into the views it is **visible**
   in (reuse gsplat depth/visibility — the projection primitives already exist in `decompose.py`),
   read the mask label at its pixel, **majority-vote** across views. Low agreement / unseen →
   **fall back to the heuristic label** for that Gaussian (never blanket). Write the `label` column
   back to `decompose.vply` exactly as v1 does.
3. **Benchmark (folded in):** emit `metrics_label_bench.json` — confusion matrix + per-class IoU of
   `segmodel` vs `heuristic` on the same asset, plus each method's histogram. This is the data the
   owner uses to decide whether `segmodel` becomes the default (a SEPARATE later decision — this
   task does NOT flip the default).

## Gates (staged so it fails fast on the real risk)
1. **FAIL-FAST 2D sanity** (do this FIRST, before fusion): run seg on ~5 source views of pxl_144634
   with the taxonomy prompts; assert a pot/opaque mask and a leaf mask are each found on ≥1 view
   with non-trivial area. If the model can't even find the pot in 2D, STOP and report — do not build
   the fusion around a model that doesn't work on this data.
2. **Fusion sanity:** per-Gaussian labels produced for a hero; no crash on occlusion/unseen;
   fallback path exercised (a Gaussian seen by 0 views gets the heuristic label, logged count).
3. **Benchmark emitted + non-vacuous:** `metrics_label_bench.json` has a real confusion matrix
   (not all-diagonal-by-construction); a test that fails if segmodel silently returned the heuristic
   labels verbatim (the two methods must be able to DISAGREE).
4. **No-regression + dep-free:** with `scaffold/` absent, `--method heuristic` (default) is
   unchanged and the full existing suite (155) stays green; `--method segmodel` errors cleanly.
5. **End-to-end invariant holds:** after `label --method segmodel → export → transmission`, the
   pot-must-not-glow gate still passes (opaque `trans==0`).

## Scope / stop
- The `segmodel` backend + fusion + benchmark ONLY. Do NOT flip the default away from `heuristic`,
  do NOT vendor the model out of `scaffold/`, do NOT touch runtime/Godot/schema.
- If gate 1 fails (model can't segment this data), STOP and hand back the 2D-seg findings — that is a
  valid, valuable outcome, not a failure of the task.
- After it ships, the planner runs the benchmark on both heroes + eyeballs, then a SEPARATE decision
  picks heuristic-vs-segmodel-default and whether to vendor the model.
