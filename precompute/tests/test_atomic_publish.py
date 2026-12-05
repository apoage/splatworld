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


# =====================================================================================
# T45b follow-ups (R42 F1/F3/F4/F5/F6)
# =====================================================================================
def _fail_second_replace(monkeypatch):
    real, calls = os.replace, []

    def fake(src, dst, *a, **kw):
        calls.append((os.path.basename(src), os.path.basename(dst)))
        if len(calls) == 2:
            raise OSError(errno.EIO, "replace failed (injected)")
        return real(src, dst, *a, **kw)

    monkeypatch.setattr(ply_io.os, "replace", fake)
    return calls


def test_second_replace_failure_cleans_tmps_skips_removals_pins_order(tmp_path, monkeypatch):
    a, b, c, stale = (tmp_path / n for n in ("a", "b", "c", "stale"))
    for p in (a, b, c):
        p.write_bytes(p.name.encode() + b"0")
    stale.write_bytes(b"S")
    calls = _fail_second_replace(monkeypatch)
    with pytest.raises(OSError, match="replace failed"):
        with ply_io.AtomicPublish() as pub:
            pub.stage_bytes(a, b"a1")
            pub.stage_with(b, lambda t: Path(t).write_bytes(b"b1"))
            pub.stage_bytes(c, b"c1")                   # metrics-style LAST
            pub.remove_on_commit(stale)
            pub.commit()
    # order pinned: staged order == replace order (kills reversed-order / metrics-first mutants)
    assert [d for _, d in calls] == ["a", "b"]
    assert a.read_bytes() == b"a1"                       # 1st replace landed (documented window)
    assert b.read_bytes() == b"b0" and c.read_bytes() == b"c0"
    assert stale.exists()                                # removals NOT performed
    assert _no_tmp(tmp_path) == []                       # remaining tmps cleaned


def test_removals_run_only_after_all_replaces(tmp_path, monkeypatch):
    a, stale = tmp_path / "a", tmp_path / "stale"
    stale.write_bytes(b"S")
    seen = []
    real = os.replace

    def spy(src, dst, *x, **k):
        seen.append(stale.exists())
        return real(src, dst, *x, **k)

    monkeypatch.setattr(ply_io.os, "replace", spy)
    with ply_io.AtomicPublish() as pub:
        pub.remove_on_commit(stale)
        pub.stage_bytes(a, b"a1")
        pub.commit()
    assert seen == [True] and not stale.exists()         # stale still present AT the replace


def test_export_second_replace_failure_keeps_stale_sidecar_and_staging_order(tmp_path, monkeypatch):
    tb = tmp_path / "train_base.ply"
    a = _arrays(16)
    ply_io.write_standard_3dgs_ply(str(tb), a["xyz"], a["sh0"], np.zeros((16, 0, 3), np.float32),
                                   a["opacity"], a["scales"], a["quats"])
    out_dir = tmp_path / "built"
    out_dir.mkdir()
    out = out_dir / "asset.vply"
    argv = ["export", "--in", str(tb), "--out", str(out)]
    monkeypatch.setattr(sys, "argv", argv)
    export_mod.main()
    side = out_dir / "asset_env_sh.json"
    side.write_text('{"stale": true}')
    refused = out_dir / "metrics_export_refused.json"
    refused.write_text("{}")
    names = ["asset_env_sh.json", "metrics_export_refused.json"]
    before = {n: _md5(out_dir / n) for n in names}
    calls = _fail_second_replace(monkeypatch)
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(OSError, match="replace failed"):
        export_mod.main()
    assert [d for _, d in calls] == ["asset.vply", "metrics_export.json"]   # asset first, metrics last
    assert {n: _md5(out_dir / n) for n in names} == before                  # removals not done
    assert _no_tmp(out_dir) == []


