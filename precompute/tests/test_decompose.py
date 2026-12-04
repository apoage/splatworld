"""M2b Phase C — decompose golden test + the depth->normal world-frame unit test.

Two gates:

1. test_depth_to_normal_world_frame (CPU, pure torch) — the REQUIRED frame test.
   The pure-torch depth->normal pipeline is the single biggest convergence risk:
   it drives the weight-1.0 stage-1 normal-consistency loss and is detached into
   stage 2, so a camera-vs-world frame mix-up fails silently and permanently
   poisons the albedo split. The golden test freezes normals and CANNOT catch it,
   so we pin it here: feed an analytic planar depth map at a NON-trivial pose and
   assert the recovered WORLD normal equals the analytic plane normal (this checks
   R_c2w / cam_center are used correctly). A negative control confirms the test has
   teeth — skipping the rotation would give a different normal.

2. test_golden_albedo_recovery (CUDA, gsplat) — the CLAUDE.md golden test.
   ~50 Gaussians on a curved dome with KNOWN per-Gaussian albedo, lit by a KNOWN
   degree-2 SH environment (NOT a delta). ~10 synthetic views are rendered through
   the SAME forward path decompose optimizes. From a constant-albedo / grey-env
   start, decompose recovers the albedo from pixels alone to MAE < 0.05/channel.
   The env DC is PINNED (frozen at the known scale) so the global albedo<->env
   gauge cannot make the assertion spurious (albedo in [0.2,0.8] is interior to the
   sigmoid, so sigmoid+positivity does NOT pin the gauge). Normals + roughness are
   frozen to isolate albedo. This is also the regression gate for the GI-GS
   frozen-albedo LR-ramp bug (phase-A finding #6).
"""
import json
import math
import os

import numpy as np
import pytest
import torch
import torch.nn.functional as F

from precompute.stages import decompose as D
from precompute.core import ply_io, sh_env
import require_flags


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def _look_at_colmap(eye, target, device="cpu"):
    """Build a COLMAP-convention (x-right, y-down, +z-forward) world->cam viewmat
    [4,4] for a camera at `eye` looking at `target`. Returns (viewmat, R_c2w, C)."""
    eye = torch.as_tensor(eye, dtype=torch.float32, device=device)
    target = torch.as_tensor(target, dtype=torch.float32, device=device)
    f = F.normalize(target - eye, dim=0)                 # cam +z (forward)
    down_hint = torch.tensor([0.0, 1.0, 0.0], device=device)  # COLMAP y is down
    r = F.normalize(torch.cross(down_hint, f, dim=0), dim=0)   # cam +x (right)
    d = torch.cross(f, r, dim=0)                          # cam +y (down)
    R_c2w = torch.stack([r, d, f], dim=1)                 # columns = cam axes in world
    R_w2c = R_c2w.t()
    t = -R_w2c @ eye
    V = torch.eye(4, device=device)
    V[:3, :3] = R_w2c
    V[:3, 3] = t
    return V, R_c2w, eye.clone()


