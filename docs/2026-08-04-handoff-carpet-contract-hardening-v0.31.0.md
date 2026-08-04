# Handoff — carpet-contract hardening SHIPPED v0.31.0 (2026-08-04)

Scoped factory run over `tasks/2026-07-27-carpet-contract-hardening.md`, **items 1, 2, 3, 10 only**.
Commits `c90afe0` (work, tag `v0.31.0`) + `5e78110` (owner config). **Nothing pushed**
(`allow_push: false`).

## What shipped

| Item | Shipped state |
|---|---|
| **1** (MAJOR) | Splat Studio fails closed on documents it would destroy — refuses when the replay is EMPTY while saved `instances[]` is non-empty; drift loads and warns |
| **2** | Loader requires `yaw`/`scale`, rejects duplicate variant ids, warns on `instances: []`; `validate_doc` finally mirrors it |
| **3** (MINOR) | `user://` fixtures PID-suffixed in `carpet_perf`, `carpet_smoke`, `splat_studio_smoke` **and** in product code (`splat_studio.gd::_rebuild`) |
| **10** (MAJOR) | Sidecar `<carpet-stem>.metrics.json` with an **injective** derivation + `.metrics.json` reserved as an `--out` suffix. **Subsumes items 4 and 7** |
| 6 | One-line `metrics["out"]` realpath fix folded in |

Suite **262 → 281**. `carpet_smoke` / `splat_studio_smoke` / `carpet_perf` / `relight_smoke` /
`smoke_test` all PASS. Build gate `SMOKE OK (114s)`. 6/6 and 10/10 concurrent studio smokes clean.

## The part worth reading: this run needed THREE fix cycles

The first cut passed its own gates and self-reported clean. It was not clean.

1. **Round 1 — 1 BLOCKER + 3 MAJOR.** Item 10 claimed the aliasing class was "structurally
   impossible" while *deleting* v0.30.1's refusal of `--out` onto a sidecar path: `meadow.json` and
   `meadow.instances.json` both derived `meadow.metrics.json`, and an unrelated export would
   silently overwrite a real carpet at `*.metrics.json` — rc=0/PASS, a harm the **pre-change code
   refused**. Item 1 guarded `frame` when the real destroy mechanism is *unreplayability*, so a
   godot-frame instances-only carpet (anything `carpet_perf` writes or a human hand-authors) still
   went to `instances: []`, and the author's live session was zeroed before any save. Reproduced on
   a real 9-instance carpet, 9→0.
2. **Round 2 — 1 MAJOR + 3 MINOR.** `splat_studio.gd::_rebuild` funnelled every rebuild through one
   machine-wide `user://splat_studio_autosave.json`. Two concurrent studio sessions cross-loaded
   each other's carpets, and the harness measured **~21% flaky (9 FAIL in 42 runs)** — with the
   spurious RED landing inside the two gates this very work had added, slandering its own fix.
3. **Round 3 — 1 MAJOR, and it was the orchestrator's fault.** The round-1 fix spec said "refuse on
   `integrity == false`", which is broader than the harm. That rejected documents the studio *itself
   authored* whose saved `instances[]` had been hand-nudged — they replay correctly and rebuilt fine
   before — and would have hard-version-locked every saved studio doc the day `apply_ops` or the RNG
   changed. Its error even printed `replayed 2, doc holds 2` while claiming the instances would be
   dropped. Now pinned **two-sided**: revert to the broad predicate and the drift row goes red;
   widen it and the destroy row goes red.

**Lessons worth keeping.** (a) The writing context is the weakest reviewer — three of four items had
a false claim in their own DONE note or code comment. (b) One-sided mutation proofs let the opposite
error in; predicates need proving from both directions. (c) A gate whose fixtures are machine-wide is
not evidence, and this run found that bug *inside its own gate*. (d) A fix spec can introduce
defects — round 3's MAJOR came from the orchestrator, not the implementer.

## Verification

Four lenses (correctness / fail-closed / regression / end-to-end flow), three run twice. Round 2's
agents were killed mid-run by a session-usage limit and resumed from transcript against a
byte-identical tree. The orchestrator re-verified the BLOCKER and both MAJOR predicates **by hand**
rather than on report: derivation injectivity over 8 legal spellings before and after, the reserved
suffix with a surviving victim carpet, `validate_doc`'s gap, `open_doc`'s hardcoded `integrity: true`
read in source, `splat_studio_smoke`'s zero PID-suffixing counted directly, and the autosave
confirmed transient scratch (single repo reader) *before* authorizing its rename — which is what made
that a bug fix rather than a product change.

Full detail: `.dark-factory/verdicts/current.json`.

## Remainders — planner/owner, NOT shipped

- **D11 is still the owner's call** (our `(-x,z,y)` vs Blender glTF's `(x,z,-y)`, 180° apart).
  Decide before authoring a mixed Blender scene (carpet + glTF mesh props).
- Items **5, 8, 12, 13** and notes **9, 11** remain OPEN and untouched.
- **Seed-worthy (found by the panel, deliberately out of scope):** `carpet_loader.gd:153/:186` use
  the `String()` constructor on doc-controlled values — a wrong-*typed* `schema`/`frame` is a hard
  SCRIPT ERROR and `load_carpet` returns an empty dict, so callers fail closed *by accident* with an
  empty diagnostic. The new `scatter_core` code documents this exact hazard and uses `str()`; the
  loader's twin sites were left alone as pre-existing.
- Disclosed residuals: a carpet a human hand-places at a `*.metrics.json` name is still overwritable
  (the exporter can no longer create that precondition); two concurrent exports of the SAME carpet
  stem still race; the Blender UI operator yields the append-branch sidecar name and never reports
  it; `load_from` is still non-atomic past the header+empty-replay refusal (docstring now scoped to
  what is actually guaranteed).
- Low-confidence side-observation from the flow-verifier, unprompted and unverified: a `commit_fill`
  with `count 4` and equal a/b weights expanded to four `variant:"a"` instances. May be normal for
  that seed — worth a look if anyone touches `apply_ops` weight distribution.

## Config change (owner, this session)

`.dark-factory/config.json` gained the skill's optional `models` block — implementer / judge /
flow_verifier / visual_judge on **sonnet**, `escalate_to: opus`. Round 3 ran on sonnet under it.
Note the fan-out is where a pass's cost lives, so this is the lever that matters.

## Next

The queue's Ready #1 row is now shipped. Live threads: **D11** (owner call, cheap today and
expensive once a mixed scene is authored) and the post-M4 asset-quality track (Cycles→GS A/B
harness), the latter gated on the owner's labeling-path design.
