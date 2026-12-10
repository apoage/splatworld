#!/usr/bin/env python3
"""T71 read-only probe: how much colour does dropping SH bands 1-3 change?

Reads PLY headers + (memory-mapped, subsampled) vertex data. Never writes next to
the input. Evaluates the GDGS get_color() formula (gsplat_projection.glsl:104-131)
with full SH (deg 0-3) vs DC-only for random view directions, per sampled splat.
Usage: python -I sh_trim_probe.py <ply> [<ply> ...] [--splats N] [--views M]
"""
import argparse, json, sys
import numpy as np

C0 = 0.28209479177387814; C1 = 0.4886025119029199
C2 = [1.0925484305920792, 1.0925484305920792, 0.31539156525252005, 1.0925484305920792, 0.5462742152960396]
C3 = [0.5900435899266435, 2.890611442640554, 0.4570457994644658, 0.3731763325901154,
      0.4570457994644658, 1.445305721320277, 0.5900435899266435]


def read_header(path):
    with open(path, "rb") as f:
        raw = f.read(20000)
    end = raw.index(b"end_header\n") + len(b"end_header\n")
    names, types, n = [], [], 0
    for ln in raw[:end].decode().splitlines():
        t = ln.split()
        if t[:2] == ["element", "vertex"]:
            n = int(t[2])
        elif t and t[0] == "property":
            types.append(t[1]); names.append(t[2])
    return end, n, names, types


def sh_color(sh, d):
    """sh: (N,16,3) coefficients (DC first); d: (M,3) unit dirs -> (N,M,3) before clamp."""
    x, y, z = d[:, 0], d[:, 1], d[:, 2]
    xx, yy, zz, xy, yz, xz = x*x, y*y, z*z, x*y, y*z, x*z
    b = [None]*16
    b[0] = np.full_like(x, C0)
    b[1] = -C1*y; b[2] = C1*z; b[3] = -C1*x
    b[4] = C2[0]*xy; b[5] = -C2[1]*yz; b[6] = C2[2]*(2*zz-xx-yy); b[7] = -C2[3]*xz; b[8] = C2[4]*(xx-yy)
    b[9] = -C3[0]*y*(3*xx-yy); b[10] = C3[1]*x*yz; b[11] = -C3[2]*y*(4*zz-xx-yy)
    b[12] = C3[3]*z*(2*zz-3*xx-3*yy); b[13] = -C3[4]*x*(4*zz-xx-yy); b[14] = C3[5]*z*(xx-yy); b[15] = -C3[6]*x*(xx-3*yy)
    B = np.stack(b, 0)  # (16,M)
    return 0.5 + np.einsum("nkc,km->nmc", sh, B[:sh.shape[1]])


def probe(path, nsplat, nview, seed=0):
    off, n, names, types = read_header(path)
    out = {"file": path, "vertices": n, "has_f_rest": any(s.startswith("f_rest_") for s in names)}
    if not out["has_f_rest"]:
        out["note"] = "no f_rest_* columns: file carries no SH bands 1-3 (nothing to trim)"
        return out
    assert all(t == "float" for t in types), "float-only PLY expected"
    mm = np.memmap(path, dtype="<f4", mode="r", offset=off, shape=(n, len(names)))
    idx = np.sort(np.random.default_rng(seed).choice(n, min(nsplat, n), replace=False))
    col = {s: i for i, s in enumerate(names)}
    dc = np.stack([mm[idx, col[f"f_dc_{c}"]] for c in range(3)], -1)
    rest = np.stack([mm[idx, col[f"f_rest_{i}"]] for i in range(45)], -1).astype(np.float64)
    dc = dc.astype(np.float64)
    out["sampled_splats"] = int(len(idx))
    out["f_rest_nonzero_fraction"] = float((rest != 0).mean())
    out["f_rest_all_zero_splats_fraction"] = float((rest == 0).all(1).mean())
    out["energy_ratio_rest_over_dc"] = float((rest**2).sum() / (dc**2).sum())
    # per-band energy (f_rest layout channel-major: idx = c*15 + (k-1))
    r = rest.reshape(-1, 3, 15)
    for name, sl in (("band1", slice(0, 3)), ("band2", slice(3, 8)), ("band3", slice(8, 15))):
        out[f"energy_ratio_{name}_over_dc"] = float((r[:, :, sl]**2).sum() / (dc**2).sum())
    sh = np.zeros((len(idx), 16, 3)); sh[:, 0] = dc
    sh[:, 1:, :] = r.transpose(0, 2, 1)  # (N,15,3)
    rng = np.random.default_rng(seed + 1)
    d = rng.normal(size=(nview, 3)); d /= np.linalg.norm(d, axis=1, keepdims=True)
    full = np.clip(sh_color(sh, d), 0, None)          # GDGS: max(vec3(0), ...)
    base = np.clip(sh_color(sh[:, :1], d), 0, None)   # DC only
    diff = np.abs(full - base)
    f1, b1 = np.clip(full, 0, 1), np.clip(base, 0, 1) # displayed range
    mse = float(((f1 - b1)**2).mean())
    out["views_per_splat"] = nview
    out["abs_color_diff_mean"] = float(diff.mean())
    out["abs_color_diff_p95"] = float(np.percentile(diff, 95))
    out["abs_color_diff_p99"] = float(np.percentile(diff, 99))
    out["abs_color_diff_max"] = float(diff.max())
    out["psnr_db_clamped01"] = float(10*np.log10(1.0/mse)) if mse > 0 else float("inf")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("plys", nargs="+"); ap.add_argument("--splats", type=int, default=200000)
    ap.add_argument("--views", type=int, default=64)
    a = ap.parse_args()
    print(json.dumps([probe(p, a.splats, a.views) for p in a.plys], indent=1))