# ---- F1: gitignore + stale-tmp reaper + SIGTERM -----------------------------------------
def test_tmp_names_are_gitignored():
    r = subprocess.run(["git", "check-ignore", "-v", "assets/built/x/.asset.vply.123.ab12cd34.tmp",
                        "assets/built/x/..asset.vply.9.ab12cd34.tmp.9.ab12cd34.tmp"],
                       cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 0 and len(r.stdout.strip().splitlines()) == 2, r.stdout + r.stderr
    r = subprocess.run(["git", "check-ignore", "-q", "assets/built/x/asset.vply.keep"],
                       cwd=REPO, capture_output=True)
    assert r.returncode == 1                              # real names are not swallowed


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
    p.wait()
    return p.pid


def test_write_reaps_dead_pid_tmp_only(tmp_path):
    base = "asset.vply"
    dead = tmp_path / f".{base}.{_dead_pid()}.deadbeef.tmp"
    live = tmp_path / f".{base}.{os.getppid()}.deadbeef.tmp"     # parent: alive
    mine = tmp_path / f".{base}.{os.getpid()}.deadbeef.tmp"
    other = tmp_path / f".other.vply.{_dead_pid()}.deadbeef.tmp"  # other target
    odd = tmp_path / f".{base}.{_dead_pid()}.NOTHEX.tmp"          # not the exact pattern
    odd2 = tmp_path / f"{base}.{_dead_pid()}.deadbeef.tmp"        # no leading dot
    for p in (dead, live, mine, other, odd, odd2):
        p.write_bytes(b"x")
    ply_io.write_asset_ply(str(tmp_path / base), _asset(8))
    assert not dead.exists()
    assert all(p.exists() for p in (live, mine, other, odd, odd2))


def test_stage_reaps_dead_pid_tmp_of_each_staged_target(tmp_path):
    dead = tmp_path / f".metrics.json.{_dead_pid()}.0a0a0a0a.tmp"
    dead.write_bytes(b"x")
    with ply_io.AtomicPublish() as pub:
        pub.stage_bytes(tmp_path / "metrics.json", b"{}")
        pub.commit()
    assert not dead.exists()


_SLOW = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, sys.argv[1])
    from precompute.core import ply_io
    with ply_io.atomic_open(sys.argv[2]) as f:
        f.write(b"N" * 1000)
        f.flush()
        print("READY", flush=True)
        time.sleep(60)
