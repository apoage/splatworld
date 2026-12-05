"""T55: train_base must refuse non-finite / zero-norm gaussian params BEFORE publishing
(A3-03). A refusal = metrics_train_base_refused.json + exit GATE_REFUSED_EXIT, prior
train_base.ply + metrics_train_base.json untouched, nothing new published."""
import hashlib
import json

import numpy as np
import pytest

import precompute.stages.train_base as tb
from precompute.core import ply_io

N = 10
KW = dict(n_final=N, psnr=20.0, n_test=2, n_imgs=16, min_psnr=15.0, max_gaussians=None,
          test_every=8)


def clean_geometry(n=N):
    rng = np.random.RandomState(0)
    g = {"xyz": rng.randn(n, 3).astype(np.float32),
         "scale": rng.randn(n, 3).astype(np.float32) - 3,
         "rot": np.tile(np.array([1, 0, 0, 0], np.float32), (n, 1)),
         "opacity": rng.randn(n).astype(np.float32),
         "sh0": rng.rand(n, 1, 3).astype(np.float32),
         "shN": rng.rand(n, 3, 3).astype(np.float32)}
    return g


def _writer(g):
    def write_ply(path):
        ply_io.write_standard_3dgs_ply(path, xyz=g["xyz"], sh0=g["sh0"], shN=g["shN"],
                                       opacity=g["opacity"], scales=g["scale"], quats=g["rot"])
    return write_ply


def _run(out, g, metrics=None):
    tb.finalize_train_base(out=str(out), metrics=metrics or {"psnr_heldout_db": 20.0},
                           write_ply=_writer(g), geometry=g, **KW)


def _seed(tmp_path):
    out = tmp_path / "train_base.ply"
    m = tmp_path / "metrics_train_base.json"
    out.write_bytes(b"GOOD-PLY")
    m.write_text('{"psnr_heldout_db": 31.0}')
    return out, m


def _refuse(tmp_path, g, needle, capsys):
    out, m = _seed(tmp_path)
    with pytest.raises(SystemExit) as ei:
        _run(out, g, {"psnr_heldout_db": 20.0, "marker": 1})
    assert ei.value.code == tb.GATE_REFUSED_EXIT == 3
    cap = capsys.readouterr()
    assert needle in cap.out and needle in cap.err
    # nothing published: prior pair byte-identical, no tmp litter
    assert out.read_bytes() == b"GOOD-PLY"
    assert m.read_text() == '{"psnr_heldout_db": 31.0}'
    assert not list(tmp_path.glob("*.tmp"))
    ref = json.loads((tmp_path / "metrics_train_base_refused.json").read_text())
    assert ref["marker"] == 1
    # T59: the refused file says WHY (metrics look healthy for the finite gate)
    assert ref["refused"] is True
    assert isinstance(ref["refused_reason"], str) and needle in ref["refused_reason"]


def test_a3_probe_xyz_nan_scale_inf_opacity_nan(tmp_path, capsys):
    """The A3 audit probe: xyz NaN@2, scale Inf@5, opacity NaN@7, psnr 20."""
    g = clean_geometry()
    g["xyz"][2, 0] = np.nan
    g["scale"][5, 1] = np.inf
    g["opacity"][7] = np.nan
    _refuse(tmp_path, g, "xyz: 1 non-finite row(s) (first indices [2])", capsys)


@pytest.mark.parametrize("field,idx,val,needle", [
    ("xyz", (3, 1), np.nan, "xyz: 1 non-finite"),
    ("xyz", (3, 1), np.inf, "xyz: 1 non-finite"),
    ("scale", (4, 2), np.inf, "scale: 1 non-finite"),
    ("scale", (4, 2), np.nan, "scale: 1 non-finite"),
    ("rot", (6, 0), np.nan, "rot: 1 non-finite"),
    ("opacity", (7,), np.nan, "opacity: 1 non-finite"),
    ("opacity", (7,), -np.inf, "opacity: 1 non-finite"),
    # T60: sh0/shN are gated directly (no derived concat); the reason names the real field
    ("sh0", (8, 0, 2), np.nan, "sh0: 1 non-finite"),
    ("sh0", (8, 0, 1), np.inf, "sh0: 1 non-finite"),
    ("shN", (8, 2, 2), np.nan, "shN: 1 non-finite"),
    ("shN", (8, 0, 0), -np.inf, "shN: 1 non-finite"),
])
def test_each_field_refused(tmp_path, capsys, field, idx, val, needle):
    g = clean_geometry()
    g[field][idx] = val
    _refuse(tmp_path, g, needle, capsys)


def test_zero_norm_quaternion_refused(tmp_path, capsys):
    g = clean_geometry()
    g["rot"][1] = 0.0
    _refuse(tmp_path, g, "rot: 1 zero-norm quaternion", capsys)


def test_refusal_never_calls_write_ply(tmp_path):
    out, _ = _seed(tmp_path)
    g = clean_geometry(); g["opacity"][0] = np.nan
    called = []
    with pytest.raises(SystemExit):
        tb.finalize_train_base(out=str(out), metrics={}, write_ply=lambda p: called.append(p),
                               geometry=g, **KW)
    assert called == []


def test_valid_publishes_and_is_deterministic(tmp_path):
    """Valid run: ply + metrics published; bytes depend only on inputs ."""
    out = tmp_path / "train_base.ply"
    _run(out, clean_geometry(), {"psnr_heldout_db": 20.0})
    assert not (tmp_path / "metrics_train_base_refused.json").exists()
    d1 = (hashlib.md5(out.read_bytes()).hexdigest(),
          hashlib.md5((tmp_path / "metrics_train_base.json").read_bytes()).hexdigest())
    out2 = tmp_path / "b" / "train_base.ply"
    out2.parent.mkdir()
    _run(out2, clean_geometry(), {"psnr_heldout_db": 20.0})
    d2 = (hashlib.md5(out2.read_bytes()).hexdigest(),
          hashlib.md5((out2.parent / "metrics_train_base.json").read_bytes()).hexdigest())
    assert d1 == d2
    # md5 of the same fixture published by main 9ceeb69 (pre-gate code path): valid runs unchanged
    assert d1 == ("3880fe5eb6cc7ce93c281e2e50b2ba7d", "d47de6dd911fff95d130bbc2d039b0a4")


def test_empty_sh_arrays_do_not_crash_the_gate():
    """T60 (R61 NIT-4): the finite gate has no reshape(n_final, -1); zero-row sh0/shN must not
    raise ValueError (a reshape(0, -1) would), and shN with zero width (sh_degree 0) is fine."""
    g = clean_geometry(0)
    g["shN"] = np.zeros((0, 0, 3), np.float32)
    kw = {**KW, "n_final": 0}
    with pytest.raises(SystemExit, match="produced 0 gaussians"):
        tb.check_gates(geometry=g, **kw)
    # finite-gate path itself on zero-row arrays: reached with n_final > 0 but empty arrays
    tb.check_gates(geometry=g, **KW)
