"""T6: export must fail closed on non-finite xyz/scale/rot, zero-norm quats, and labels
outside schema.LABELS; schema.validate_ranges must reject unknown keys."""
import json
import sys

import numpy as np
import pytest

from precompute.core import ply_io, schema
from precompute.stages import export as export_mod

N = 8


def _std_ply(tmp_path, scales=None, quats=None, xyz=None):
    rng = np.random.default_rng(3)
    xyz = rng.normal(size=(N, 3)).astype(np.float32) if xyz is None else xyz
    sh0 = rng.normal(size=(N, 3)).astype(np.float32)
    shN = np.zeros((N, 0, 3), np.float32)
    opacity = np.zeros(N, np.float32)
    scales = np.log(np.full((N, 3), 0.1, np.float32)) if scales is None else scales
    quats = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1)) if quats is None else quats
    p = tmp_path / "train_base.ply"
    # write_standard_3dgs_ply (T20) refuses zero-norm/non-finite quats, so a deliberately bad
    # quaternion row is patched into the raw bytes AFTER a valid write.
    bad = ~np.isfinite(quats).all(axis=1) | (np.linalg.norm(quats, axis=1) == 0.0)
    good = np.where(bad[:, None], np.array([1.0, 0, 0, 0], np.float32), quats)
    ply_io.write_standard_3dgs_ply(str(p), xyz, sh0, shN, opacity, scales, good)
    for row in np.flatnonzero(bad):
        _set_rot_row_raw(p, int(row), quats[row])
    return p


def _run(tmp_path, monkeypatch, argv_extra, inp):
    out = tmp_path / "asset.ply"
    sentinel = b"SENTINEL-do-not-clobber"
    out.write_bytes(sentinel)
    monkeypatch.setattr(sys, "argv", ["export", "--in", str(inp), "--out", str(out), *argv_extra])
    with pytest.raises(SystemExit) as ei:
        export_mod.main()
    assert ei.value.code not in (0, None)
    assert out.read_bytes() == sentinel                       # not clobbered
    assert not (tmp_path / "metrics_export.json").exists()    # no "ok" metrics
    ref = tmp_path / "metrics_export_refused.json"
    assert ref.exists()
    return json.loads(ref.read_text())


def _bad_scale(v):
    s = np.log(np.full((N, 3), 0.1, np.float32))
    s[2, 1] = v
    return s


@pytest.mark.parametrize("v", [np.nan, np.inf, -np.inf])
def test_nonfinite_scale_refused(tmp_path, monkeypatch, v):
    m = _run(tmp_path, monkeypatch, [], _std_ply(tmp_path, scales=_bad_scale(v)))
    assert "scale" in m["refused_reason"]


@pytest.mark.parametrize("v", [np.nan, np.inf])
def test_nonfinite_rot_refused(tmp_path, monkeypatch, v):
    q = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1))
    q[1, 2] = v
    m = _run(tmp_path, monkeypatch, [], _std_ply(tmp_path, quats=q))
    assert "rot" in m["refused_reason"]


def test_zero_norm_quat_refused(tmp_path, monkeypatch):
    q = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1))
    q[4] = 0.0
    m = _run(tmp_path, monkeypatch, [], _std_ply(tmp_path, quats=q))
    assert "rot" in m["refused_reason"]


def test_inf_xyz_refused(tmp_path, monkeypatch):
    xyz = np.random.default_rng(3).normal(size=(N, 3)).astype(np.float32)
    xyz[0, 0] = np.inf
    m = _run(tmp_path, monkeypatch, [], _std_ply(tmp_path, xyz=xyz))
    assert "xyz" in m["refused_reason"]


@pytest.mark.parametrize("lab", ["7", "255", "300", "-1"])
def test_unknown_label_flag_refused(tmp_path, monkeypatch, lab):
    m = _run(tmp_path, monkeypatch, ["--label", lab], _std_ply(tmp_path))
    assert "unknown_labels" in m["refused_reason"]


