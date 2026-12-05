# Gate matrix — every pipeline stage has a gate that can fail

Single source of truth for `precompute/tests/test_gate_matrix.py`: that test parses the table
below, checks one row per `run.STAGE_ORDER` stage (no unknown stages), and checks that every
test named in the `tests` column exists (AST lookup) and drives a refusal
(`pytest.raises(SystemExit…)` or an rc!=0 assertion, directly or via a same-file helper).

Conventions: gates `raise SystemExit(...)` / `sys.exit(...)` (never `assert`; survives `python -O`).
`train_base`'s `check_gates` refusals and `decompose` refusals exit **rc 3** (`GATE_REFUSED_EXIT`) after writing
`metrics_*_refused.json` and leaving the prior published artifacts byte-identical. `ingest`,
`label`, `export`, `transmission` exit with the FATAL text (string code → rc 1). `label`/`export`/`transmission`
refuse before any output write; **`ingest` does NOT** — `finalize` writes `metrics_ingest.json` first, then runs the
guards (so the metrics exist even on refusal). Only `export`'s `_refuse` sites (non-finite geometry, `unknown_labels`)
also write `metrics_export_refused.json`; its other refusals raise directly and write nothing. The decompose
baseline-`n_gaussians` refusal is a plain `SystemExit(str)` (rc 1) raised in `main` **before training and outside**
`persist_metrics_and_finalize` (no rc 3, no refused file). The `train_base` entry refusal (T18b; `main` calls
`ingest.refusal_reason` on the workspace before any GPU work) is the same shape: it exits with a string (rc 1), writes no
refused file and leaves any prior `train_base.ply` untouched. `ingest` itself, when it refuses, ALSO writes the
`ingest_refused.json` marker (`write_refusal_marker`, atomic tmp + `os.replace`; removed again by the next passing ingest)
that `train_base`, `run.py --asset` and `run.py --all-assets` re-judge via `refusal_reason`.

**What the tests column pins:** it pins gate-for-gate the gates that were mutation-tested (R33's 17 mutations + T38's closures:
each of those gates, mutated off ALONE, turns the named test red — T38's four closures are tabulated below; R33's 17
mutations are not re-listed here).
Other listed gate keys are covered at stage granularity only (the stage has ≥1 refusing test); they are not individually
mutation-proven. The checker (`test_gate_matrix.py`) requires each named
test to CALL the stage (`precompute.stages.<stage>` module alias, `finalize*` or `check_gates`, directly or through a
same-file helper) and to assert a refusal (`pytest.raises(SystemExit…)` or an `rc`/`returncode` `!=` comparison).

T38 closure evidence (each gate mutated off alone with `sed`, `precompute/tests/test_gate_closure.py` run, file restored with `git checkout --`):

| gate mutated alone | result |
|---|---|
| decompose `albedo_std` frozen-albedo check -> `if False:` | RED `test_decompose_frozen_albedo_finalize_gate_fires` (1 failed, 3 passed) |
| label `n_classes < min_classes` -> `if False:` | RED `test_label_min_classes_alone_fires` |
| label `max_frac > max_class_frac` -> `if False:` | RED `test_label_max_class_frac_alone_fires` |
| ingest `main` `finalize(...)` -> `pass` | RED `test_ingest_main_wiring_calls_finalize_unconditionally` (structural test; not in the tests column because it does not call the stage) |

Controls inside those tests: frozen-albedo passes with a real `albedo_std`; the `max_class_frac` data passes with `--max-class-frac 1.0`.

Row format: stage in backticks | gate keys/conditions | exit/refusal convention | tests (`file::name`, comma-separated) | mutation that must redden.

