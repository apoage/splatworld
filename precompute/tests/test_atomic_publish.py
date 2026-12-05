"""A2-01 / A2-02: every PLY/metrics writer publishes ATOMICALLY (same-dir tmp + fsync +
os.replace). A failed write must leave the prior target byte-identical and no *.tmp behind.

Failure injection (`_failing_open`) shadows `open` in the named modules with a wrapper whose
write() raises ENOSPC after N bytes -- implementation-independent, so the same tests are RED
on the old direct `open(path, "wb")` writers and GREEN on the atomic ones.
"""
import errno
import hashlib
import json
import os
import resource
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest

from precompute.core import ply_io
from precompute.stages import export as export_mod
from precompute.stages import label as label_mod
from precompute.stages import transmission as trans_mod

REPO = Path(__file__).resolve().parents[2]


def _md5(p):
    return hashlib.md5(Path(p).read_bytes()).hexdigest()


def _no_tmp(d):
    return [p.name for p in Path(d).iterdir() if p.name.endswith(".tmp")]


class _FailingFile:
    def __init__(self, f, limit):
        self._f, self._left = f, limit

    def write(self, data):
        data = bytes(data) if not isinstance(data, (bytes, str)) else data
        if len(data) > self._left:
            if self._left > 0:
                self._f.write(data[: self._left])
                self._f.flush()
            self._left = 0
            raise OSError(errno.ENOSPC, "No space left on device (injected)")
        self._left -= len(data)
        return self._f.write(data)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self._f.close()
        return False

    def __getattr__(self, k):
        return getattr(self._f, k)


def _failing_open(monkeypatch, modules, needle, limit=100):
    """In each module, `open(path, 'w*')` whose path contains `needle` fails after `limit` bytes."""
    real = open

    def fake(path, mode="r", *a, **kw):
        f = real(path, mode, *a, **kw)
        if "w" in mode and needle in os.fspath(path):
            return _FailingFile(f, limit)
        return f

    for m in modules:
        monkeypatch.setattr(m, "open", fake, raising=False)


# ---- fixtures -------------------------------------------------------------------
def _arrays(n=40, seed=0):
    rng = np.random.default_rng(seed)
    nrm = rng.standard_normal((n, 3)).astype(np.float32)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
    return dict(
        xyz=rng.standard_normal((n, 3)).astype(np.float32),
        sh0=rng.standard_normal((n, 3)).astype(np.float32) * 0.3,
        opacity=np.zeros(n, np.float32),
        scales=np.log(np.full((n, 3), 0.1, np.float32)),
        quats=np.tile(np.array([1.0, 0, 0, 0], np.float32), (n, 1)),
        albedo=np.clip(rng.random((n, 3)).astype(np.float32), 0, 1),
        normal=nrm, rough=np.full(n, 0.5, np.float32))


def _write_decompose(path, n=40, seed=0, **kw):
    ply_io.write_decompose_ply(str(path), **_arrays(n, seed), **kw)


def _asset(n=40):
    rng = np.random.default_rng(1)
    return ply_io.AssetGaussians(
        xyz=rng.normal(size=(n, 3)).astype(np.float32),
        scale=np.log(np.full((n, 3), 0.1, np.float32)),
        rot=np.tile(np.array([1.0, 0, 0, 0], np.float32), (n, 1)),
        opacity=np.zeros(n, np.float32),
        albedo=np.full((n, 3), 0.5, np.float32),
        normal=np.tile(np.array([0.0, 1.0, 0.0], np.float32), (n, 1)),
        rough=np.full(n, 0.6, np.float32), trans=np.zeros(n, np.float32),
        label=(np.arange(n) % 4).astype(np.uint8))


# ---- (1) writer-level: prior bytes survive, no tmp ------------------------------
def _w_decompose(p):
    ply_io.write_decompose_ply(str(p), **_arrays(60, 5))


def _w_asset(p):
    ply_io.write_asset_ply(str(p), _asset(60))


def _w_std(p):
    a = _arrays(60, 5)
    ply_io.write_standard_3dgs_ply(str(p), a["xyz"], a["sh0"], np.zeros((60, 0, 3), np.float32),
                                   a["opacity"], a["scales"], a["quats"])


@pytest.mark.parametrize("writer", [_w_decompose, _w_asset, _w_std],
                         ids=["decompose", "asset", "standard3dgs"])
def test_writer_failure_keeps_prior_bytes_and_leaves_no_tmp(tmp_path, monkeypatch, writer):
    target = tmp_path / "x.ply"
    target.write_bytes(b"PRIOR-GOOD-BYTES" * 1000)
    before = _md5(target)
    _failing_open(monkeypatch, [ply_io], "x.ply", limit=300)
    with pytest.raises(OSError, match="injected"):
        writer(target)
    assert _md5(target) == before
    assert _no_tmp(tmp_path) == []