def test_unknown_label_decompose_column_refused(tmp_path, monkeypatch):
    rng = np.random.default_rng(4)
    xyz = rng.normal(size=(N, 3)).astype(np.float32)
    sh0 = rng.normal(size=(N, 3)).astype(np.float32)
    scales = np.log(np.full((N, 3), 0.1, np.float32))
    quats = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1))
    normal = rng.normal(size=(N, 3)).astype(np.float32)
    normal /= np.linalg.norm(normal, axis=1, keepdims=True)
    lab = np.zeros(N, np.uint8)
    lab[3] = 9
    dec = tmp_path / "decompose.ply"
    ply_io.write_decompose_ply(str(dec), xyz, sh0, np.zeros(N, np.float32), scales, quats,
                               np.full((N, 3), 0.5, np.float32), normal,
                               np.full(N, 0.5, np.float32), label=lab)
    m = _run(tmp_path, monkeypatch, ["--from-decompose", str(dec)], dec)
    assert "unknown_labels" in m["refused_reason"]


def test_valid_asset_still_exports(tmp_path, monkeypatch):
    out = tmp_path / "asset.ply"
    monkeypatch.setattr(sys, "argv", ["export", "--in", str(_std_ply(tmp_path)),
                                      "--out", str(out), "--label", "4"])
    export_mod.main()
    assert out.exists() and (tmp_path / "metrics_export.json").exists()
    assert not (tmp_path / "metrics_export_refused.json").exists()


def test_validate_ranges_rejects_unknown_key():
    with pytest.raises(ValueError, match="Rough"):
        schema.validate_ranges({"albedo_r": np.zeros(2), "Rough": np.array([9.0])})
    assert schema.validate_ranges({"rough": np.array([0.5])}) == []


def _set_rot_row_raw(path, row, q):
    """Overwrite rot_0..3 of one row in a standard-3DGS PLY's raw bytes (bypasses the writer)."""
    raw = path.read_bytes()
    hdr_end = raw.index(b"end_header\n") + len(b"end_header\n")
    names = [ln.split()[-1] for ln in raw[:hdr_end].decode().splitlines()
             if ln.startswith("property")]
    arr = np.frombuffer(raw[hdr_end:], dtype=np.dtype([(n, "<f4") for n in names])).copy()
    for k in range(4):
        arr[f"rot_{k}"][row] = q[k]
    path.write_bytes(raw[:hdr_end] + arr.tobytes())


def _zero_rot_row_raw(path, row):
    """Rewrite a standard-3DGS PLY's raw bytes with rot_0..3 == 0 on one row, bypassing
    write_standard_3dgs_ply (which normalizes quats, so it can never emit a zero one)."""
    raw = path.read_bytes()
    hdr_end = raw.index(b"end_header\n") + len(b"end_header\n")
    names = [ln.split()[-1] for ln in raw[:hdr_end].decode().splitlines()
             if ln.startswith("property")]
    arr = np.frombuffer(raw[hdr_end:], dtype=np.dtype([(n, "<f4") for n in names])).copy()
    for k in range(4):
        arr[f"rot_{k}"][row] = 0.0
    path.write_bytes(raw[:hdr_end] + arr.tobytes())


def test_zero_norm_quat_raw_ply_refused(tmp_path, monkeypatch):
    p = _std_ply(tmp_path)
    _zero_rot_row_raw(p, 4)
    assert float(np.linalg.norm(ply_io.read_standard_3dgs_ply(str(p))["rot"][4])) == 0.0
    m = _run(tmp_path, monkeypatch, [], p)
    assert "zero-norm" in m["refused_reason"]


def test_success_removes_stale_refused_file(tmp_path, monkeypatch):
    bad = _std_ply(tmp_path, xyz=np.full((N, 3), np.inf, np.float32))
    _run(tmp_path, monkeypatch, [], bad)          # leaves metrics_export_refused.json
    ref = tmp_path / "metrics_export_refused.json"
    assert ref.exists()
    out = tmp_path / "asset.ply"
    good = _std_ply(tmp_path)                      # overwrite same input path with a valid one
    monkeypatch.setattr(sys, "argv", ["export", "--in", str(good), "--out", str(out),
                                      "--label", "4"])
    export_mod.main()
    assert (tmp_path / "metrics_export.json").exists()
    assert not ref.exists()
