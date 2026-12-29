"""Shared finite-geometry gate: finite xyz/scale/rot and quaternions that normalise in float32.

One implementation for every producer that ships splat geometry (export, vanilla_to_relight,
the vanilla PLY writer): each imports `finite_geometry_problems` / `quat_problems` from here.
isfinite, NOT isnan: Inf in xyz/scale/rot shipped before (T6). Quaternions are judged in the
SAME precision the writers normalise in (float32; T72): a finite f32 quat whose norm underflows
to 0 or overflows to inf used to pass an f64-norm guard and then normalise to inf/NaN/0.
Each message names the field, the offending row count and the first offending indices."""
from __future__ import annotations

import numpy as np

_FIRST = 5


def _fmt_idx(mask: np.ndarray) -> str:
    idx = np.flatnonzero(mask)[:_FIRST].tolist()
    return f"first indices {idx}"


def quat_problems(rot) -> list:
    """Problems for an (N,4) quaternion array: non-finite rows (judged AFTER the float32 cast the
    writers apply), else all-zero rows, else rows whose float32 norm underflows to 0 / overflows
    to inf (their `q / norm` in float32 would be NaN or 0)."""
    rot = np.asarray(rot)
    if not rot.size:
        return []
    with np.errstate(all="ignore"):
        rot = rot.reshape(-1, rot.shape[-1]).astype(np.float32)   # the precision normalisation runs in
        bad = ~np.isfinite(rot).all(axis=-1)
        if bool(bad.any()):
            return [f"rot: {int(bad.sum())} non-finite row(s) ({_fmt_idx(bad)})"]
        zero = ~rot.any(axis=1)
        if bool(zero.any()):
            return [f"rot: {int(zero.sum())} zero-norm quaternion(s) ({_fmt_idx(zero)})"]
        norm = np.linalg.norm(rot, axis=1)                         # float32, exactly as the writers
        degen = ~np.isfinite(norm) | (norm <= 0.0)
        if bool(degen.any()):
            return [f"rot: {int(degen.sum())} quaternion(s) whose float32 norm underflows to 0 or "
                    f"overflows to inf, so normalisation gives inf/NaN/0 ({_fmt_idx(degen)})"]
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