| stage | gate keys / conditions | exit / refusal | tests | mutation that must redden |
|---|---|---|---|---|
| `ingest` | `registered_frames>0`; `dense_images==registered_frames`; `mean_reproj_error_px` finite; `<2.0` (`low_registration` = WARNING only) | `sys.exit("[ingest] FAIL: …")`, string code; `metrics_ingest.json` is written BEFORE the guards, then on refusal `ingest_refused.json` is written (`write_refusal_marker`) and downstream consumers (`train_base` entry, `run.py` driver) refuse the workspace (see Conventions + driver row below) | `test_ingest_finalize.py::test_zero_registered_fails`, `test_ingest_finalize.py::test_dense_count_mismatch_fails`, `test_ingest_finalize.py::test_nonfinite_reproj_fails`, `test_ingest_finalize.py::test_reproj_budget_fails_at_boundary` | in `ingest.finalize` delete the `>= 2.0` check → `test_reproj_budget_fails_at_boundary` red; replace the `finalize(...)` call at the end of `ingest.main` with `pass` → structural (AST, not a refusal test, so NOT in the tests column) pin `test_gate_closure.py::test_ingest_main_wiring_calls_finalize_unconditionally` red |
| `train_base` | `n_final>0`; `n_final<=max_gaussians`; `n_test>0`; `psnr` finite; `psnr>=min_psnr`; finite xyz/scale/rot/opacity/sh and no zero-norm quaternion (T55, checked after the PSNR gates) | `check_gates` SystemExit → `finalize_train_base` writes `metrics_train_base_refused.json` (the metrics plus `refused: true` and `refused_reason`), prior ply+metrics untouched, `SystemExit(GATE_REFUSED_EXIT=3)` | `test_train_base_gate_order.py::test_refused_low_psnr_keeps_prior_pair`, `test_train_base_gate_order.py::test_refused_never_calls_write_ply`, `test_train_base_gate_order.py::test_refused_cap_leak_keeps_prior_pair`, `test_train_base_finite_gate.py::test_each_field_refused`, `test_train_base_finite_gate.py::test_zero_norm_quaternion_refused` | `check_gates`: `psnr < min_psnr` → `False` → `test_refused_low_psnr_keeps_prior_pair` red; or `GATE_REFUSED_EXIT = 0` → same test red; delete the `problems` raise at the end of `check_gates` → `test_each_field_refused` red |
| `decompose` | `n_gaussians>0`; no NaN/Inf in albedo/rough; `normal_unit_err<1e-3`; albedo∈[0,1]; `albedo_std>1e-3` (frozen-albedo); re-render budget `psnr >= tb_psnr − min_psnr_drop` (+ missing/non-finite baseline refuses); baseline `n_gaussians` match (`SystemExit(str)` rc 1 in `main`, see Conventions); `normal_sign` opposition/coverage/domain gates (no-op when the thresholds are None **or when `normal_sign` is absent** — programmatic `finalize` only; the CLI path always populates it) | SystemExit inside `finalize_decompose`; `persist_metrics_and_finalize` re-raises rc 3 (`GATE_REFUSED_EXIT`), refused metrics → `metrics_decompose_refused.json`, no consumable ply/env-SH written (baseline-`n_gaussians` refusal excepted: rc 1, no refused file) | `test_decompose.py::test_rerender_budget_gate_default_on_and_fails_closed`, `test_decompose.py::test_sign_consistency_gate_fires_and_tolerates_absence`, `test_decompose.py::test_finalize_writes_only_on_success`, `test_decompose.py::test_refused_run_exits_nonzero_and_does_not_clobber_metrics`, `test_decompose.py::test_baseline_psnr_consistency_helper` (baseline n_gaussians), `test_gate_closure.py::test_decompose_frozen_albedo_finalize_gate_fires` (frozen-albedo) | `enforce_rerender_budget`: `if psnr < budget:` → `if False:` → `test_rerender_budget_gate_default_on_and_fails_closed` red |
| `label` | `n_classes>=min_classes`; `max_class_frac<=0.95`; `n>0`; flag range checks (`--ground-pct` etc. in [0,1]); `min_classes` and `max_class_frac` are mutually redundant for a blanket (either alone refuses it) but each is independently pinned (T38); `unknown_labels==[]` is **defence-in-depth only — vacuous by construction (`classify` emits only schema ids; AUDIT-A1 A1-19) and NOT counted as the stage's gate** | pre-write `raise SystemExit("[label] FATAL: …")`; prior `--out` not clobbered | `test_label.py::test_blanket_classification_fails_gate_without_clobber`, `test_gate_closure.py::test_label_min_classes_alone_fires`, `test_gate_closure.py::test_label_max_class_frac_alone_fires` | `label.main`: neutralise `n_classes < args.min_classes` alone → `test_label_min_classes_alone_fires` red; neutralise `max_frac > args.max_class_frac` alone → `test_label_max_class_frac_alone_fires` red |
| `export` | `n>0` after prune; finite xyz/scale/rot, non-zero quat; `unknown_labels`; `any_nan`; `normal_unit_err`; albedo≥0; `validate_ranges`; `ring_normal_dot_up>=0.98` (aligned path only; `--no-align` deliberately ungated); aligned decompose export requires `--env-sh`; `--strict-align` (opt-in) refuses a SUSPECT alignment; no registered images in `--sparse`; env-SH key/shape/finite/magnitude | `raise SystemExit("[export] FATAL: …")` before any write; only `_refuse` sites (geometry, `unknown_labels`) write `metrics_export_refused.json`, other refusals raise directly; prior asset byte-identical | `test_export.py::test_export_empty_prune_fails_closed_without_clobber`, `test_export.py::test_export_decompose_range_violation_fails_without_clobber`, `test_export_finite_label_gates.py::test_nonfinite_scale_refused`, `test_export_align.py::test_aligned_decompose_without_env_sh_fails_closed`, `test_export_align.py::test_env_sh_missing_key_fails_closed`, `test_export_align.py::test_ring_metric_gate_catches_transform_regression` (ring_normal_dot_up) | `export.main`: delete the `if n <= 0:` empty-prune raise → `test_export_empty_prune_fails_closed_without_clobber` red; or drop the `--env-sh` missing-`ambient_sh` raise → `test_env_sh_missing_key_fails_closed` red |
| `transmission` | `n>0`; `n_other_label==0`; `--require-foliage`; no NaN/Inf in assigned trans; per-label `assigned_ok`; non-foliage trans==0; `counts_consistent` (independent count); trans∈[0,1]; final `schema.validate_ranges`; flag range; empty `--out` rejected | `raise SystemExit("[transmission] FATAL: …")` before any write; prior `--out` not clobbered | `test_transmission.py::test_counts_consistent_fires_when_per_label_count_wrong`, `test_transmission.py::test_landed_assignment_gate_fires_on_broken_mask`, `test_transmission.py::test_out_of_range_flag_fails_without_clobber`, `test_transmission.py::test_require_foliage_fails_without_foliage` | `transmission.main`: change the `counts_consistent` raise condition to never fire → `test_counts_consistent_fires_when_per_label_count_wrong` red |

Not gates (listed so nobody counts them): `label.unknown_labels` (above); `ingest` `low_registration` warning;
`export --no-align` orientation (documented-ungated). Driver-level refusals live outside the per-stage matrix: the lone-`export` guard in
`test_run_driver.py`, and run.py's ingest refusal (`--asset` refuses, `--all-assets` skips + lists and exits nonzero, when
`train_base`/`decompose` would consume an ingest-refused workspace without re-ingesting) plus the `train_base` entry
refusal in `test_ingest_refusal_marker.py`.
