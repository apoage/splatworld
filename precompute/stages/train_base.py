"""train_base — vanilla 3DGS via gsplat (baseline + sanity), CLAUDE.md stage 2.

Self-contained trainer on gsplat's core library API (rasterization +
DefaultStrategy densification). No gsplat-examples deps (no nerfview/pycolmap/
fused-ssim), numpy-2 compatible. Trains from an undistorted COLMAP PINHOLE model
and writes a standard 3DGS PLY (readable by GDGS / by ply_io.read_standard_3dgs_ply
for the decompose stage) plus metrics.json.

Usage:
  python -m precompute.stages.train_base \
    --sparse assets/raw/<name>/colmap/dense/sparse_txt \
    --images assets/raw/<name>/colmap/dense/images \
    --out    assets/built/<name>/train_base.ply \
    --steps 7000 --gpu 0
"""
from __future__ import annotations

import argparse, json, math, os, sys, time
import numpy as np
import torch
import torch.nn.functional as F
import imageio.v2 as imageio

from dataclasses import dataclass

from gsplat import rasterization, DefaultStrategy
from gsplat.strategy.ops import remove as _gs_remove
from precompute.core import colmap_io, ply_io
from precompute.core.geometry_gate import finite_geometry_problems
from precompute.core.cli_types import int_flag, positive_finite_float_flag

from precompute.core.gaussmath import SH_C0, rgb2sh  # noqa: F401  (SH_C0 kept for API parity)

# Held-out PSNR floor (dB): train_base fails below it; refresh_baseline reuses it.
DEFAULT_MIN_PSNR_DB = 15.0


@dataclass
class CappedDefaultStrategy(DefaultStrategy):
    """DefaultStrategy + an optional HARD ceiling on the Gaussian count.

    `max_gaussians=None` (the default) makes this behave EXACTLY like the stock
    DefaultStrategy — same growth, same pruning, byte-for-byte the old baseline.

    When a cap is set, densification is bounded two ways so the count can never
    exceed it: (1) growth is skipped entirely once the count is at/over the cap,
    and (2) if a single grow step would overshoot (dupli+split add in batches),
    the surplus is trimmed back to the cap. In gsplat.strategy.ops the newly
    created Gaussians all land in the TAIL region: duplicate appends copies at the
    end, and split rebuilds as [untouched survivors, split children] — so the
    surviving pre-cap Gaussians keep the front and every just-created one sits at
    the tail. Trimming the tail therefore only ever drops just-created Gaussians
    ("stop growing past the cap"), never a pre-existing optimized one. Pruning is
    left untouched, so the population still churns (prune low-quality, regrow
    high-gradient) at the budget instead of freezing.
    """
    max_gaussians: int | None = None

    def _grow_gs(self, params, optimizers, state, step):
        cap = self.max_gaussians
        if cap is not None and len(params["means"]) >= cap:
            return 0, 0
        n_dupli, n_split = super()._grow_gs(params, optimizers, state, step)
        if cap is not None:
            n_now = len(params["means"])
            if n_now > cap:
                excess = n_now - cap
                mask = torch.zeros(n_now, dtype=torch.bool, device=params["means"].device)
                mask[n_now - excess:] = True          # drop the newest (tail) back to cap
                _gs_remove(params=params, optimizers=optimizers, state=state, mask=mask)
        return n_dupli, n_split


# --- tiny SSIM (11x11 gaussian) ----------------------------------------------
def _gaussian_window(ch, ksize=11, sigma=1.5, device="cuda"):
    coords = torch.arange(ksize, device=device) - ksize // 2
    g = torch.exp(-(coords ** 2) / (2 * sigma ** 2)); g /= g.sum()
    w2d = (g[:, None] * g[None, :])
    return w2d.expand(ch, 1, ksize, ksize).contiguous()


