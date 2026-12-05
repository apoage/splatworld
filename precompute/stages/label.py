"""label — per-Gaussian material classifier (stage 4, CLAUDE.md), heuristic v1.

Segments Gaussians into schema.LABELS (0=ground 1=grass 2=leaf 3=bark 4=opaque) so the
downstream `transmission` stage can paint translucency PER MATERIAL instead of blanketing
one constant. Before this stage, `export` stamped ONE `--label` constant over every
Gaussian, so transmission made pot/bark/ground wrongly glow. This is the fix's front half.

Heuristic v1 = HEIGHT + COLOR (cheap, in-repo, NO new deps; SAM-mask projection is v2 and
ask-before-adding-a-dep):
  * HEIGHT: a robust PERCENTILE rank along the world-up axis (not a hardcoded absolute —
    assets differ in scale). ground = lowest band; grass = low-mid; leaf/bark = mid-high.
  * COLOR (albedo): green-dominant (g>r,b by a margin) -> grass(low)/leaf(high);
    red/terracotta-dominant + low green -> opaque (the clay pot); the neutral/brown rest
    -> ground(low)/bark(high) by height.

UP AXIS (documented, per CLAUDE.md coordinate rules): this stage reads `decompose.vply`,
whose geometry is in the COLMAP frame — the single COLMAP->Godot conversion happens LATER,
in `export`, never here (invariant). COLMAP world is x-right, y-DOWN, z-forward, so gravity
"up" is -Y. The default `--up-axis -y` reflects that. The SfM gauge is arbitrary, so up is
exposed as a flag: a capture whose up differs is retuned here, NOT by re-deriving the export
matrix. Percentiles keep it scale-robust regardless of the axis chosen.

Operates on the decompose INTERMEDIATE and rewrites ONLY the per-Gaussian `label` column
(appends it if absent), same fail-closed pre-write pattern as transmission.py — every gate
runs BEFORE any write, so a bad flag never clobbers a prior good decompose.vply. Reads/writes
PLY bytes ONLY via core.ply_io (CLAUDE.md invariant). Adding label 4=opaque is an enum VALUE,
NOT a byte/field change -> NO SCHEMA_VERSION bump. Writes metrics_label.json with a
distribution check that FAILS if the classifier degenerated to a blanket single label.

Usage:
  python -m precompute.stages.label \
    --in  assets/built/<name>/decompose.vply \
    --out assets/built/<name>/decompose.vply \
    --up-axis -y
"""
from __future__ import annotations

import argparse, json, os
import numpy as np

from precompute.core import ply_io, schema

# Signed unit axes for --up-axis. Bare "x"/"y"/"z" mean the positive direction.
_UP_AXES = {
    "+x": (1.0, 0.0, 0.0), "-x": (-1.0, 0.0, 0.0), "x": (1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0), "-y": (0.0, -1.0, 0.0), "y": (0.0, 1.0, 0.0),
    "+z": (0.0, 0.0, 1.0), "-z": (0.0, 0.0, -1.0), "z": (0.0, 0.0, 1.0),
}


def _percentile_rank(x: np.ndarray) -> np.ndarray:
    """Rank of each element in [0,1] (0=lowest, 1=highest). Scale-robust height band:
    an asset twice as tall gets the same ranks, so the band splits are absolute-free."""
    n = len(x)
    if n <= 1:
        return np.zeros(n, np.float64)
    order = np.argsort(np.argsort(x, kind="stable"), kind="stable")
    return order.astype(np.float64) / float(n - 1)