""")


def test_sigterm_runs_cleanup_and_keeps_prior_target(tmp_path):
    import signal
    t = tmp_path / "x.vply"
    t.write_bytes(b"PRIOR" * 100)
    before = _md5(t)
    p = subprocess.Popen([sys.executable, "-I", "-c", _SLOW, str(REPO), str(t)],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "READY"
    assert any(n.endswith(".tmp") for n in os.listdir(tmp_path))
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=30)
    assert p.returncode != 0
    assert _no_tmp(tmp_path) == [] and _md5(t) == before


def test_sigterm_during_staged_publish_cleans_all_tmps(tmp_path):
    import signal
    script = textwrap.dedent("""
        import sys, time
        sys.path.insert(0, sys.argv[1])
        from precompute.core import ply_io
        with ply_io.AtomicPublish() as pub:
            pub.stage_bytes(sys.argv[2] + "/a", b"a")
            print("READY", flush=True)
            time.sleep(60)
    """)
    p = subprocess.Popen([sys.executable, "-I", "-c", script, str(REPO), str(tmp_path)],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "READY"
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=30)
    assert p.returncode != 0 and _no_tmp(tmp_path) == []


def _with_sigterm(handler):
    """Install `handler` for SIGTERM, return a restore() closure."""
    import signal
    prev = signal.signal(signal.SIGTERM, handler)
    return lambda: signal.signal(signal.SIGTERM, prev)


def test_sigterm_handler_restored_after_write(tmp_path):
    import signal
    restore = _with_sigterm(signal.SIG_DFL)          # order-independent: force the start state
    try:
        ply_io.atomic_write_bytes(tmp_path / "a", b"1")
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
    finally:
        restore()


def test_guard_installed_during_write_over_default(tmp_path):
    import signal
    restore = _with_sigterm(signal.SIG_DFL)
    seen = []
    try:
        with ply_io.atomic_open(tmp_path / "a") as f:
            seen.append(signal.getsignal(signal.SIGTERM))
            f.write(b"1")
        assert seen[0] not in (signal.SIG_DFL, signal.SIG_IGN) and callable(seen[0])
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
    finally:
        restore()


def test_caller_handler_preserved_during_and_after_write(tmp_path):
    import signal

    def mine(signum, frame):  # pragma: no cover
        pass

    restore = _with_sigterm(mine)
    seen = []
    try:
        with ply_io.atomic_open(tmp_path / "a") as f:
            seen.append(signal.getsignal(signal.SIGTERM))
            f.write(b"1")
        with ply_io.AtomicPublish() as pub:
            pub.stage_bytes(tmp_path / "b", b"2")
            seen.append(signal.getsignal(signal.SIGTERM))
            pub.commit()
        assert seen == [mine, mine]
        assert signal.getsignal(signal.SIGTERM) is mine
    finally:
        restore()


def test_sig_ign_preserved_during_and_after_write(tmp_path):
    import signal
    restore = _with_sigterm(signal.SIG_IGN)
    seen = []
    try:
        with ply_io.atomic_open(tmp_path / "a") as f:
            seen.append(signal.getsignal(signal.SIGTERM))
            f.write(b"1")
        assert seen == [signal.SIG_IGN]
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_IGN
    finally:
        restore()


def test_interleaved_main_and_worker_writes_do_not_leak_handler(tmp_path):
    import signal
    import threading
    restore = _with_sigterm(signal.SIG_DFL)
    try:
        main_staged, worker_staged, main_done = (threading.Event() for _ in range(3))
        errs = []

        def worker():
            try:
                main_staged.wait(10)
                pub = ply_io.AtomicPublish()
                pub.stage_bytes(tmp_path / "w", b"w")
                worker_staged.set()
                main_done.wait(10)
                pub.abort()
            except BaseException as e:  # pragma: no cover
                errs.append(e)

        t = threading.Thread(target=worker)
        t.start()
        pub = ply_io.AtomicPublish()
        pub.stage_bytes(tmp_path / "m", b"m")
        main_staged.set()
        worker_staged.wait(10)
        pub.abort()                      # main releases first, worker last
        main_done.set()
        t.join(10)
        assert not errs
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
        assert _no_tmp(tmp_path) == []
    finally:
        restore()


def test_dropped_publish_removes_its_tmps_and_never_touches_guard(tmp_path):
    """R48-01: __del__ only removes the publish's own tmps (with-only contract); the guard
    hold of a dropped publish is deliberately NOT released (a finalizer must never touch
    guard/lock/signal state)."""
    import gc
    import signal
    restore = _with_sigterm(signal.SIG_DFL)
    try:
        depth0, prev0 = ply_io._sigterm_guard._main_depth, ply_io._sigterm_guard._prev
        pub = ply_io.AtomicPublish()
        pub.stage_bytes(tmp_path / "x", b"x")
        depth1, prev1 = ply_io._sigterm_guard._main_depth, ply_io._sigterm_guard._prev
        assert depth1 == depth0 + 1
        del pub
        gc.collect()
        assert _no_tmp(tmp_path) == [] and not (tmp_path / "x").exists()
        assert (ply_io._sigterm_guard._main_depth, ply_io._sigterm_guard._prev) == (depth1, prev1)
        ply_io._sigterm_guard.release(True)          # rebalance the deliberate leak
    finally:
        restore()


def test_with_block_publish_restores_guard_on_exception(tmp_path):
    import signal
    restore = _with_sigterm(signal.SIG_DFL)
    try:
        with pytest.raises(RuntimeError):
            with ply_io.AtomicPublish() as pub:
                pub.stage_bytes(tmp_path / "x", b"x")
                raise RuntimeError("boom")
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
        assert _no_tmp(tmp_path) == []
    finally:
        restore()


def test_committed_publish_then_deleted_leaves_published_files_untouched(tmp_path):
    import gc
    pub = ply_io.AtomicPublish()
    pub.stage_bytes(tmp_path / "a", b"AAA")
    pub.stage_bytes(tmp_path / "b", b"BBB")
    pub.commit()
    before = {n: _md5(tmp_path / n) for n in ("a", "b")}
    del pub
    gc.collect()
    assert {n: _md5(tmp_path / n) for n in ("a", "b")} == before
    assert (tmp_path / "a").read_bytes() == b"AAA" and _no_tmp(tmp_path) == []


# ---- R48-01/02/03: finalizer vs guard (subprocess, hard timeout: a hang must FAIL, not stall) ----
def _run_child(code, tmp_path, timeout=10):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    try:
        return subprocess.run([sys.executable, "-c", textwrap.dedent(code), str(tmp_path)], env=env,
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        pytest.fail(f"child hung (>{timeout}s): deadlock. stderr={e.stderr!r}")


_HOOK_PRELUDE = """
import gc, sys, os, signal
from precompute.core import ply_io
d = sys.argv[1]
src, start = __import__("inspect").getsourcelines(ply_io._sigterm_guard.acquire.__func__)
LINE = start + [i for i, l in enumerate(src) if "cls._main_depth += 1" in l][0]
class Node:
    pass