def ssim(pred, gt, window):
    # pred, gt: (1,3,H,W)
    ch = pred.shape[1]
    mu1 = F.conv2d(pred, window, padding=5, groups=ch)
    mu2 = F.conv2d(gt, window, padding=5, groups=ch)
    mu1_sq, mu2_sq, mu12 = mu1 * mu1, mu2 * mu2, mu1 * mu2
    s1 = F.conv2d(pred * pred, window, padding=5, groups=ch) - mu1_sq
    s2 = F.conv2d(gt * gt, window, padding=5, groups=ch) - mu2_sq
    s12 = F.conv2d(pred * gt, window, padding=5, groups=ch) - mu12
    C1, C2 = 0.01 ** 2, 0.03 ** 2
    m = ((2 * mu12 + C1) * (2 * s12 + C2)) / ((mu1_sq + mu2_sq + C1) * (s1 + s2 + C2))
    return m.mean()


def knn_mean_dist(xyz, k=3):
    from scipy.spatial import cKDTree
    tree = cKDTree(xyz)
    d, _ = tree.query(xyz, k=k + 1)      # first neighbor is self
    return d[:, 1:].mean(axis=1)


def finite_float(s):
    """argparse type: a NaN/Inf --min-psnr makes `psnr < min_psnr` always False (gate off)."""
    v = float(s)
    if not math.isfinite(v):
        raise argparse.ArgumentTypeError(f"--min-psnr must be finite, got {s!r}")
    return v


def check_gates(*, n_final, psnr, n_test, n_imgs, min_psnr, max_gaussians, test_every, geometry):
    """Fail-closed metric gates (CLAUDE.md invariant). raise SystemExit, NOT assert, so they
    survive `python -O` (matches the ingest stage's sys.exit convention)."""
    if n_final <= 0:
        raise SystemExit("[train_base] FATAL: produced 0 gaussians")
    if max_gaussians is not None and n_final > max_gaussians:
        raise SystemExit(
            f"[train_base] FATAL: final count {n_final} exceeds the hard cap "
            f"--max-gaussians {max_gaussians} (densification cap leaked)")
    if n_test == 0:
        raise SystemExit(
            "[train_base] FATAL: no held-out test views — cannot validate re-render "
            f"PSNR (got {n_imgs} images with --test-every {test_every}; "
            "lower --test-every or add images)")
    if not math.isfinite(psnr):
        raise SystemExit("[train_base] FATAL: held-out PSNR is not finite (NaN/Inf)")
    if psnr < min_psnr:
        raise SystemExit(
            f"[train_base] FATAL: held-out PSNR {psnr:.2f} dB < --min-psnr "
            f"{min_psnr} dB (training did not converge / bad inputs)")
    # T55: never publish non-finite / zero-norm params (export would refuse hours later).
    # `geometry` = the exact arrays about to be written: xyz, scale, rot, opacity, sh0, shN.
    # sh0/shN are gated directly (T60): no derived concat copy, and no reshape(n_final, -1) so
    # zero-row arrays cannot raise (arr.size guard; reshape uses the array's own shape[0]).
    problems = finite_geometry_problems(geometry["xyz"], geometry["scale"], geometry["rot"])
    for key in ("opacity", "sh0", "shN"):
        arr = np.asarray(geometry[key])
        if arr.size:
            bad = ~np.isfinite(arr.reshape(arr.shape[0], -1)).all(axis=1)
            if bool(bad.any()):
                problems.append(f"{key}: {int(bad.sum())} non-finite row(s) "
                                f"(first indices {np.flatnonzero(bad)[:5].tolist()})")
    if problems:
        raise SystemExit("[train_base] FATAL: non-finite/degenerate gaussian parameters, "
                         "refusing to publish: " + "; ".join(problems))


GATE_REFUSED_EXIT = 3