def test_writer_success_leaves_no_tmp_and_reads_back(tmp_path):
    t = tmp_path / "d.ply"
    _write_decompose(t)
    assert ply_io.read_decompose_ply(str(t))["xyz"].shape == (40, 3)
    assert _no_tmp(tmp_path) == []


def test_atomic_publish_abort_and_commit(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"A0")
    b.write_bytes(b"B0")
    with pytest.raises(RuntimeError):
        with ply_io.AtomicPublish() as pub:
            pub.stage_bytes(a, b"A1")
            pub.stage_bytes(b, b"B1")
            raise RuntimeError("boom")
    assert (a.read_bytes(), b.read_bytes()) == (b"A0", b"B0") and _no_tmp(tmp_path) == []
    with ply_io.AtomicPublish() as pub:
        pub.stage_bytes(a, b"A1")
        pub.stage_bytes(b, b"B1")
        pub.commit()
    assert (a.read_bytes(), b.read_bytes()) == (b"A1", b"B1") and _no_tmp(tmp_path) == []


# ---- (2) label in place -----------------------------------------------------------
def test_label_in_place_failed_write_keeps_decompose_readable(tmp_path, monkeypatch):
    x = tmp_path / "decompose.vply"
    _write_decompose(x, n=200)
    before = _md5(x)
    _failing_open(monkeypatch, [ply_io, label_mod], "decompose.vply", limit=500)
    monkeypatch.setattr(sys, "argv", ["label", "--in", str(x), "--out", str(x), "--up-axis", "+y",
                                      "--ground-pct", "0.3"])
    with pytest.raises((OSError, SystemExit)) as ei:
        label_mod.main()
    if ei.type is SystemExit:                       # a gate refusal would make this test vacuous
        pytest.fail(f"label refused instead of reaching the write: {ei.value}")
    assert _md5(x) == before
    assert ply_io.read_decompose_ply(str(x))["xyz"].shape == (200, 3)
    assert _no_tmp(tmp_path) == []
    assert not (tmp_path / "metrics_label.json").exists()


# ---- (3) transmission in place ------------------------------------------------------
def test_transmission_in_place_failed_write_keeps_asset(tmp_path, monkeypatch):
    x = tmp_path / "asset.vply"
    ply_io.write_asset_ply(str(x), _asset(40))
    before = _md5(x)
    _failing_open(monkeypatch, [ply_io, trans_mod], "asset.vply", limit=500)
    monkeypatch.setattr(sys, "argv", ["transmission", "--in", str(x), "--out", str(x)])
    with pytest.raises(OSError, match="injected"):
        trans_mod.main()
    assert _md5(x) == before
    assert ply_io.read_asset_ply(str(x)).count == 40
    assert _no_tmp(tmp_path) == []


# ---- (4) export triple ---------------------------------------------------------------
def test_export_failure_at_metrics_keeps_whole_prior_set(tmp_path, monkeypatch):
    from precompute.core import sh_env
    dec = tmp_path / "decompose.ply"
    _write_decompose(dec, n=32)
    amb = np.random.default_rng(5).standard_normal((sh_env.N_SH, 3)) * 0.5
    env = tmp_path / "env_sh.json"
    env.write_text(json.dumps({"ambient_sh": amb.tolist()}))
    out_dir = tmp_path / "built"
    out_dir.mkdir()
    out = out_dir / "asset.vply"
    argv = ["export", "--from-decompose", str(dec), "--in", str(dec), "--out", str(out),
            "--env-sh", str(env), "--no-align"]
    monkeypatch.setattr(sys, "argv", argv)
    export_mod.main()                                       # a good prior set
    names = ["asset.vply", "asset_env_sh.json", "metrics_export.json"]
    before = {n: _md5(out_dir / n) for n in names}
    # second run (different content) fails at the metrics write
    _write_decompose(dec, n=32, seed=9)
    _failing_open(monkeypatch, [ply_io, export_mod], "metrics_export.json", limit=10)
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(OSError, match="injected"):
        export_mod.main()
    assert {n: _md5(out_dir / n) for n in names} == before
    assert _no_tmp(out_dir) == []