n = Node(); n.me = n                                  # reference cycle: only cyclic GC frees it
n.pub = ply_io.AtomicPublish(); n.pub.stage_bytes(d + "/x", b"x")
n.pub_ref = n.pub
del n, Node
fired = []
def tracer(frame, event, arg):
    if frame.f_code.co_name == "acquire" and frame.f_code.co_filename == ply_io.__file__:
        def local(fr, ev, a):
            if ev == "line" and fr.f_lineno == LINE and not fired:
                fired.append(1)
                HOOK
            return local
        return local
    return None
"""


def test_gc_inside_guard_locked_region_does_not_deadlock(tmp_path):
    code = _HOOK_PRELUDE.replace("HOOK", "gc.collect()") + """
sys.settrace(tracer)
ply_io.atomic_write_bytes(d + "/y", b"y")
sys.settrace(None)
assert fired
print("DONE")
"""
    r = _run_child(code, tmp_path)
    assert r.returncode == 0 and "DONE" in r.stdout, r.stderr


def test_real_sigterm_plus_gc_inside_guard_locked_region_does_not_deadlock(tmp_path):
    code = _HOOK_PRELUDE.replace("HOOK", "sigterm_then_gc()") + """
def sigterm_then_gc():
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    os.kill(os.getpid(), signal.SIGTERM)              # pending, delivered after the gc
    gc.set_threshold(1)
    for _ in range(200):                              # allocations + loop back-edges: gc runs HERE
        x = [[]]
    gc.set_threshold(700)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})
sys.settrace(tracer)
try:
    ply_io.atomic_write_bytes(d + "/y", b"y")
except SystemExit as e:
    print("TERMINATED", e.code)
sys.settrace(None)
gc.set_threshold(700)
assert fired
print("DONE")
"""
    r = _run_child(code, tmp_path)
    assert r.returncode == 0 and "DONE" in r.stdout, r.stderr


def test_worker_thread_gc_of_main_thread_publish_leaves_guard_consistent(tmp_path):
    """R48-02: a worker's GC collecting a dropped main-thread publish must not orphan the
    guard (depth 0 / _prev None with the handler still installed)."""
    code = """
import gc, sys, signal, threading
from precompute.core import ply_io
d = sys.argv[1]
class Node: pass
n = Node(); n.me = n
n.pub = ply_io.AtomicPublish(); n.pub.stage_bytes(d + "/x", b"x")
del n
g = ply_io._sigterm_guard
before = (g._main_depth, g._prev is not None)
t = threading.Thread(target=gc.collect); t.start(); t.join()
after = (g._main_depth, g._prev is not None)
assert before == after == (1, True), (before, after)
g.release(True)                                       # main thread rebalances the misuse
assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
import os
assert [f for f in os.listdir(d) if f.endswith(".tmp")] == []
print("DONE")
"""
    r = _run_child(code, tmp_path)
    assert r.returncode == 0 and "DONE" in r.stdout, r.stderr


def test_sigterm_landing_inside_finalizer_is_not_swallowed(tmp_path):
    import signal
    """R48-03: SIGTERM delivered while __del__ runs (forced: the tmp removal itself sends it)
    must still terminate the process (143), not vanish into 'Exception ignored in __del__'."""
    code = """
