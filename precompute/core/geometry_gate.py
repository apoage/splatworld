"""Shared finite-geometry gate: finite xyz/scale/rot and non-zero quaternions.

One implementation for every producer that ships splat geometry (export, vanilla_to_relight,
the vanilla PLY writer). isfinite, NOT isnan: Inf in xyz/scale/rot shipped before (T6).
Each message names the field, the offending row count and the first offending indices."""
from __future__ import annotations

import numpy as np

_FIRST = 5


def _fmt_idx(mask: np.ndarray) -> str:
    idx = np.flatnonzero(mask)[:_FIRST].tolist()
    return f"first indices {idx}"


def quat_problems(rot) -> list:
    """Problems for an (N,4) quaternion array: non-finite rows, else zero-norm rows."""
    rot = np.asarray(rot)
    if not rot.size:
        return []
    rot = rot.reshape(-1, rot.shape[-1])
    bad = ~np.isfinite(rot).all(axis=-1)
    if bool(bad.any()):
        return [f"rot: {int(bad.sum())} non-finite row(s) ({_fmt_idx(bad)})"]
    zero = np.linalg.norm(rot.astype(np.float64), axis=1) <= 0.0
    if bool(zero.any()):
        return [f"rot: {int(zero.sum())} zero-norm quaternion(s) ({_fmt_idx(zero)})"]
    return []


def finite_geometry_problems(xyz, scale, rot) -> list:
    """List of human-readable problems ([] = clean) for xyz/scale/rot arrays."""
    out = []
    for key, arr in (("xyz", xyz), ("scale", scale)):
        arr = np.asarray(arr)
        if arr.size:
            bad = ~np.isfinite(arr.reshape(arr.shape[0], -1)).all(axis=1)
            if bool(bad.any()):
                out.append(f"{key}: {int(bad.sum())} non-finite row(s) ({_fmt_idx(bad)})")
    out.extend(quat_problems(rot))
    return out