# ----------------------------------------------------------------------------
# 1. depth -> world normal frame test (CPU)
# ----------------------------------------------------------------------------
def test_depth_to_normal_world_frame():
    torch.manual_seed(0)
    H = W = 64
    fpx = 100.0
    K = torch.tensor([[fpx, 0.0, W / 2], [0.0, fpx, H / 2], [0.0, 0.0, 1.0]])

    # non-trivial pose (NOT identity R_c2w) so the test exercises the rotation
    eye = [1.5, -1.0, -3.0]
    V, R_c2w, C = _look_at_colmap(eye, [0.0, 0.0, 0.0])
    f = R_c2w[:, 2]                                       # forward
    r = R_c2w[:, 0]
    d = R_c2w[:, 1]

    # a plane through the origin whose normal faces the camera (n0.f < 0) and is
    # tilted off the optical axis (has right/down components) so depth varies.
    n0 = F.normalize(-f + 0.25 * r + 0.1 * d, dim=0)

    # analytic depth: for pixel ray dir (cam) with z==1, world ray = R_c2w @ dir,
    # P = C + s*ray, plane n0.P = 0. Because (R_w2c C + t)==0 and R_w2c R_c2w = I,
    # the camera-space z of P equals s, so depth == s.
    dirs = D._pixel_ray_dirs(H, W, K)                    # [H,W,3] camera, z==1
    ray_world = torch.einsum("ij,hwj->hwi", R_c2w, dirs)  # [H,W,3]
    num = -(n0 @ C)
    den = torch.einsum("hwi,i->hw", ray_world, n0)
    depth = num / den                                    # [H,W]
    assert (depth > 0).all(), "test setup: some rays do not hit the plane in front"

    normal, valid = D.depth_to_normal_world(depth, K, R_c2w, C)

    # interior (central differences are valid away from the border)
    inner = normal[2:-2, 2:-2, :].reshape(-1, 3)
    n0b = n0.reshape(1, 3)
    err = (inner - n0b).abs().max().item()
    assert err < 1e-3, f"world normal deviates from analytic plane normal by {err:.2e}"
    assert valid[2:-2, 2:-2].all()

    # negative control: the WRONG (camera-frame) normal must differ from n0 — proves
    # the assertion above genuinely depends on the R_c2w rotation being applied.
    P_cam = dirs * depth[..., None]
    Px = torch.zeros_like(P_cam); Py = torch.zeros_like(P_cam)
    Px[:, 1:-1, :] = P_cam[:, 2:, :] - P_cam[:, :-2, :]
    Py[1:-1, :, :] = P_cam[2:, :, :] - P_cam[:-2, :, :]
    n_cam = F.normalize(torch.cross(Px, Py, dim=-1), dim=-1)[2:-2, 2:-2, :].reshape(-1, 3)
    n_cam_mean = F.normalize(n_cam.mean(0), dim=0)
    assert (n_cam_mean - n0).abs().max().item() > 0.1, \
        "camera-frame normal coincides with world normal — pose too trivial to test the frame"

    # cam_center control. cam_center completes the frame conversion
    # P_world = R_c2w @ P_cam + cam_center. IMPORTANT: the recovered NORMAL is (correctly)
    # translation-invariant — a constant cam_center cancels in BOTH the neighbour
    # differencing AND the orient-to-camera view vector (cam_center - P_world ==
    # -R_c2w @ P_cam) — so no cam_center value can change or poison the normal (a good
    # robustness property, not a gap; the load-bearing frame risk is the R_c2w rotation,
    # covered by the control above). We therefore exercise cam_center where it actually
    # bites: the WORLD-point reconstruction (the exact P_world formula the function uses).
    # With the correct cam_center the back-projected points lie on the analytic plane;
    # a wrong cam_center shifts them off it.
    P_world = torch.einsum("ij,hwj->hwi", R_c2w, P_cam) + C
    on_plane = torch.einsum("hwi,i->hw", P_world, n0).abs().max().item()
    assert on_plane < 1e-3, f"correct cam_center: world points must lie on the plane ({on_plane:.2e})"
    P_world_bad = torch.einsum("ij,hwj->hwi", R_c2w, P_cam) + (C - 2.0 * n0)
    off_plane = torch.einsum("hwi,i->hw", P_world_bad, n0).abs().max().item()
    assert off_plane > 1.0, \
        f"a wrong cam_center must move the world reconstruction off the plane ({off_plane:.2e})"


def test_median_blur3_denoises():
    """MINOR-5a: the spec'd 3x3 median blur on the depth-normal is present and works
    (removes a single-pixel outlier, preserves shape)."""
    x = torch.zeros(5, 5, 1)
    x[2, 2, 0] = 10.0                                    # single hot outlier
    y = D._median_blur3(x)
    assert y.shape == x.shape
    assert y[2, 2, 0].item() == 0.0, "3x3 median did not remove a single-pixel outlier"


# ----------------------------------------------------------------------------
# 1b. material LR-ramp regression fence (MAJOR-1) — protects the phase-A #6 fix
# ----------------------------------------------------------------------------
def test_material_lr_ramp_starts_at_stage2():
    """The material LR ramp MUST key off the ACTUAL stage-2 start
    (iteration - pbr_iteration), NOT a hardwired constant. GI-GS hardwired
    `iteration - 30000`, which pins the albedo LR to 0 for any run shorter than 30k
    iters -> the frozen-albedo bug (phase-A #6). Reverting decompose.material_lr's
    offset to a constant makes this test FAIL. The golden test CANNOT catch this — it
    runs its own fixed-LR loop and never touches material_lr / main()'s schedule."""
    pbr_it, iters, lr0 = 3000, 7000, 0.01
    # main() enters stage 2 at it > pbr_iteration; the FIRST stage-2 iter has a LIVE LR
    first = D.material_lr(pbr_it + 1, pbr_it, iters, lr0)
    assert first > 0.0, "albedo LR is 0 at the first stage-2 iter (frozen-albedo regression)"
    assert first == pytest.approx(lr0, rel=0.05), f"first stage-2 LR {first} not ~lr0"
    # deep in stage 1 (well before the boundary): LR is 0 — ramp anchored at stage-2 start
    assert D.material_lr(pbr_it - 500, pbr_it, iters, lr0) == 0.0
    # last iteration: decayed toward lr0 * 0.01
    assert D.material_lr(iters, pbr_it, iters, lr0) == pytest.approx(lr0 * 0.01, rel=0.05)
    # the ramp shifts WITH pbr_iteration: a hardwired `- 30000` offset would give 0 at
    # the first stage-2 iter for ANY pbr_iteration below ~30k -> this catches the revert
    # regardless of the specific pbr_iteration chosen.
    for pit in (200, 3000, 6000):
        assert D.material_lr(pit + 1, pit, iters + pit, lr0) > 0.0, \
            f"first stage-2 LR is 0 for pbr_iteration={pit} (hardwired-offset regression)"