import os, signal, sys
from precompute.core import ply_io
d = sys.argv[1]
real = ply_io._remove_quiet
def hooked(p):
    os.kill(os.getpid(), signal.SIGTERM)              # lands inside the finalizer
    real(p)
ply_io._remove_quiet = hooked
class Node: pass
print("READY", flush=True)
i = 0
while True:                                           # un-committed publishes, repeatedly dropped
    n = Node(); n.me = n
    n.pub = ply_io.AtomicPublish(); n.pub.stage_bytes(d + "/x%d" % (i % 4), b"x" * 4096)
    del n
    i += 1
"""
    r = _run_child_expect_exit(code, tmp_path)
    assert r in (143, -signal.SIGTERM), r             # 143 via Terminated, or killed by the signal


def _run_child_expect_exit(code, tmp_path, timeout=10):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    try:
        return subprocess.run([sys.executable, "-c", textwrap.dedent(code), str(tmp_path)], env=env,
                              capture_output=True, text=True, timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        pytest.fail("SIGTERM was swallowed: process kept running")


def test_tmp_regex_rejects_non_ascii_digit_pid(tmp_path):
    junk = tmp_path / ".x.vply.\uff11\uff12.deadbeef.tmp"      # fullwidth "12"
    junk.write_bytes(b"junk")
    assert ply_io._TMP_RE.match(junk.name) is None
    ply_io.atomic_write_bytes(tmp_path / "x.vply", b"ok")
    assert junk.read_bytes() == b"junk"


# ---- R46-01: reaper robustness ---------------------------------------------------------------
def test_reaper_survives_out_of_range_pid_tmp_names(tmp_path):
    junk = [".x.vply.4294967297.deadbeef.tmp", ".x.vply." + "9" * 20 + ".deadbeef.tmp"]
    for n in junk:
        (tmp_path / n).write_bytes(b"junk")
    ply_io.atomic_write_bytes(tmp_path / "x.vply", b"ok")
    assert (tmp_path / "x.vply").read_bytes() == b"ok"
    for n in junk:                                   # unknown liveness -> never touched
        assert (tmp_path / n).read_bytes() == b"junk"


def test_pid_dead_treats_overflow_and_value_errors_as_alive(monkeypatch):
    for exc in (OverflowError, ValueError):
        def boom(pid, sig, exc=exc):
            raise exc("x")
        monkeypatch.setattr(ply_io.os, "kill", boom)
        assert ply_io._pid_dead(12345) is False


def test_tmp_regex_bounds_pid_to_seven_digits():
    assert ply_io._TMP_RE.match(".x.vply.4194304.deadbeef.tmp")
    assert not ply_io._TMP_RE.match(".x.vply.12345678.deadbeef.tmp")
    assert not ply_io._TMP_RE.match(".x.vply." + "9" * 20 + ".deadbeef.tmp")


def test_reaper_treats_eperm_pid_as_alive(tmp_path, monkeypatch):
    pid = 1
    if os.geteuid() == 0:                            # root can signal pid 1: inject EPERM
        def eperm(p, sig):
            raise PermissionError(errno.EPERM, "injected")
        monkeypatch.setattr(ply_io.os, "kill", eperm)
    stale = tmp_path / f".x.vply.{pid}.deadbeef.tmp"
    stale.write_bytes(b"theirs")
    assert ply_io._pid_dead(pid) is False
    ply_io.atomic_write_bytes(tmp_path / "x.vply", b"ok")
    assert stale.read_bytes() == b"theirs"


def test_reaper_still_reaps_dead_pid(tmp_path):
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    stale = tmp_path / f".x.vply.{p.pid}.deadbeef.tmp"
    stale.write_bytes(b"old")
    ply_io.atomic_write_bytes(tmp_path / "x.vply", b"ok")
    assert not stale.exists()


def test_dir_fsync_error_swallowed(tmp_path, monkeypatch):
    real_fsync, real_open = os.fsync, os.open
    dir_fds = []

    def spy_open(path, flags, *a, **kw):
        fd = real_open(path, flags, *a, **kw)
        if os.path.abspath(os.fspath(path)) == str(tmp_path):
            dir_fds.append(fd)
        return fd

    def fsync(fd):
        if fd in dir_fds:
            raise OSError(errno.EIO, "dir fsync (injected)")
        return real_fsync(fd)

    monkeypatch.setattr(ply_io.os, "open", spy_open)
    monkeypatch.setattr(ply_io.os, "fsync", fsync)
    ply_io.atomic_write_bytes(tmp_path / "a", b"1")
    assert dir_fds and (tmp_path / "a").read_bytes() == b"1" and _no_tmp(tmp_path) == []


# ---- F5: one tmp per staged target, long basenames ----------------------------------------
def test_staged_writer_uses_single_tmp_and_single_fsync(tmp_path, monkeypatch):
    seen, fsyncs = [], []
    real_open, real_fsync = open, os.fsync

    def spy_open(path, mode="r", *a, **kw):
        if "w" in mode:
            seen.append(os.path.basename(os.fspath(path)))
        return real_open(path, mode, *a, **kw)

    monkeypatch.setattr(ply_io, "open", spy_open, raising=False)
    monkeypatch.setattr(ply_io.os, "fsync", lambda fd: (fsyncs.append(fd), real_fsync(fd))[1])
    with ply_io.AtomicPublish() as pub:
        pub.stage_with(tmp_path / "asset.vply", lambda t: ply_io.write_asset_ply(t, _asset(8)))
        pub.commit()
    assert len(seen) == 1 and seen[0].count(".tmp") == 1, seen      # no nested ..x.tmp.PID.tmp
    assert len(fsyncs) == 2, fsyncs                                 # ONE file fsync + one dir fsync
    assert ply_io.read_asset_ply(str(tmp_path / "asset.vply")).count == 8


def test_staged_writer_without_atomic_open_still_fsynced_and_published(tmp_path):
    with ply_io.AtomicPublish() as pub:
        pub.stage_with(tmp_path / "w", lambda t: Path(t).write_bytes(b"raw"))
        pub.commit()
    assert (tmp_path / "w").read_bytes() == b"raw" and _no_tmp(tmp_path) == []


def test_long_basename_staged_and_direct(tmp_path):
    name = "L" * 230 + ".vply"
    name = name[-230:]
    with ply_io.AtomicPublish() as pub:
        pub.stage_with(tmp_path / name, lambda t: ply_io.write_asset_ply(t, _asset(4)))
        pub.commit()
    assert ply_io.read_asset_ply(str(tmp_path / name)).count == 4
    ply_io.write_asset_ply(str(tmp_path / name), _asset(5))
    assert ply_io.read_asset_ply(str(tmp_path / name)).count == 5
    assert _no_tmp(tmp_path) == []


def test_staged_failure_after_stage_leaves_no_tmp(tmp_path, monkeypatch):
    _failing_open(monkeypatch, [ply_io], "x.vply", limit=200)
    with pytest.raises(OSError, match="injected"):
        with ply_io.AtomicPublish() as pub:
            pub.stage_with(tmp_path / "x.vply", lambda t: ply_io.write_asset_ply(t, _asset(30)))
    assert _no_tmp(tmp_path) == [] and not (tmp_path / "x.vply").exists()


# ---- F6: export _refuse is atomic -------------------------------------------------------------
def test_export_refuse_write_is_atomic(tmp_path, monkeypatch):
    refused = tmp_path / "metrics_export_refused.json"
    refused.write_text('{"prior": true}')
    before = _md5(refused)
    _failing_open(monkeypatch, [ply_io, export_mod], "metrics_export_refused.json", limit=5)
    with pytest.raises(OSError, match="injected"):
        export_mod._refuse(str(tmp_path / "asset.vply"), "why")
    assert _md5(refused) == before and _no_tmp(tmp_path) == []


def test_export_refuse_writes_same_bytes_as_before(tmp_path):
    with pytest.raises(SystemExit, match="FATAL: why"):
        export_mod._refuse(str(tmp_path / "asset.vply"), "why")
    exp = json.dumps({"stage": "export", "refused": True, "refused_reason": "why"}, indent=2)
    assert (tmp_path / "metrics_export_refused.json").read_text() == exp


# ---- F3: directory fsync after replace (best-effort; durability itself is untestable) -------
def test_dir_fsync_attempted_and_errors_ignored(tmp_path, monkeypatch):
    real_open_dir = os.open
    opened = []

    def spy(path, flags, *a, **kw):
        if os.path.abspath(os.fspath(path)) == str(tmp_path):
            opened.append(flags)
            raise OSError(errno.EINVAL, "fs refuses dir open (injected)")
        return real_open_dir(path, flags, *a, **kw)

    monkeypatch.setattr(ply_io.os, "open", spy)
    ply_io.atomic_write_bytes(tmp_path / "a", b"1")
    assert opened and (tmp_path / "a").read_bytes() == b"1"


# ---- T45d / R51-01..03: a SIGTERM that lands inside AtomicPublish.__del__ must never be lost ----
_TERMS = (143, -15)          # Terminated -> SystemExit 143, or killed by the default disposition


def _drop_hook_prelude(committed: bool) -> str:
    return """