def test_neutral_export_failure_keeps_stale_sidecar(tmp_path, monkeypatch):
    """neutral export deletes the sidecar -- but only AFTER everything else is staged OK."""
    tb = tmp_path / "train_base.ply"
    a = _arrays(16)
    ply_io.write_standard_3dgs_ply(str(tb), a["xyz"], a["sh0"], np.zeros((16, 0, 3), np.float32),
                                   a["opacity"], a["scales"], a["quats"])
    out_dir = tmp_path / "built"
    out_dir.mkdir()
    out = out_dir / "asset.vply"
    monkeypatch.setattr(sys, "argv", ["export", "--in", str(tb), "--out", str(out)])
    export_mod.main()
    side = out_dir / "asset_env_sh.json"
    side.write_text('{"stale": true}')
    names = ["asset.vply", "asset_env_sh.json", "metrics_export.json"]
    before = {n: _md5(out_dir / n) for n in names}
    _failing_open(monkeypatch, [ply_io, export_mod], "metrics_export.json", limit=10)
    monkeypatch.setattr(sys, "argv", ["export", "--in", str(tb), "--out", str(out)])
    with pytest.raises(OSError, match="injected"):
        export_mod.main()
    assert {n: _md5(out_dir / n) for n in names} == before
    assert _no_tmp(out_dir) == []


# ---- (4b) decompose finalize triple ----------------------------------------------------
def test_decompose_publish_failure_keeps_prior_pair_and_metrics(tmp_path, monkeypatch):
    from precompute.stages import decompose as dec_mod
    a = _arrays(20)
    out, env_out = tmp_path / "decompose.ply", tmp_path / "env_sh.json"
    ok, refused = tmp_path / "metrics_decompose.json", tmp_path / "metrics_decompose_refused.json"
    out.write_bytes(b"PRIOR-PLY" * 50)
    env_out.write_text('{"prior": 1}')
    ok.write_text('{"prior": 2}')
    names = [out, env_out, ok]
    before = {p.name: _md5(p) for p in names}
    metrics = {"n_gaussians": 20, "albedo": {"nan": 0, "inf": 0, "min": 0.0, "max": 1.0},
               "rough": {"nan": 0, "inf": 0}, "normal_unit_err": 0.0, "albedo_std": 0.3}
    kw = dict(out=str(out), env_out=str(env_out), metrics=metrics, gate_psnr=30.0,
              psnr_finite=True, tb_psnr=30.0, min_psnr_drop=1.5, tb_metrics_path="x",
              xyz=a["xyz"], sh0=a["sh0"], opacity=a["opacity"], scales=a["scales"],
              quats=a["quats"], albedo=a["albedo"], normal=a["normal"], rough=a["rough"],
              env_json={"ambient_sh": [0.0]})
    _failing_open(monkeypatch, [ply_io, dec_mod], "metrics_decompose.json", limit=5)
    with pytest.raises(OSError, match="injected"):
        dec_mod.persist_metrics_and_finalize(
            metrics=metrics, metrics_ok_path=str(ok), metrics_refused_path=str(refused),
            finalize_kwargs=kw)
    assert {p.name: _md5(p) for p in names} == before
    assert _no_tmp(tmp_path) == []


# ---- (5) the real ulimit -f repro (A2-01) ---------------------------------------------
_CHILD = textwrap.dedent("""
    import resource, signal, sys
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)     # write() -> EFBIG instead of killing us
    resource.setrlimit(resource.RLIMIT_FSIZE, (int(sys.argv[2]), int(sys.argv[2])))
    sys.path.insert(0, sys.argv[1])
    sys.argv = sys.argv[3:]
    import runpy
    runpy.run_module(sys.argv[0], run_name="__main__")
""")


def _child(args, limit):
    return subprocess.run([sys.executable, "-I", "-c", _CHILD, str(REPO), str(limit), *args],
                          capture_output=True, text=True, timeout=300)


def test_real_rlimit_fsize_label_in_place_keeps_decompose(tmp_path):
    x = tmp_path / "decompose.vply"
    _write_decompose(x, n=4000)                       # ~ 270 KB
    size = x.stat().st_size
    before = _md5(x)
    r = _child(["precompute.stages.label", "--in", str(x), "--out", str(x), "--up-axis", "+y",
                "--ground-pct", "0.3"], limit=size // 3)
    assert r.returncode != 0 and ("File too large" in r.stderr or "Errno 27" in r.stderr), r.stderr
    assert _md5(x) == before
    assert ply_io.read_decompose_ply(str(x))["xyz"].shape == (4000, 3)
    assert _no_tmp(tmp_path) == []


def test_real_rlimit_fsize_transmission_in_place_keeps_asset(tmp_path):
    x = tmp_path / "asset.vply"
    ply_io.write_asset_ply(str(x), _asset(4000))
    size = x.stat().st_size
    before = _md5(x)
    r = _child(["precompute.stages.transmission", "--in", str(x), "--out", str(x)], limit=size // 3)
    assert r.returncode != 0 and ("File too large" in r.stderr or "Errno 27" in r.stderr), r.stderr
    assert _md5(x) == before
    assert ply_io.read_asset_ply(str(x)).count == 4000
    assert _no_tmp(tmp_path) == []
