"""T20: finite-geometry gates. vanilla_to_relight must refuse non-finite xyz/scale/rot and
zero-norm quaternions (naming field + first indices) leaving a prior --out untouched;
write_standard_3dgs_ply must refuse zero-norm/non-finite quats; every numeric train_base
flag must reject nan/inf/non-positive values naming the flag. Valid output byte-identical."""
import hashlib
import sys
import warnings

import numpy as np
import pytest

from precompute.core import geometry_gate, ply_io
from precompute.stages import train_base as tb
from precompute.tools import vanilla_to_relight as V2R

N = 64


def _fields(seed=0):
    rng = np.random.default_rng(seed)
    q = rng.standard_normal((N, 4)).astype(np.float32)
    q /= np.linalg.norm(q, axis=1, keepdims=True)
    return dict(
        xyz=rng.standard_normal((N, 3)).astype(np.float32),
        sh0=rng.uniform(-1.0, 1.4, (N, 3)).astype(np.float32),
        shN=np.zeros((N, 0, 3), np.float32),
        opacity=rng.standard_normal(N).astype(np.float32),
        scales=(rng.standard_normal((N, 3)) * 0.3 - 2).astype(np.float32),
        quats=q)


def _raw_write(path, f):
    """Write a standard PLY bypassing write_standard_3dgs_ply's guard (to craft bad inputs)."""
    names = ["x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
             "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
    dt = np.dtype([(n, "<f4") for n in names])
    a = np.empty(N, dt)
    for i, c in enumerate("xyz"):
        a[c] = f["xyz"][:, i]
    for i in range(3):
        a[f"f_dc_{i}"] = f["sh0"][:, i]
        a[f"scale_{i}"] = f["scales"][:, i]
    a["opacity"] = f["opacity"]
    for i in range(4):
        a[f"rot_{i}"] = f["quats"][:, i]
    hdr = ["ply", "format binary_little_endian 1.0", f"element vertex {N}"]
    hdr += [f"property float {n}" for n in names] + ["end_header\n"]
    path.write_bytes("\n".join(hdr).encode() + a.tobytes())


def _run_v2r(tmp_path, monkeypatch, f, expect_fail=True, extra=()):
    inp, out = tmp_path / "van.ply", tmp_path / "van.vply"
    _raw_write(inp, f)
    sentinel = b"SENTINEL-prior-out"
    out.write_bytes(sentinel)
    monkeypatch.setattr(sys, "argv", ["v2r", "--in", str(inp), "--out", str(out), *extra])
    if expect_fail:
        with pytest.raises(SystemExit) as ei:
            V2R.main()
        assert ei.value.code not in (0, None)
        assert out.read_bytes() == sentinel
        return str(ei.value.code)
    V2R.main()
    return out


# ---- (1) vanilla_to_relight ---------------------------------------------------------
def test_a2_05_repro_nonfinite_scale_refused(tmp_path, monkeypatch):
    f = _fields()
    f["scales"][3, 0] = np.nan
    f["scales"][4, 1] = np.inf
    msg = _run_v2r(tmp_path, monkeypatch, f)
    assert "scale" in msg and "non-finite" in msg and "[3, 4]" in msg


@pytest.mark.parametrize("key,field", [("xyz", "xyz"), ("quats", "rot")])
@pytest.mark.parametrize("v", [np.nan, np.inf, -np.inf])
def test_v2r_nonfinite_xyz_rot_refused(tmp_path, monkeypatch, key, field, v):
    f = _fields()
    f[key][5, 1] = v
    msg = _run_v2r(tmp_path, monkeypatch, f)
    assert field in msg and "non-finite" in msg and "[5]" in msg


def test_v2r_zero_quat_refused(tmp_path, monkeypatch):
    f = _fields()
    f["quats"][7] = 0.0
    msg = _run_v2r(tmp_path, monkeypatch, f)
    assert "rot" in msg and "zero-norm" in msg and "[7]" in msg


def test_v2r_valid_input_md5_unchanged(tmp_path, monkeypatch):
    """Valid conversion output is pinned byte-for-byte (md5 captured on the pre-T20 code)."""
    out = _run_v2r(tmp_path, monkeypatch, _fields(), expect_fail=False,
                   extra=("--normal-orient", "outward"))
    assert hashlib.md5(out.read_bytes()).hexdigest() == V2R_MD5


# ---- (2) write_standard_3dgs_ply ----------------------------------------------------
@pytest.mark.parametrize("bad", ["zero", "nan", "inf"])
def test_writer_refuses_bad_quats(tmp_path, bad):
    f = _fields()
    f["quats"][2] = {"zero": 0.0, "nan": np.nan, "inf": np.inf}[bad]
    p = tmp_path / "o.ply"
    p.write_bytes(b"prior")
    with warnings.catch_warnings():
        warnings.simplefilter("error")             # no RuntimeWarning from the divide either
        with pytest.raises(ValueError, match=r"rot: 1 (zero-norm|non-finite).*\[2\]"):
            ply_io.write_standard_3dgs_ply(str(p), f["xyz"], f["sh0"], f["shN"], f["opacity"],
                                           f["scales"], f["quats"])
    assert p.read_bytes() == b"prior"


def test_writer_valid_output_md5_unchanged(tmp_path):
    f = _fields()
    p = tmp_path / "o.ply"
    ply_io.write_standard_3dgs_ply(str(p), f["xyz"], f["sh0"], f["shN"], f["opacity"],
                                   f["scales"], f["quats"])
    assert hashlib.md5(p.read_bytes()).hexdigest() == WRITER_MD5


def test_helper_clean_and_messages():
    f = _fields()
    assert geometry_gate.finite_geometry_problems(f["xyz"], f["scales"], f["quats"]) == []
    assert geometry_gate.finite_geometry_problems(np.zeros((0, 3)), np.zeros((0, 3)),
                                                  np.zeros((0, 4))) == []


# ---- (3) train_base numeric flags ---------------------------------------------------
BAD_ANY = ["nan", "inf", "-inf", "abc"]
POS_INT = ["--steps", "--test-every", "--max-gaussians", "--refine-stop-iter"]
POS_FLOAT = ["--grow-grad2d"]
NONNEG_INT = ["--sh-degree", "--gpu"]
REQ = ["--sparse", "s", "--images", "i", "--out", "o"]


def _parse(monkeypatch, *flags):
    monkeypatch.setattr(sys, "argv", ["train_base", *REQ, *flags])
    return tb.build_parser().parse_args(sys.argv[1:])


_CASES = [(f, v) for f in POS_INT + POS_FLOAT + NONNEG_INT for v in BAD_ANY + ["-1"]]
_CASES += [(f, "1.5") for f in POS_INT + NONNEG_INT]      # integer flags reject a fraction


@pytest.mark.parametrize("flag,val", _CASES)
def test_numeric_flag_rejects_garbage(flag, val, capsys):
    with pytest.raises(SystemExit) as ei:
        tb.build_parser().parse_args([*REQ, flag, val])
    assert ei.value.code == 2
    assert flag in capsys.readouterr().err


@pytest.mark.parametrize("flag", POS_INT + POS_FLOAT)
def test_positive_flag_rejects_zero(flag, capsys):
    with pytest.raises(SystemExit) as ei:
        tb.build_parser().parse_args([*REQ, flag, "0"])
    assert ei.value.code == 2 and flag in capsys.readouterr().err


def test_valid_flags_accepted():
    a = tb.build_parser().parse_args(
        [*REQ, "--steps", "10", "--sh-degree", "0", "--test-every", "2", "--min-psnr", "-5",
         "--max-gaussians", "100", "--grow-grad2d", "4e-4", "--refine-stop-iter", "5",
         "--gpu", "0"])
    assert (a.steps, a.sh_degree, a.test_every, a.max_gaussians, a.refine_stop_iter) == \
        (10, 0, 2, 100, 5)
    assert a.grow_grad2d == pytest.approx(4e-4)


V2R_MD5 = "7904878f860b8b0c76e34a6be6cccaec"
WRITER_MD5 = "d50bf95fb6b7ac9b3663f455f453c101"