import gc, os, signal, sys, time
from precompute.core import ply_io
d = sys.argv[1]
real = ply_io._remove_quiet
sent = []
def hooked(p):
    if not sent:
        sent.append(1)
        os.kill(os.getpid(), signal.SIGTERM)          # lands inside the finalizer
    real(p)
ply_io._remove_quiet = hooked
class Node: pass
def make_cyclic_publish(commit):
    n = Node(); n.me = n
    n.pub = ply_io.AtomicPublish(); n.pub.stage_bytes(d + "/x", b"x")
    if commit:
        n.pub.commit()
    # a committed publish keeps its (now removed) tmp name so __del__ still calls _remove_quiet
    n.pub._staged.append((d + "/ghost.tmp", d + "/ghost"))
"""


def test_sigterm_in_finalizer_without_further_write_still_terminates(tmp_path):
    """R51-01(a): pending SIGTERM + no later write: used to exit rc 0 after running on."""
    code = _drop_hook_prelude(False) + """
make_cyclic_publish(False)
gc.collect()
time.sleep(2)
print("SURVIVED", flush=True)
"""
    r = _run_child(code, tmp_path)
    assert r.returncode in _TERMS and "SURVIVED" not in r.stdout, (r.returncode, r.stdout, r.stderr)


def test_sigterm_in_finalizer_inside_live_write_aborts_it(tmp_path):
    """R51-01(b): CORRECT usage. A committed publish is GC'd inside a live `with atomic_open`
    and SIGTERM lands in its __del__: the live write must abort (143), not commit + rc 0."""
    code = _drop_hook_prelude(True) + """