# ----------------------------------------------------------------------------
# fail-closed gates (MAJOR-2 / MINOR-3 / MINOR-4) — bound to the shipped helpers
# ----------------------------------------------------------------------------
def test_rerender_budget_gate_default_on_and_fails_closed():
    """CLAUDE.md invariant #8. MAJOR-2: the gate is DEFAULT ON (CLI default 1.5) and a
    decompose that re-renders far below train_base exits nonzero. MINOR-3: a requested
    gate with no train_base baseline REJECTS instead of silently passing."""
    # default-on: the shipped CLI default is a real number (not None -> gate active)
    assert D.DEFAULT_MIN_PSNR_DROP == 1.5

    # within budget -> passes (no raise): 29.0 >= 30.0 - 1.5
    D.enforce_rerender_budget(29.0, True, 30.0, D.DEFAULT_MIN_PSNR_DROP)

    # MAJOR-2: appearance soaked into env -> 12 dB vs train_base 30 dB -> reject
    with pytest.raises(SystemExit):
        D.enforce_rerender_budget(12.0, True, 30.0, D.DEFAULT_MIN_PSNR_DROP)

    # MINOR-3: gate active but baseline unavailable -> reject (cannot verify)
    with pytest.raises(SystemExit):
        D.enforce_rerender_budget(29.0, True, None, D.DEFAULT_MIN_PSNR_DROP)

    # non-finite held-out PSNR while gating -> reject (cannot verify)
    with pytest.raises(SystemExit):
        D.enforce_rerender_budget(float("nan"), False, 30.0, D.DEFAULT_MIN_PSNR_DROP)

    # explicitly disabled (None) -> never raises, even on a terrible PSNR
    D.enforce_rerender_budget(1.0, True, 30.0, None)


def test_sign_consistency_gate_fires_and_tolerates_absence():
    """Normal-sign-consistency gate (task 2026-07-15). FAILS closed when the shipped
    normals still carry random-signed domains (multi-scale opposition > gate) or
    near-cancel (degenerate-mean > gate); passes when both are within budget; and is a
    no-op when metrics carries no 'normal_sign' block (finalize's synthetic-metrics tests)
    or the thresholds are None (experiment opt-out)."""
    def m(opp8, oppd, deg, max_opp=0.05, max_deg=0.005):
        return {"normal_sign": {
            "opposition_8nn": {"frac_opposed": opp8},
            "opposition_domain": {"frac_opposed": oppd},
            "degenerate_mean_frac": deg,
            "max_opposition": max_opp, "max_degenerate_mean": max_deg}}

    # within budget -> passes (no raise)
    D.enforce_sign_consistency(m(0.01, 0.02, 0.001))
    # 8-NN opposition over gate -> reject
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(m(0.30, 0.01, 0.001))
    # domain-scale opposition over gate (the audit's 18-20%) -> reject
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(m(0.01, 0.20, 0.001))
    # degenerate-mean over gate -> reject
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(m(0.01, 0.02, 0.10))
    # thresholds None (experiment opt-out) -> never raises even on terrible numbers
    D.enforce_sign_consistency(m(0.30, 0.20, 0.10, max_opp=None, max_deg=None))
    # no 'normal_sign' block (synthetic-metrics finalize tests) -> no-op
    D.enforce_sign_consistency({"n_gaussians": 8})


def test_sign_gate_fail_closed_on_undersampled_domain():
    """ABSOLUTE-OVERRIDE (radius) mode fail-closed: a fixed --sign-opposition-radius fail-OPENS
    when it captures no neighbour pairs — frac_opposed reads 0.0 ('clean') though it measured
    NOTHING. enforce_sign_consistency must FAIL-CLOSED on that (mirror enforce_rerender_budget:
    refuse when it cannot verify), NOT let a 0.0-from-no-data reading pass. (The DEFAULT path is
    per-point adaptive — its coverage-fraction floor is covered by
    test_sign_gate_adaptive_coverage_floor.)"""
    def block(dom, min_nb=4.0, max_opp=0.05):
        return {"normal_sign": {
            "opposition_8nn": {"frac_opposed": 0.02},
            "opposition_domain": dom,
            "degenerate_mean_frac": 0.001,
            "min_domain_neighbors": min_nb,
            "max_opposition": max_opp, "max_degenerate_mean": 0.005}}

    # captured NOTHING (radius too small for the gauge): 0 query pts w/ neighbours,
    # mean_neighbors 0, frac_opposed 0.0 -> RAISE rather than false-pass.
    empty = {"scale": "radius", "radius": 0.1, "n_query": 200, "n_query_with_neighbors": 0,
             "n_pairs": 0, "mean_neighbors": 0.0, "frac_opposed": 0.0, "frac_strong_opposed": 0.0}
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(block(empty))

    # captured a stray handful (mean_neighbors below the floor) -> still RAISE.
    thin = {"scale": "radius", "radius": 0.1, "n_query": 200, "n_query_with_neighbors": 5,
            "n_pairs": 6, "mean_neighbors": 0.03, "frac_opposed": 0.0, "frac_strong_opposed": 0.0}
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(block(thin))

    # well-sampled AND within budget -> passes (no raise).
    good = {"scale": "radius", "radius": 0.12, "n_query": 200, "n_query_with_neighbors": 200,
            "n_pairs": 8000, "mean_neighbors": 40.0, "frac_opposed": 0.02, "frac_strong_opposed": 0.005}
    D.enforce_sign_consistency(block(good))

    # experiment opt-out (max_opposition None) -> under-sampling never raises either.
    D.enforce_sign_consistency(block(empty, max_opp=None))