def finalize_train_base(*, out, metrics, write_ply, n_final, psnr, n_test, n_imgs,
                        min_psnr, max_gaussians, test_every, geometry):
    """Gate FIRST, then publish. A refused run writes only metrics_train_base_refused.json and
    leaves the prior train_base.ply + metrics_train_base.json byte-identical (decompose trusts
    that pair). On success the ply and metrics are written to temp files and atomically
    os.replace()d; a stale refused file is removed. Mirrors decompose's
    persist_metrics_and_finalize. Refusal exits GATE_REFUSED_EXIT (nonzero)."""
    out_dir = os.path.dirname(os.path.abspath(out))
    mpath = os.path.join(out_dir, "metrics_train_base.json")
    rpath = os.path.join(out_dir, "metrics_train_base_refused.json")
    try:
        check_gates(n_final=n_final, psnr=psnr, n_test=n_test, n_imgs=n_imgs,
                    min_psnr=min_psnr, max_gaussians=max_gaussians, test_every=test_every,
                    geometry=geometry)
    except SystemExit as e:
        # T59: all current metrics keys kept; `refused`/`refused_reason` are pure additions
        # (same shape as export's refusal file). The finite-gate cause is NOT derivable from
        # the metrics, so it lives here.
        reason = e.code if isinstance(e.code, str) else repr(e.code)
        with open(rpath, "w") as f:
            json.dump({**metrics, "refused": True, "refused_reason": reason}, f, indent=2)
        if isinstance(e.code, str):
            print(e.code, flush=True)
            print(e.code, file=sys.stderr, flush=True)   # mirror, like decompose.py
        print(f"[train_base] REFUSED: metrics -> {rpath} (prior train_base.ply + "
              "metrics_train_base.json left untouched)", flush=True)
        raise SystemExit(GATE_REFUSED_EXIT)
    tmp_ply = out + ".tmp"
    tmp_m = mpath + ".tmp"
    try:
        write_ply(tmp_ply)
        with open(tmp_m, "w") as f:
            json.dump(metrics, f, indent=2)
        os.replace(tmp_ply, out)
        os.replace(tmp_m, mpath)
    finally:
        # on any failure (or after success, where the tmps were already replaced) leave no litter
        for t in (tmp_ply, tmp_m):
            try:
                os.unlink(t)
            except FileNotFoundError:
                pass
    if os.path.exists(rpath):
        os.remove(rpath)
    print(f"[train_base] metrics -> {mpath}")


def build_parser():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sparse", required=True, help="COLMAP TXT sparse dir (undistorted PINHOLE)")
    ap.add_argument("--images", required=True, help="undistorted images dir")
    ap.add_argument("--out", required=True, help="output standard 3DGS .ply")
    ap.add_argument("--steps", type=int_flag("--steps"), default=7000)
    ap.add_argument("--sh-degree", type=int_flag("--sh-degree", minimum=0), default=3)
    ap.add_argument("--test-every", type=int_flag("--test-every"), default=8)
    ap.add_argument("--min-psnr", type=finite_float, default=DEFAULT_MIN_PSNR_DB,
                    help="fail the stage if held-out PSNR falls below this (dB)")
    # --- densification / budget control (perf-budget task) --------------------
    # Omit ALL three for the historical uncapped baseline behaviour (2.39M @ 7000
    # steps on pxl_144634). Set --max-gaussians to target a runtime budget.
    ap.add_argument("--max-gaussians", type=int_flag("--max-gaussians"), default=None,
                    help="HARD cap on the Gaussian count: densification growth "
                         "stops once hit (final count is guaranteed <= this). "
                         "Omit for the uncapped default behaviour.")
    ap.add_argument("--grow-grad2d", type=positive_finite_float_flag("--grow-grad2d"), default=None,
                    help="DefaultStrategy.grow_grad2d override (gsplat default "
                         "0.0002). Raise it (e.g. 4e-4) to densify more "
                         "selectively toward a budget. Omit to keep the default.")
    ap.add_argument("--refine-stop-iter", type=int_flag("--refine-stop-iter"), default=None,
                    help="DefaultStrategy.refine_stop_iter override (gsplat "
                         "default 15000). Lower it to stop densifying earlier. "
                         "Omit to keep the default.")
    ap.add_argument("--gpu", type=int_flag("--gpu", minimum=0), default=0)
    return ap


