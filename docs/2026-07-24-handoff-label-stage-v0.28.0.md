# Handoff — `label` stage (material classifier v1) — v0.28.0

**Date:** 2026-07-24
**Task:** `tasks/2026-07-24-label-material-classifier.md` (Ready #1, scoped run)
**Commit:** `1663891` + tag `v0.28.0` (LOCAL — nothing pushed, `allow_push:false`)
**Factory:** armed → implemented → medium-tier panel → 2 BLOCKERs fixed + re-verified → shipped → disarmed.

## What shipped

CLAUDE.md pipeline **stage 4** (`label`), the piece M3 always needed. Before this,
`export` blanketed ONE constant label (default 2=leaf) over every Gaussian, so
`transmission` painted the whole asset uniform `trans=0.5` — pot/bark/ground wrongly
translucent. Now a per-Gaussian height+color classifier segments the cloud, `export`
preserves those labels, and `transmission` pins the opaque classes to 0.

| Area | Change |
|---|---|
| `precompute/stages/label.py` (NEW) | Reads `decompose.vply` (COLMAP frame, up=`-Y` default, `--up-axis` flag). Robust percentile height bands + albedo color rules (green-dominant → grass/leaf; low-green/structural → bark/ground; terracotta/red + compact → opaque). Rewrites ONLY the label column in place, fail-closed pre-write. `metrics_label.json` with a distribution gate. |
| `core/schema.py` | `LABELS += 4:"opaque"` (hard-surface bucket: pottery/rock/clay). Enum VALUE only — **no `SCHEMA_VERSION` bump** (bytes/field/header unchanged). |
| `stages/export.py` | Stops blanketing: in from-decompose mode preserves the `decompose.vply` label column (`label_source="decompose"`); `--label` is the neutral-path fallback only (`label_source="flag"`). Label sliced by the floater-prune keep-mask (index-aligned). |
| `core/ply_io.py` | `write/read_decompose_ply` gained an OPTIONAL `label` u8 column (appended last). Byte-identical when omitted. All PLY bytes still only here. |
| `stages/transmission.py` | `_OPAQUE_LABELS += "opaque"` — defense-in-depth pins the pot to `trans==0`. |
| `run.py` | `STAGE_ORDER = [ingest, train_base, decompose, label, export, transmission]`. `with_decompose` now also fires on `label` in stages. `--label-up-axis` passthrough. |
| `godot/relight/tools/relight_smoke.gd` | Label bound `>3` → `>4` (cross-language invariant #2 — same commit as the new label id). |
| `tests/test_label.py` (NEW) | 6 tests = the 3 spec gates. |

## Verification

- **Independent medium-tier panel** (correctness + regression judges + flow-verifier; none self-review).
- **2 BLOCKERs caught + fixed + re-verified in the main tree:**
  1. **`run.py:108` coupling** — `with_decompose = "decompose" in stages` silently dropped the
     label stage's output on the task's OWN prescribed re-run `--stages label,export,transmission`
     (decompose already done; re-running it is hours of GPU). Export took the neutral train_base
     path, re-blanketed `--label`, and the pot glowed again. Fixed:
     `with_decompose = ("decompose" in stages) or ("label" in stages)`. Re-verified by dispatch
     trace: `label,export,transmission` → `--from-decompose` present; lone `export` → neutral.
  2. **`relight_smoke.gd:150,168`** — the Godot data gate hard-rejected `label > 3` while the schema
     added `4=opaque`, so pot-containing heroes (the assets this task produces) would fail the
     documented pass/fail gate; the `schema.py` comment claiming Godot "does not switch on" label was
     factually false. Fixed: bound → `>4` + comment corrected.
- **Objective gates:** `pytest precompute/tests -q` = **155 passed** (149 + 6), re-run in the main
  tree post-fix. Build smoke (`SMOKE_REQUIRE_ASSET=1 bash precompute/smoke.sh`) = **SMOKE OK (38s)**,
  clean tree.
- **Flow-verifier artifact checks:** label rewrites only the label column; export preserves labels
  (not blanketed); transmission → opaque(4)+ground(0) `trans==0.0` exact, leaf/grass `>0`
  (pot-must-not-glow on real bytes); degenerate/bad-flag input exits nonzero with no clobber and no
  metrics written.

## Remainders (planner/owner — NOT this task)

1. **Real-hero + cactus regen (the payoff):** run `label→export→transmission` on the heroes and the
   cactus so each asset gets per-material `trans`. The correct driver command now works:
   `python precompute/run.py --asset <name> --stages label,export,transmission` (with_decompose fires
   on `label`, so export reads `decompose.vply` + `env_sh.json` — no hours-long decompose re-run).
   Tune the color/height thresholds per asset via the CLI flags; eyeball the `metrics_label.json`
   histogram. After that the M3 demo/gif becomes meaningful (per-material backlit glow, pot stays
   dark). This is the task's own explicit post-ship step.
2. **MINOR — distribution gate is weak on real data.** `_percentile_rank` always spreads ≥2 height
   bands, so the "no single class ≥95%" check is near-vacuous on a real asset — it still catches true
   blanket-degeneration (`n_classes>=2` fires the unit test), but not mere poor color separation. The
   golden-synthetic test is the load-bearing non-vacuous gate. A color-separation-aware distribution
   check is a v2 hardening slice.
3. **SAM-mask projection = v2** (accurate labels from source images + a SAM dependency = ask-first per
   CLAUDE.md). Deliberately NOT added.

## Scope / lanes

One stage + minimal export/transmission/run.py wiring + the 3 gates + the required Godot co-update.
No new dependencies. No `godot/addons/gdgs/` edits. No protected-source touches. Nothing pushed.