def test_sign_gate_adaptive_coverage_floor():
    """FIX A (task 2026-07-15 cycle 3): the DEFAULT per-point adaptive domain pass reports a
    per-point coverage_frac; enforce_sign_consistency FAILS CLOSED when it is below
    min_domain_coverage_frac — a whole-cloud AVERAGE must NOT be the guard, and 'measured
    nothing on part of the cloud' is never read as 'clean'."""
    def block(dom, min_cov=0.9, max_opp=0.05):
        return {"normal_sign": {
            "opposition_8nn": {"frac_opposed": 0.02},
            "opposition_domain": dom, "degenerate_mean_frac": 0.001,
            "min_domain_neighbors": 4.0, "min_domain_coverage_frac": min_cov,
            "max_opposition": max_opp, "max_degenerate_mean": 0.005}}

    # coverage below the floor (duplicate-heavy / degenerate) -> RAISE even with frac_opposed
    # low, because most of the cloud could not be measured at its own domain scale.
    thin = {"scale": "adaptive", "n_query": 3000, "n_query_adequate": 580,
            "coverage_frac": 0.19, "frac_opposed": 0.0, "frac_strong_opposed": 0.0,
            "mean_neighbors": 5.0, "global_spacing": 0.07}
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(block(thin))

    # well-covered AND within budget -> passes (no raise).
    good = {"scale": "adaptive", "n_query": 3000, "n_query_adequate": 2990,
            "coverage_frac": 0.997, "frac_opposed": 0.02, "frac_strong_opposed": 0.004,
            "mean_neighbors": 60.0, "global_spacing": 0.02}
    D.enforce_sign_consistency(block(good))

    # well-covered BUT opposition over gate (the CASE-D signature) -> RAISE.
    broken = {"scale": "adaptive", "n_query": 4500, "n_query_adequate": 4500,
              "coverage_frac": 1.0, "frac_opposed": 0.058, "frac_strong_opposed": 0.03,
              "mean_neighbors": 90.0, "global_spacing": 0.02}
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(block(broken))

    # experiment opt-out (max_opposition None) -> low coverage never raises either.
    D.enforce_sign_consistency(block(thin, max_opp=None))


def test_domain_gate_end_to_end_case_d_false_pass_now_fails():
    """FIX A integration (task 2026-07-15 cycle 3): the CASE-D archetype (dense agreeing ground
    + sparse randomly-signed foliage domains) is a VERIFIED false-pass of the old global-radius
    domain pass. Drive it through the REAL default (per-point adaptive) metric + the real gate:
    the adaptive metric measures the foliage domains (> 5%) so enforce_sign_consistency FAILS —
    the gate no longer false-passes a density-nonuniform broken asset."""
    from precompute.core import normals
    from precompute.tests import test_normals as TN
    xyz, n, _is_fol = TN._dense_ground_sparse_foliage()
    idx = normals.knn_indices(xyz, 8)

    # OLD global-radius pass: false 'clean' (< 1%) yet whole-cloud avg neighbours satisfied.
    med = normals.median_knn_distance(xyz, idx=idx)
    o_global = normals.signed_opposition_frac(xyz, n, radius=4.0 * med, sample=None)
    assert o_global["frac_opposed"] < 0.01 and o_global["mean_neighbors"] > 4.0   # would false-pass

    # NEW default: per-point adaptive -> measures the sparse foliage domains -> gate FIRES.
    opp_dom = normals.signed_opposition_adaptive(
        xyz, n, idx=idx, spacing_mult=D.DOMAIN_RADIUS_SPACING_MULT, min_neighbors=4.0, sample=None)
    assert opp_dom["frac_opposed"] > 0.05 and opp_dom["coverage_frac"] > 0.99
    metrics = {"normal_sign": {
        "opposition_8nn": normals.signed_opposition_frac(xyz, n, idx=idx),
        "opposition_domain": opp_dom, "degenerate_mean_frac": 0.0,
        "min_domain_neighbors": 4.0, "min_domain_coverage_frac": 0.9,
        "max_opposition": 0.05, "max_degenerate_mean": 0.005}}
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(metrics)


def test_domain_gate_end_to_end_duplicate_heavy():
    """FIX A degenerate case (task 2026-07-15 cycle 3): a duplicate-heavy cloud with real sign
    domains elsewhere must NOT false-pass. Through the real adaptive metric + gate, coverage_frac
    collapses below the floor (the duplicates capture no DISTINCT neighbours) -> fail-closed; the
    real domains are also measured (> 5%). enforce_sign_consistency raises either way."""
    from precompute.core import normals
    from precompute.tests import test_normals as TN
    xyz, n = TN._duplicate_heavy_with_domains()
    idx = normals.knn_indices(xyz, 8)
    opp_dom = normals.signed_opposition_adaptive(
        xyz, n, idx=idx, spacing_mult=D.DOMAIN_RADIUS_SPACING_MULT, min_neighbors=4.0, sample=None)
    assert opp_dom["coverage_frac"] < 0.9 or opp_dom["frac_opposed"] > 0.05   # not a false pass
    metrics = {"normal_sign": {
        "opposition_8nn": normals.signed_opposition_frac(xyz, n, idx=idx),
        "opposition_domain": opp_dom, "degenerate_mean_frac": 0.0,
        "min_domain_neighbors": 4.0, "min_domain_coverage_frac": 0.9,
        "max_opposition": 0.05, "max_degenerate_mean": 0.005}}
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(metrics)