def main():
    args = build_parser().parse_args()

    # T18b: refuse a workspace ingest refused (marker / failed metrics), before any GPU work.
    from precompute.stages.ingest import refusal_reason
    _ws = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(args.sparse))))
    _why = refusal_reason(_ws)
    if _why:
        sys.exit(f"[train_base] FAIL: {_why}; re-run ingest successfully first")

    torch.cuda.set_device(args.gpu)
    dev = "cuda"
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    t0 = time.time()

    # ---- load COLMAP model + images ----
    model = colmap_io.load_model(args.sparse)
    # Guard: distortion params are dropped for non-pinhole models (colmap_io), so
    # training on a distorted model uses silently-wrong intrinsics. Fail fast.
    try:
        colmap_io.assert_undistorted(model)
    except ValueError as e:
        print(f"[train_base] FATAL: {e}", flush=True)
        raise SystemExit(2)
    all_imgs = model.images
    Ks, viewmats, gts, names = [], [], [], []
    for im in all_imgs:
        cam = model.cameras[im.camera_id]
        img = imageio.imread(os.path.join(args.images, im.name))
        if img.ndim == 2:
            img = np.stack([img] * 3, -1)
        img = img[..., :3]
        gts.append(torch.from_numpy(np.ascontiguousarray(img)).to(torch.uint8))  # CPU (H,W,3)
        Ks.append(torch.tensor(cam.K(), dtype=torch.float32))
        viewmats.append(torch.tensor(im.viewmat(), dtype=torch.float32))
        names.append(im.name)
    H, W = gts[0].shape[0], gts[0].shape[1]
    n_imgs = len(gts)
    is_test = [i % args.test_every == 0 for i in range(n_imgs)]
    train_idx = [i for i in range(n_imgs) if not is_test[i]]
    test_idx = [i for i in range(n_imgs) if is_test[i]]

    # ---- scene scale from camera centers ----
    centers = np.stack([im.center() for im in all_imgs])
    scene_center = centers.mean(0)
    scene_scale = float(np.linalg.norm(centers - scene_center, axis=1).max())
    print(f"[train_base] {n_imgs} imgs ({len(train_idx)} train / {len(test_idx)} test) "
          f"{W}x{H}  scene_scale={scene_scale:.3f}")

    # ---- init gaussians from SfM points ----
    pts = model.points_xyz.astype(np.float32)
    rgb = (model.points_rgb.astype(np.float32) / 255.0)
    N = pts.shape[0]
    dist = knn_mean_dist(pts, 3)
    scales0 = np.log(np.clip(dist, 1e-7, None))[:, None].repeat(3, 1)
    K_sh = (args.sh_degree + 1) ** 2
    sh0 = rgb2sh(rgb)[:, None, :]                 # (N,1,3)
    shN = np.zeros((N, K_sh - 1, 3), np.float32)  # (N,K-1,3)

    params = torch.nn.ParameterDict({
        "means": torch.nn.Parameter(torch.tensor(pts, device=dev)),
        "scales": torch.nn.Parameter(torch.tensor(scales0, dtype=torch.float32, device=dev)),
        "quats": torch.nn.Parameter(torch.tensor(
            np.tile(np.array([1, 0, 0, 0], np.float32), (N, 1)), device=dev)),
        "opacities": torch.nn.Parameter(torch.full((N,), math.log(0.1 / 0.9), device=dev)),
        "sh0": torch.nn.Parameter(torch.tensor(sh0, dtype=torch.float32, device=dev)),
        "shN": torch.nn.Parameter(torch.tensor(shN, dtype=torch.float32, device=dev)),
    }).to(dev)

    lrs = {"means": 1.6e-4 * scene_scale, "scales": 5e-3, "quats": 1e-3,
           "opacities": 5e-2, "sh0": 2.5e-3, "shN": 2.5e-3 / 20}
    optimizers = {k: torch.optim.Adam([{"params": [params[k]], "lr": lr, "name": k}], eps=1e-15)
                  for k, lr in lrs.items()}

    # CappedDefaultStrategy with max_gaussians=None is identical to the stock
    # DefaultStrategy; grow_grad2d / refine_stop_iter keep gsplat defaults unless
    # overridden. So omitting all three flags reproduces the uncapped baseline.
    strat_kwargs = {"verbose": False, "max_gaussians": args.max_gaussians}
    if args.grow_grad2d is not None:
        strat_kwargs["grow_grad2d"] = args.grow_grad2d
    if args.refine_stop_iter is not None:
        strat_kwargs["refine_stop_iter"] = args.refine_stop_iter
    strategy = CappedDefaultStrategy(**strat_kwargs)
    if args.max_gaussians is not None:
        print(f"[train_base] budget cap: max_gaussians={args.max_gaussians} "
              f"grow_grad2d={strategy.grow_grad2d} refine_stop_iter={strategy.refine_stop_iter}",
              flush=True)
    state = strategy.initialize_state(scene_scale=scene_scale)
    strategy.check_sanity(params, optimizers)

    window = _gaussian_window(3, device=dev)
    sh_interval = 1000

    def render(idx, active_sh):
        vm = viewmats[idx][None].to(dev)
        K = Ks[idx][None].to(dev)
        colors = torch.cat([params["sh0"], params["shN"]], 1)  # (N,Ksh,3)
        rc, ra, info = rasterization(
            means=params["means"], quats=params["quats"],
            scales=torch.exp(params["scales"]), opacities=torch.sigmoid(params["opacities"]),
            colors=colors, viewmats=vm, Ks=K, width=W, height=H,
            sh_degree=active_sh, packed=True, near_plane=0.01, camera_model="pinhole",
        )
        return rc, info

    rng = np.random.default_rng(0)
    for step in range(args.steps):
        active_sh = min(step // sh_interval, args.sh_degree)
        idx = int(rng.choice(train_idx))
        gt = (gts[idx].to(dev).float() / 255.0)                # (H,W,3)
        rc, info = render(idx, active_sh)
        strategy.step_pre_backward(params, optimizers, state, step, info)
        pred = rc[0].clamp(0, 1)                                # (H,W,3)
        p = pred.permute(2, 0, 1)[None]; g = gt.permute(2, 0, 1)[None]
        l1 = (pred - gt).abs().mean()
        loss = 0.8 * l1 + 0.2 * (1.0 - ssim(p, g, window))
        loss.backward()
        for opt in optimizers.values():
            opt.step(); opt.zero_grad(set_to_none=True)
        strategy.step_post_backward(params, optimizers, state, step, info, packed=True)

        if step % 500 == 0 or step == args.steps - 1:
            print(f"[train_base] step {step:5d}  loss {loss.item():.4f}  "
                  f"N={params['means'].shape[0]}  sh={active_sh}  t={time.time()-t0:.0f}s", flush=True)

    # ---- eval PSNR on held-out views ----
    torch.cuda.empty_cache()
    psnrs = []
    with torch.no_grad():
        for idx in test_idx:
            gt = gts[idx].to(dev).float() / 255.0
            rc, _ = render(idx, args.sh_degree)
            mse = ((rc[0].clamp(0, 1) - gt) ** 2).mean().item()
            psnrs.append(-10.0 * math.log10(max(mse, 1e-10)))
    psnr = float(np.mean(psnrs)) if psnrs else float("nan")

    n_final = int(params["means"].shape[0])
    psnr_finite = math.isfinite(psnr)
    metrics = {
        "stage": "train_base", "n_gaussians": n_final, "steps": args.steps,
        "sh_degree": args.sh_degree, "test_views": len(test_idx),
        # null (not NaN) keeps metrics.json valid strict JSON when no test views exist
        "psnr_heldout_db": (round(psnr, 3) if psnr_finite else None),
        "min_psnr_db": args.min_psnr,
        # densification / budget knobs (null max_gaussians == uncapped baseline)
        "max_gaussians": args.max_gaussians,
        "grow_grad2d": strategy.grow_grad2d,
        "refine_stop_iter": strategy.refine_stop_iter,
        "scene_scale": round(scene_scale, 4),
        "wall_time_s": round(time.time() - t0, 1), "image_wh": [W, H],
    }

    with torch.no_grad():
        _geo = {k: params[n].detach().cpu().numpy() for k, n in (
            ("xyz", "means"), ("sh0", "sh0"), ("shN", "shN"), ("opacity", "opacities"),
            ("scale", "scales"), ("rot", "quats"))}

    def _write_ply(path):
        ply_io.write_standard_3dgs_ply(
            path, xyz=_geo["xyz"], sh0=_geo["sh0"], shN=_geo["shN"], opacity=_geo["opacity"],
            scales=_geo["scale"], quats=_geo["rot"])

    finalize_train_base(
        out=args.out, metrics=metrics, write_ply=_write_ply, n_final=n_final,
        psnr=psnr, n_test=len(test_idx), n_imgs=n_imgs, min_psnr=args.min_psnr,
        max_gaussians=args.max_gaussians, test_every=args.test_every, geometry=_geo)
    print(f"[train_base] DONE  N={n_final}  PSNR(heldout)={psnr:.2f} dB  -> {args.out}")


if __name__ == "__main__":
    main()