make_cyclic_publish(True)
with ply_io.atomic_open(d + "/live", "wb") as f:
    f.write(b"live")
    gc.collect()
    time.sleep(1)
print("SURVIVED", flush=True)
"""
    r = _run_child(code, tmp_path)
    assert r.returncode in _TERMS and "SURVIVED" not in r.stdout, (r.returncode, r.stdout, r.stderr)
    assert not (tmp_path / "live").exists() and _no_tmp(tmp_path) == []


def test_sigterm_at_every_line_of_finalizer_is_not_swallowed(tmp_path):
    """R51-01(d): deliver SIGTERM at the k-th line event inside __del__ (and its callees in
    ply_io), for every k: none may be swallowed ('Exception ignored in __del__', rc 0)."""
    code = """
import gc, os, signal, sys, time
from precompute.core import ply_io
d = sys.argv[2] if len(sys.argv) > 2 else None
K = int(os.environ["K"])
count = [0]
def tracer(frame, event, arg):
    if frame.f_code.co_filename == ply_io.__file__ and frame.f_code.co_name == "__del__" \\
            and frame.f_locals.get("self").__class__ is ply_io.AtomicPublish:
        def local(fr, ev, a):
            if ev == "line":
                count[0] += 1
                if count[0] == K:
                    print("HIT", flush=True)
                    os.kill(os.getpid(), signal.SIGTERM)
            return local
        return local
    return None