def test_domain_gate_absolute_override_tiny_radius_fail_closed():
    """The ABSOLUTE --sign-opposition-radius override still fail-closes when a pathologically
    tiny radius captures nothing (the 0.0-from-no-data false pass), via the radius branch."""
    from precompute.core import normals
    from precompute.tests import test_normals as TN
    xyz, n, _is_fol = TN._dense_ground_sparse_foliage()
    opp_tiny = normals.signed_opposition_frac(xyz, n, radius=1e-6, sample=None)
    assert opp_tiny["mean_neighbors"] == 0.0 and opp_tiny["frac_opposed"] == 0.0
    metrics = {"normal_sign": {
        "opposition_8nn": {"frac_opposed": 0.01}, "opposition_domain": opp_tiny,
        "degenerate_mean_frac": 0.0, "min_domain_neighbors": 4.0,
        "max_opposition": 0.05, "max_degenerate_mean": 0.005}}
    with pytest.raises(SystemExit):
        D.enforce_sign_consistency(metrics)


def test_frozen_albedo_guard_catches_colored_constant():
    """MINOR-4: the frozen-albedo guard uses per-channel across-Gaussian std, so an
    every-Gaussian-identical-but-COLORED albedo ([0.3,0.4,0.5]) fires it — a flattened
    std would be fooled by the cross-channel spread."""
    colored_const = np.tile(np.array([0.3, 0.4, 0.5], np.float32), (50, 1))
    assert D.albedo_variation(colored_const) < 1e-3          # guard FIRES (degenerate)
    assert float(colored_const.std()) > 0.05                 # flattened std would MISS it
    grey_const = np.full((50, 3), 0.5, np.float32)
    assert D.albedo_variation(grey_const) < 1e-3             # grey degenerate also fires
    varying = np.random.default_rng(0).uniform(0.2, 0.8, (50, 3)).astype(np.float32)
    assert D.albedo_variation(varying) > 1e-3                # a real solve passes


def test_gated_psnr_is_full_frame_not_masked():
    """MAJOR-A: the GATED held-out PSNR must be FULL-FRAME (train_base's pixel set),
    NOT foreground-masked. A perfect foreground over a WRONG background scores LOW
    full-frame (background penalized) yet ~perfect masked — so subtracting a masked
    decompose PSNR from a full-frame train_base baseline is not like-for-like and can
    false-pass small-foreground scenes. held_out_psnr returns (full, masked); main()
    gates on `full` (written as psnr_heldout_db) and only records `masked` as a
    diagnostic (psnr_heldout_masked_db)."""
    H = W = 8
    gt = torch.zeros(H, W, 3)
    shaded = torch.zeros(H, W, 3)
    mask = torch.zeros(H, W, 1, dtype=torch.bool)
    mask[:4, :4, 0] = True                            # small foreground; rest background
    shaded[~mask.expand_as(shaded)] = 1.0             # foreground perfect, background maximally wrong

    full, masked = D.held_out_psnr(shaded, gt, mask)
    assert masked is not None
    # foreground matches exactly -> masked PSNR is the capped max (mse floored at 1e-10)
    assert masked == pytest.approx(100.0, abs=1e-6)
    # full-frame is dragged DOWN by the wrong background -> finite, far below masked
    assert math.isfinite(full)
    assert full < masked - 40.0, f"full-frame PSNR {full} not penalized by the bad background"
    # the full value matches train_base's exact formula over the WHOLE image
    mse_full = ((shaded.clamp(0, 1) - gt) ** 2).mean().item()
    assert full == pytest.approx(-10.0 * math.log10(max(mse_full, 1e-10)), abs=1e-6)


def test_baseline_psnr_consistency_helper(tmp_path):
    """MINOR-C: read_verified_baseline_psnr trusts metrics_train_base.json ONLY when
    its n_gaussians matches the loaded train_base.ply count; a mismatch (the
    48k-clobber class: a metrics json claiming 2.39M beside a 48k .ply) REFUSES. A
    missing file returns None (the budget gate then decides)."""
    p = tmp_path / "metrics_train_base.json"
    p.write_text(json.dumps({"n_gaussians": 2000, "psnr_heldout_db": 27.5}))
    # matching count -> returns the baseline PSNR
    assert D.read_verified_baseline_psnr(str(p), 2000) == 27.5
    # mismatched count -> refuse (untrustworthy baseline)
    with pytest.raises(SystemExit):
        D.read_verified_baseline_psnr(str(p), 48023)
    # absent file -> None (not fatal here; a missing baseline is the budget gate's call)
    assert D.read_verified_baseline_psnr(str(tmp_path / "nope.json"), 2000) is None