def classify(xyz: np.ndarray, albedo: np.ndarray, up: np.ndarray, *,
             ground_pct: float, grass_pct: float,
             green_margin: float, red_margin: float) -> np.ndarray:
    """Per-Gaussian material label (u8) from height + albedo color. Factored out (like
    transmission.assign_trans) so the distribution gate in main() has a seam a test can
    break (stub it to return a blanket single label) to prove the gate actually fires.

    Rules (interpretable, first applicable wins):
      green-dominant (g>r+m and g>b+m) -> grass if low, else leaf
      red-dominant   (r>g+m and r>b+m) and not green -> opaque (terracotta pot / hard surface)
      otherwise (neutral/brown)        -> ground if low, else bark
    `up` is a 3-vector along world-up; height = xyz . up_hat, ranked to a percentile."""
    xyz = np.asarray(xyz, np.float64).reshape(-1, 3)
    albedo = np.asarray(albedo, np.float64).reshape(-1, 3)
    n = xyz.shape[0]
    up = np.asarray(up, np.float64).reshape(3)
    up = up / max(float(np.linalg.norm(up)), 1e-12)

    rank = _percentile_rank(xyz @ up)                 # 0=lowest, 1=highest along up
    r, g, b = albedo[:, 0], albedo[:, 1], albedo[:, 2]
    green_dom = (g > r + green_margin) & (g > b + green_margin)
    red_dom = (r > g + red_margin) & (r > b + red_margin)

    lid = schema.LABEL_IDS
    label = np.full(n, lid["ground"], np.uint8)       # default; overwritten below

    is_grass = green_dom & (rank < grass_pct)
    is_leaf = green_dom & (rank >= grass_pct)
    is_opaque = red_dom & (~green_dom)                # green takes priority over red
    rest = (~green_dom) & (~is_opaque)                # neutral / brown
    is_ground = rest & (rank < ground_pct)
    is_bark = rest & (rank >= ground_pct)

    label[is_grass] = lid["grass"]
    label[is_leaf] = lid["leaf"]
    label[is_opaque] = lid["opaque"]
    label[is_ground] = lid["ground"]
    label[is_bark] = lid["bark"]
    return label


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True, help="decompose.vply (geometry+albedo)")
    ap.add_argument("--out", default=None,
                    help="output decompose.vply (default: rewrite --in in place)")
    ap.add_argument("--up-axis", dest="up_axis", default="-y", choices=sorted(_UP_AXES),
                    help="world-up axis in the (COLMAP) decompose frame. Default -y "
                         "(COLMAP is y-down, so up is -Y). Percentile height band.")
    ap.add_argument("--ground-pct", dest="ground_pct", type=float, default=0.33,
                    help="height percentile [0,1] below which neutral/brown gaussians are "
                         "ground (else bark). Default 0.33.")
    ap.add_argument("--grass-pct", dest="grass_pct", type=float, default=0.5,
                    help="height percentile [0,1] below which green gaussians are grass "
                         "(else leaf). Default 0.5.")
    ap.add_argument("--green-margin", dest="green_margin", type=float, default=0.02,
                    help="albedo margin: g must exceed BOTH r and b by this to be foliage "
                         "(grass/leaf). Default 0.02.")
    ap.add_argument("--red-margin", dest="red_margin", type=float, default=0.03,
                    help="albedo margin: r must exceed BOTH g and b by this (and not be "
                         "green) to be the opaque terracotta bucket. Default 0.03.")
    ap.add_argument("--max-class-frac", dest="max_class_frac", type=float, default=0.95,
                    help="distribution gate: FAIL if any single label claims MORE than "
                         "this fraction of gaussians (a degenerate blanket). Default 0.95.")
    ap.add_argument("--min-classes", dest="min_classes", type=int, default=2,
                    help="distribution gate: FAIL if fewer than this many distinct labels "
                         "are present. Default 2.")
    args = ap.parse_args()

    # explicit empty-string reject (NOT `or`): --out "" must not silently rewrite --in.
    if args.out is not None and args.out == "":
        raise SystemExit("[label] --out must not be empty (omit it to rewrite --in)")
    out = args.inp if args.out is None else args.out

    # validate flags BEFORE reading/writing anything (fail-closed, pre-write: a bad flag
    # never clobbers a prior good decompose.vply). raise SystemExit, NOT assert, so it
    # survives `python -O` (matches export.py / transmission.py).
    for name, val in (("--ground-pct", args.ground_pct), ("--grass-pct", args.grass_pct),
                      ("--max-class-frac", args.max_class_frac)):
        if not np.isfinite(val) or val < 0.0 or val > 1.0:
            raise SystemExit(f"[label] FATAL: {name}={val} out of [0,1]")
    for name, val in (("--green-margin", args.green_margin), ("--red-margin", args.red_margin)):
        if not np.isfinite(val) or val < 0.0:
            raise SystemExit(f"[label] FATAL: {name}={val} must be finite and >= 0")
    if args.min_classes < 1:
        raise SystemExit(f"[label] FATAL: --min-classes={args.min_classes} must be >= 1")

    up = np.asarray(_UP_AXES[args.up_axis], np.float64)

    g = ply_io.read_decompose_ply(args.inp)
    n = int(g["xyz"].shape[0])
    if n <= 0:
        raise SystemExit("[label] FATAL: decompose has 0 gaussians")

    label = classify(g["xyz"], g["albedo"], up,
                     ground_pct=args.ground_pct, grass_pct=args.grass_pct,
                     green_margin=args.green_margin, red_margin=args.red_margin)

    # ---- metrics computed from the IN-MEMORY labels ----
    lids, counts = np.unique(label, return_counts=True)
    histogram = {schema.LABELS.get(int(lid), f"label_{int(lid)}"): int(c)
                 for lid, c in zip(lids, counts)}
    n_classes = int(len(lids))
    max_frac = float(counts.max()) / float(n)
    dominant = schema.LABELS.get(int(lids[int(np.argmax(counts))]), "?")

    metrics = {
        "stage": "label",
        "schema_version": schema.SCHEMA_VERSION,
        "n_gaussians": n,
        "up_axis": args.up_axis,
        "params": {
            "ground_pct": args.ground_pct, "grass_pct": args.grass_pct,
            "green_margin": args.green_margin, "red_margin": args.red_margin,
            "max_class_frac": args.max_class_frac, "min_classes": args.min_classes,
        },
        "label_histogram": histogram,
        "n_classes": n_classes,
        "max_class_frac": max_frac,
        "dominant_label": dominant,
        # out-of-schema safety: every assigned id must be a known label.
        "unknown_labels": sorted(int(x) for x in lids if int(x) not in schema.LABELS),
    }

    # ---- fail-closed distribution gate: the metric that FAILS if the stage broke
    # (CLAUDE.md). Runs BEFORE any write. This is the NON-VACUOUS gate — it fires if the
    # classifier degenerated to a single blanket label (the exact pre-label behavior this
    # stage exists to kill), which the zero-init / range checks alone cannot catch.
    if metrics["unknown_labels"]:
        raise SystemExit(f"[label] FATAL: assigned out-of-schema labels {metrics['unknown_labels']}")
    if n_classes < args.min_classes:
        raise SystemExit(
            f"[label] FATAL: only {n_classes} distinct label(s) "
            f"({sorted(histogram)}); expected >= {args.min_classes} — classifier "
            "degenerated toward a blanket label (loosen thresholds or check the input)")
    if max_frac > args.max_class_frac:
        raise SystemExit(
            f"[label] FATAL: label '{dominant}' claims {max_frac:.3f} of gaussians "
            f"(> {args.max_class_frac}) — degenerate near-blanket classification")

    # ---- all gates passed: NOW write outputs (decompose.vply, then metrics) ----
    # Rewrite the decompose intermediate preserving all solved columns, appending/replacing
    # ONLY the label column (write_decompose_ply reconstructs the file from these arrays).
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    # ATOMIC (A2-01): `--in X --out X` rewrites the only decompose.vply, so both files are
    # staged to same-dir tmps first and replaced only once everything is written -- a failed
    # write (ENOSPC / ulimit -f / SIGKILL) leaves the prior decompose.vply untouched.
    mpath = os.path.join(os.path.dirname(os.path.abspath(out)), "metrics_label.json")
    with ply_io.AtomicPublish() as pub:
        pub.stage_with(out, lambda t: ply_io.write_decompose_ply(
            t, xyz=g["xyz"], sh0=g["f_dc"], opacity=g["opacity"], scales=g["scale"],
            quats=g["rot"], albedo=g["albedo"], normal=g["normal"], rough=g["rough"],
            label=label))
        pub.stage_bytes(mpath, json.dumps(metrics, indent=2).encode())
        pub.commit()

    hist_str = " ".join(f"{k}={v}" for k, v in histogram.items())
    print(f"[label] {n} gaussians -> {out}  ({n_classes} classes: {hist_str}; "
          f"dominant {dominant}={max_frac:.3f}, up={args.up_axis})")
    print(f"[label] metrics -> {mpath}")


if __name__ == "__main__":
    main()