class Node: pass
n = Node(); n.me = n
n.pub = ply_io.AtomicPublish(); n.pub.stage_bytes(sys.argv[1] + "/x", b"x")
del n
sys.settrace(tracer)
gc.collect()
sys.settrace(None)
time.sleep(1)
print("SURVIVED", flush=True)
"""
    env_base = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    hits = 0
    for k in range(1, 40):
        try:
            r = subprocess.run([sys.executable, "-c", textwrap.dedent(code), str(tmp_path)],
                               env=dict(env_base, K=str(k)), capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired:
            pytest.fail(f"k={k}: child hung")
        if "HIT" not in r.stdout:
            break
        hits += 1
        assert r.returncode in _TERMS and "SURVIVED" not in r.stdout, (k, r.returncode, r.stderr)
    assert hits >= 3, hits


def test_stale_pending_sigterm_still_terminates_cleanly_at_a_later_write(tmp_path):
    code = _drop_hook_prelude(False) + """
make_cyclic_publish(False)
gc.collect()
ply_io.atomic_write_bytes(d + "/later", b"later")
print("SURVIVED", flush=True)
"""
    r = _run_child(code, tmp_path)
    assert r.returncode in _TERMS and "SURVIVED" not in r.stdout, (r.returncode, r.stderr)
    assert _no_tmp(tmp_path) == []


def test_orphaned_publish_does_not_leak_depth_or_handler_after_next_write(tmp_path):
    """R51-02: the guard hold of a dropped, un-committed publish is reclaimed by the next
    main-thread acquire/release (state consistent: depth 0, handler back to SIG_DFL)."""
    code = """
import gc, signal, sys
from precompute.core import ply_io
d = sys.argv[1]
g = ply_io._sigterm_guard
class Node: pass
n = Node(); n.me = n
n.pub = ply_io.AtomicPublish(); n.pub.stage_bytes(d + "/x", b"x")
del n
gc.collect()
assert g._main_depth == 1                              # __del__ itself touches nothing
ply_io.atomic_write_bytes(d + "/y", b"y")
assert g._main_depth == 0 and g._prev is None, (g._main_depth, g._prev)
assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
ply_io.atomic_write_bytes(d + "/z", b"z")              # and stays balanced
assert g._main_depth == 0 and signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
print("DONE")
"""
    r = _run_child(code, tmp_path)
    assert r.returncode == 0 and "DONE" in r.stdout, (r.stdout, r.stderr)
    assert _no_tmp(tmp_path) == []


def test_release_backstop_honours_pending_flag_without_the_resend(tmp_path):
    """T45d: even if the re-sent signal never arrives, the pending flag set in the finalizer is
    consumed by release() of the live hold (main thread) -> 143, never rc 0."""
    code = _drop_hook_prelude(True) + """
ply_io._sigterm_guard._send_sigterm_later = staticmethod(lambda: None)   # resend neutralised
make_cyclic_publish(True)
with ply_io.atomic_open(d + "/live", "wb") as f:
    f.write(b"live")
    gc.collect()
print("SURVIVED", flush=True)
"""
    r = _run_child(code, tmp_path)
    assert r.returncode in _TERMS and "SURVIVED" not in r.stdout, (r.returncode, r.stdout, r.stderr)
    assert _no_tmp(tmp_path) == []