def _good_finalize_kwargs(out_dir):
    """Minimal valid inputs for finalize_decompose: an in-budget, all-gates-pass solve."""
    n = 8
    rng = np.random.default_rng(0)
    xyz = rng.normal(size=(n, 3)).astype(np.float32)
    sh0 = rng.normal(size=(n, 3)).astype(np.float32)
    opacity = np.zeros(n, np.float32)
    scales = np.log(np.full((n, 3), 0.1, np.float32))
    quats = np.tile(np.array([1.0, 0, 0, 0], np.float32), (n, 1))
    albedo = rng.uniform(0.2, 0.8, (n, 3)).astype(np.float32)          # varies -> frozen guard passes
    normal = rng.normal(size=(n, 3)).astype(np.float32)
    normal /= np.linalg.norm(normal, axis=1, keepdims=True)            # unit
    rough = np.full(n, 0.5, np.float32)
    metrics = {
        "n_gaussians": n,
        "albedo": {"min": float(albedo.min()), "max": float(albedo.max()), "nan": 0, "inf": 0},
        "rough": {"min": 0.5, "max": 0.5, "nan": 0, "inf": 0},
        "normal_unit_err": float(np.abs(np.linalg.norm(normal, axis=1) - 1.0).max()),
        "albedo_std": D.albedo_variation(albedo),
    }
    return dict(
        out=os.path.join(out_dir, "decompose.ply"),
        env_out=os.path.join(out_dir, "env_sh.json"),
        metrics=metrics, gate_psnr=28.0, psnr_finite=True, tb_psnr=27.0,
        min_psnr_drop=1.5, tb_metrics_path="", xyz=xyz, sh0=sh0, opacity=opacity,
        scales=scales, quats=quats, albedo=albedo, normal=normal, rough=rough,
        env_json={"stage": "decompose", "ambient_sh": [[0.0, 0.0, 0.0]]},
    )


def test_finalize_writes_only_on_success(tmp_path):
    """MAJOR-B: the CONSUMABLE decompose.ply + env_sh.json are written ONLY after every
    gate passes. On success both land (and are a readable decompose ply). On a gate
    failure (here: a sub-budget PSNR, the corruption probe's 19.89 dB case) the write
    function raises BEFORE writing, so export --from-decompose (which has NO budget
    check) finds nothing to ship — invariant #8 stays defended."""
    ok_dir = tmp_path / "ok"; ok_dir.mkdir()
    kw = _good_finalize_kwargs(str(ok_dir))
    D.finalize_decompose(**kw)
    assert os.path.exists(kw["out"]) and os.path.exists(kw["env_out"])
    dec = ply_io.read_decompose_ply(kw["out"])                 # real, consumable ply
    assert dec["albedo"].shape[0] == kw["metrics"]["n_gaussians"]

    fail_dir = tmp_path / "fail"; fail_dir.mkdir()
    kw2 = _good_finalize_kwargs(str(fail_dir))
    kw2["gate_psnr"] = 19.89                                   # << tb_psnr(27.0) - 1.5 budget
    with pytest.raises(SystemExit):
        D.finalize_decompose(**kw2)
    assert not os.path.exists(kw2["out"]), "gate-failed decompose.ply must NOT exist"
    assert not os.path.exists(kw2["env_out"]), "gate-failed env_sh.json must NOT exist"


def test_refused_run_exits_nonzero_and_does_not_clobber_metrics(tmp_path):
    """Gate defects #1 + #2 (task 2026-07-16). persist_metrics_and_finalize is the one place
    that persists the decompose metrics around the gates:

      * #1 (fail-open exit): a FATAL gate refusal must exit NONZERO so run.py / automation
        cannot read a refusal as success. Assert the SystemExit carries a NONZERO INTEGER code.
      * #2 (metrics clobber): a refused run must NOT overwrite the tracked
        metrics_decompose.json (which describes the currently-SHIPPED decompose.ply). Assert
        the refused metrics land in metrics_decompose_refused.json and a PRE-EXISTING tracked
        metrics_decompose.json is left byte-identical (matching the shipped artifacts)."""
    d = tmp_path / "built"; d.mkdir()
    ok_path = str(d / "metrics_decompose.json")
    refused_path = str(d / "metrics_decompose_refused.json")

    # a tracked metrics file already on disk from a PRIOR successful, shipped run
    shipped = {"stage": "decompose", "n_gaussians": 12345, "psnr_heldout_db": 27.5,
               "note": "SHIPPED — must survive a later refused run untouched"}
    with open(ok_path, "w") as f:
        json.dump(shipped, f, indent=2)
    shipped_bytes = open(ok_path, "rb").read()

    # a refusing finalize (sub-budget PSNR: 19.89 << tb 27.0 - 1.5)
    kw = _good_finalize_kwargs(str(d))
    kw["gate_psnr"] = 19.89
    refused_metrics = {"stage": "decompose", "n_gaussians": kw["metrics"]["n_gaussians"],
                       "psnr_heldout_db": 19.89, "budget_ok": False}

    with pytest.raises(SystemExit) as ei:
        D.persist_metrics_and_finalize(
            metrics=refused_metrics, metrics_ok_path=ok_path,
            metrics_refused_path=refused_path, finalize_kwargs=kw)

    # #1: NONZERO integer exit code (a string / 0 / None would be a fail-open regression)
    assert isinstance(ei.value.code, int) and ei.value.code != 0

    # #2: tracked file untouched (byte-identical to the shipped pairing); refused file written
    assert open(ok_path, "rb").read() == shipped_bytes, "refused run clobbered the tracked metrics"
    assert os.path.exists(refused_path)
    assert json.load(open(refused_path))["psnr_heldout_db"] == 19.89
    # the gate-failed artifacts must NOT exist (finalize's MAJOR-B order still holds)
    assert not os.path.exists(kw["out"]) and not os.path.exists(kw["env_out"])


def test_successful_run_writes_tracked_metrics_only(tmp_path):
    """The success side of persist_metrics_and_finalize: all gates pass -> the tracked
    metrics_decompose.json is written (matching the freshly-written artifacts) and NO refused
    file is left behind."""
    d = tmp_path / "built"; d.mkdir()
    ok_path = str(d / "metrics_decompose.json")
    refused_path = str(d / "metrics_decompose_refused.json")
    kw = _good_finalize_kwargs(str(d))
    good_metrics = {"stage": "decompose", "n_gaussians": kw["metrics"]["n_gaussians"],
                    "psnr_heldout_db": kw["gate_psnr"], "budget_ok": True}
    D.persist_metrics_and_finalize(
        metrics=good_metrics, metrics_ok_path=ok_path,
        metrics_refused_path=refused_path, finalize_kwargs=kw)
    assert json.load(open(ok_path))["budget_ok"] is True
    assert not os.path.exists(refused_path), "a passing run must not write a refused-metrics file"
    assert os.path.exists(kw["out"]) and os.path.exists(kw["env_out"])   # artifacts shipped


def test_budget_ok_field_tristate():
    """MAJOR-B bookkeeping: budget_ok is True only when verifiable AND within budget,
    False when verifiable but below budget, None when unverifiable (gate off / no
    baseline / non-finite)."""
    assert D.budget_ok(28.0, True, 27.0, 1.5) is True         # 28.0 >= 27.0-1.5
    assert D.budget_ok(19.89, True, 27.0, 1.5) is False        # below budget
    assert D.budget_ok(28.0, True, 27.0, None) is None         # gate disabled
    assert D.budget_ok(28.0, True, None, 1.5) is None          # no baseline
    assert D.budget_ok(float("nan"), False, 27.0, 1.5) is None  # non-finite


# ----------------------------------------------------------------------------
# 2. golden albedo-recovery test (CUDA / gsplat)
# ----------------------------------------------------------------------------
GOLDEN_ITERS = 3000
ALBEDO_LR = 0.02
ENV_LR = 0.005
KNOWN_ROUGH = 0.8


def _dome_scene(device, n=50):
    """~50 Gaussians on a curved dome (normals span a cone -> constrain deg-2 env),
    with KNOWN per-Gaussian albedo in [0.2,0.8]. Returns geometry + known material."""
    g = np.random.default_rng(0)
    # sunflower disk (even coverage), radius Rp, mapped onto a dome z = k*(a^2+b^2)
    i = np.arange(n)
    Rp, k = 0.9, 0.4
    rr = Rp * np.sqrt((i + 0.5) / n)
    theta = i * (math.pi * (3.0 - math.sqrt(5.0)))
    a = rr * np.cos(theta); b = rr * np.sin(theta)
    z = k * (a * a + b * b)
    means = np.stack([a, b, z], -1).astype(np.float32)
    # outward dome normal of graph z=k(a^2+b^2) is (-2ka,-2kb,1); orient to the
    # camera side (-z) so the visible face points at the cameras.
    nn_ = np.stack([-2 * k * a, -2 * k * b, np.ones_like(a)], -1)
    nn_ = nn_ / np.linalg.norm(nn_, axis=1, keepdims=True)
    nn_[nn_[:, 2] > 0] *= -1.0                            # face -z (toward cameras)
    normals = nn_.astype(np.float32)

    albedo = g.uniform(0.2, 0.8, size=(n, 3)).astype(np.float32)   # KNOWN, interior
    quats = np.tile(np.array([1, 0, 0, 0], np.float32), (n, 1))
    scales = np.full((n, 3), 0.05, np.float32)
    opac = np.full((n,), 0.99, np.float32)

    to = lambda x: torch.tensor(x, device=device)
    return dict(
        means=to(means), quats=to(quats), scales=to(scales), opacities=to(opac),
        normal=to(normals), albedo=to(albedo),
    )


def _known_env(device):
    """A KNOWN degree-2 SH environment: dominant grey DC + moderate directional
    (deg-1 x/y drive the signal across the dome's normal tilt) + light deg-2."""
    L = np.zeros((9, 3), np.float32)
    L[0] = [2.8, 2.9, 2.7]     # DC (this is the PINNED scale)
    L[1] = [0.5, 0.45, 0.40]   # Y1-1 (y)
    L[2] = [0.30, 0.30, 0.35]  # Y10  (z)
    L[3] = [0.50, 0.55, 0.45]  # Y11  (x)
    L[4] = [0.15, 0.10, 0.10]  # Y2-2 (xy)
    L[5] = [0.10, 0.10, 0.10]  # Y2-1 (yz)
    L[6] = [0.20, 0.15, 0.15]  # Y20
    L[7] = [0.10, 0.12, 0.10]  # Y21  (xz)
    L[8] = [0.15, 0.10, 0.12]  # Y22
    return D.SHEnvLight(init_coeffs=L, freeze_dc=True, device=device)


def _cameras(device, H, W):
    fpx = 140.0
    K = torch.tensor([[fpx, 0.0, W / 2], [0.0, fpx, H / 2], [0.0, 0.0, 1.0]], device=device)
    eyes = [[0, 0, -4.0], [1.5, 0, -3.7], [-1.5, 0, -3.7], [0, 1.5, -3.7], [0, -1.5, -3.7],
            [1.1, 1.1, -3.7], [-1.1, 1.1, -3.7], [1.1, -1.1, -3.7], [-1.1, -1.1, -3.7], [0, 0, -4.6]]
    cams = []
    for e in eyes:
        V, R_c2w, C = _look_at_colmap(e, [0.0, 0.0, 0.0], device=device)
        cams.append((V, R_c2w, C))
    return K, cams


@pytest.mark.skipif(require_flags.skip_cuda_unless_required(torch.cuda.is_available()),
                    reason="gsplat rasterization requires a CUDA device (set REQUIRE_CUDA=1 to fail instead)")
def test_golden_albedo_recovery():
    pytest.importorskip("gsplat", reason="gsplat not installed")
    device = "cuda"
    torch.manual_seed(0)
    H = W = 96
    scene = _dome_scene(device)
    known_albedo = scene["albedo"]
    known_normal = scene["normal"]
    rough_const = torch.full((scene["means"].shape[0], 1), KNOWN_ROUGH, device=device)

    K, cams = _cameras(device, H, W)
    env_gt = _known_env(device)

    # ---- generate ground-truth images via the SAME forward path decompose uses ----
    gts, masks = [], []
    with torch.no_grad():
        for (V, R_c2w, C) in cams:
            am, nmap, rm, depth, alpha = D.render_gbuffer(
                scene["means"], scene["quats"], scene["scales"], scene["opacities"],
                known_albedo, known_normal, rough_const, V, K, W, H)
            nmap = F.normalize(nmap, dim=-1)
            vd = D.view_dirs_world(H, W, K, R_c2w)
            shaded, _, _ = D.pbr_shading_sh(env_gt, nmap, vd, am, rm * 0.96 + 0.04)
            gts.append(shaded.detach())
            masks.append((alpha > D.ALPHA_TAU))
    covered = int(sum(m.sum().item() for m in masks))
    assert covered > 2000, f"test setup: dome barely covers pixels ({covered}) — bad cameras"

    # ---- decompose from scratch: albedo constant (0.5), env grey + DC pinned ----
    _albedo = torch.nn.Parameter(torch.zeros_like(known_albedo))    # sigmoid -> 0.5
    env = D.SHEnvLight(init_coeffs=_known_env_dc_only(device), freeze_dc=True, device=device)
    opt_a = torch.optim.Adam([_albedo], lr=ALBEDO_LR, eps=1e-15)
    opt_e = torch.optim.Adam(env.parameters(), lr=ENV_LR, eps=1e-15)

    for it in range(GOLDEN_ITERS):
        j = it % len(cams)
        V, R_c2w, C = cams[j]
        albedo = torch.sigmoid(_albedo)
        am, nmap, rm, depth, alpha = D.render_gbuffer(
            scene["means"], scene["quats"], scene["scales"], scene["opacities"],
            albedo, known_normal, rough_const, V, K, W, H)       # normals/rough frozen
        nmap = F.normalize(nmap, dim=-1).detach()
        vd = D.view_dirs_world(H, W, K, R_c2w)
        shaded, _, _ = D.pbr_shading_sh(env, nmap, vd, am, rm * 0.96 + 0.04)
        m = masks[j].expand_as(shaded)
        loss = F.l1_loss(shaded[m], gts[j][m])
        opt_a.zero_grad(set_to_none=True); opt_e.zero_grad(set_to_none=True)
        loss.backward()
        opt_a.step(); opt_e.step()

    with torch.no_grad():
        rec = torch.sigmoid(_albedo)
        mae = (rec - known_albedo).abs().mean().item()
        per_ch = (rec - known_albedo).abs().mean(0).cpu().numpy()
    print(f"[golden] albedo MAE={mae:.4f}  per-channel={per_ch}  final_loss={loss.item():.5f}")
    # not frozen: a genuine solve moved albedo off its constant init
    assert rec.std().item() > 1e-2, "albedo did not vary (frozen-albedo regression)"
    assert mae < 0.05, f"albedo MAE {mae:.4f} >= 0.05 (per-channel {per_ch})"


def _known_env_dc_only(device):
    """Known env with the DC pinned to the true scale but higher orders zeroed —
    the decompose start state (grey env, correct brightness gauge)."""
    L = np.zeros((9, 3), np.float32)
    L[0] = [2.8, 2.9, 2.7]     # the SAME known DC as env_gt (pins the gauge)
    return L
