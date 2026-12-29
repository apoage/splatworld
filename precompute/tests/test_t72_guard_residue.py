"""T72: ply_io / export guard residue.

(1) T20b-F1/F2/F3: the quaternion guard must use the SAME precision as the normalisation
    (float32): a tiny/huge finite f32 quat (norm underflows to 0 / overflows to inf in f32)
    used to pass an f64-norm guard and then normalise to NaN/0. One shared helper
    (geometry_gate) serves the writer, vanilla_to_relight AND export.
(2) R78: read_decompose_ply refuses a non-uchar `label` (a float label used to wrap via
    .astype(uint8) and launder through export as a real label).
(3) T45e: AtomicPublish.__del__ has no dead Terminated handling; a single SIGTERM that lands
    in a finalizer is honoured exactly ONCE (resend + _pending backstop clear each other).
"""
import inspect
import json
import os
import subprocess
import sys
import textwrap
import warnings
from pathlib import Path

import numpy as np
import pytest

from precompute.core import geometry_gate, ply_io
from precompute.stages import export as export_mod
from precompute.tools import vanilla_to_relight as V2R

N = 8
_TINY = np.float32(1e-30)      # finite f32; squares underflow to 0 in f32 -> norm 0 -> NaN row
_HUGE = np.float32(1e30)       # finite f32; squares overflow to inf in f32 -> norm inf -> 0 row
_BADQ = {
    "tiny": [_TINY, _TINY, _TINY, _TINY],
    "huge": [_HUGE, _HUGE, _HUGE, _HUGE],
    "huge_single": [3.0e38, 0.0, 0.0, 0.0],        # sum of squares overflows f32 (norm inf)
    "denormal": [1e-42, 0.0, 0.0, 0.0],            # f32 subnormal: square flushes to 0
}


def _fields(quats=None, seed=0):
    rng = np.random.default_rng(seed)
    q = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1)) if quats is None else quats
    return dict(
        xyz=rng.standard_normal((N, 3)).astype(np.float32),
        sh0=rng.uniform(-1.0, 1.4, (N, 3)).astype(np.float32),
        shN=np.zeros((N, 0, 3), np.float32),
        opacity=rng.standard_normal(N).astype(np.float32),
        scales=(rng.standard_normal((N, 3)) * 0.3 - 2).astype(np.float32),
        quats=q)


def _raw_write(path, f):
    """Standard 3DGS PLY bypassing write_standard_3dgs_ply's guard (to craft bad inputs)."""
    names = ["x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
             "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
    a = np.empty(N, np.dtype([(n, "<f4") for n in names]))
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


def _bad_quats(kind):
    q = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1))
    q[3] = np.array(_BADQ[kind], np.float32)
    return q


# ---- (1a) the shared helper ----------------------------------------------------------
@pytest.mark.parametrize("kind", sorted(_BADQ))
def test_helper_rejects_quats_that_degenerate_in_f32(kind):
    probs = geometry_gate.quat_problems(_bad_quats(kind))
    assert probs and "rot: 1 " in probs[0] and "[3]" in probs[0], probs
    assert "float32" in probs[0], probs


def test_helper_f64_input_judged_after_the_f32_cast():
    """The writer/export cast to f32 BEFORE normalising, so an f64 quat is judged as its f32
    image: 1e-60 is a finite f64 but 0.0 in f32; 1e300 is inf in f32."""
    q = np.tile(np.array([1.0, 0, 0, 0], np.float64), (N, 1))
    q[1] = 1e-60
    assert geometry_gate.quat_problems(q), "f64 1e-60 casts to 0 in f32"
    q[1] = [1.0, 0, 0, 0]
    q[2] = 1e300
    assert geometry_gate.quat_problems(q), "f64 1e300 casts to inf in f32"


@pytest.mark.parametrize("scale", [1e-15, 1e-3, 1.0, 7.5, 1e15, 1e18])
def test_helper_accepts_valid_quats_of_any_sane_magnitude(scale):
    rng = np.random.default_rng(1)
    q = rng.standard_normal((N, 4)).astype(np.float32) * np.float32(scale)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert geometry_gate.quat_problems(q) == []


def test_helper_zero_row_message_unchanged():
    q = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1))
    q[7] = 0.0
    probs = geometry_gate.quat_problems(q)
    assert len(probs) == 1 and "zero-norm" in probs[0] and "[7]" in probs[0], probs


# ---- (1b) the writer ----------------------------------------------------------------
@pytest.mark.parametrize("kind", sorted(_BADQ))
def test_writer_refuses_quat_that_normalises_to_nan_or_zero_in_f32(tmp_path, kind):
    f = _fields(_bad_quats(kind))
    p = tmp_path / "o.ply"
    p.write_bytes(b"prior")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(ValueError, match=r"write_standard_3dgs_ply refused: rot: 1 .*float32.*\[3\]"):
            ply_io.write_standard_3dgs_ply(str(p), f["xyz"], f["sh0"], f["shN"], f["opacity"],
                                           f["scales"], f["quats"])
    assert p.read_bytes() == b"prior"


# ---- (1c) vanilla_to_relight ---------------------------------------------------------
@pytest.mark.parametrize("kind", ["tiny", "huge"])
def test_vanilla_to_relight_refuses_f32_degenerate_quat(tmp_path, monkeypatch, kind):
    inp, out = tmp_path / "van.ply", tmp_path / "van.vply"
    _raw_write(inp, _fields(_bad_quats(kind)))
    out.write_bytes(b"SENTINEL-prior-out")
    monkeypatch.setattr(sys, "argv", ["v2r", "--in", str(inp), "--out", str(out)])
    with pytest.raises(SystemExit, match=r"non-finite/degenerate geometry: rot: 1 .*float32.*\[3\]"):
        V2R.main()
    assert out.read_bytes() == b"SENTINEL-prior-out"


# ---- (1d) export (shares the gate: F3) ------------------------------------------------
def _export_refused(tmp_path, monkeypatch, inp, extra=()):
    out = tmp_path / "asset.ply"
    out.write_bytes(b"SENTINEL-do-not-clobber")
    monkeypatch.setattr(sys, "argv", ["export", "--in", str(inp), "--out", str(out), *extra])
    with pytest.raises(SystemExit) as ei:
        export_mod.main()
    assert ei.value.code not in (0, None)
    assert out.read_bytes() == b"SENTINEL-do-not-clobber"
    assert not (tmp_path / "metrics_export.json").exists()
    return json.loads((tmp_path / "metrics_export_refused.json").read_text())["refused_reason"]


@pytest.mark.parametrize("kind", ["tiny", "huge"])
def test_export_refuses_f32_degenerate_quat(tmp_path, monkeypatch, kind):
    inp = tmp_path / "train_base.ply"
    _raw_write(inp, _fields(_bad_quats(kind)))
    reason = _export_refused(tmp_path, monkeypatch, inp)
    assert "non-finite/degenerate geometry" in reason and "rot: 1 " in reason \
        and "float32" in reason and "[3]" in reason, reason


def test_export_really_uses_the_shared_geometry_gate(tmp_path, monkeypatch):
    """F3: geometry_gate's docstring says export shares it -- prove it (the name is bound in
    export and its verdict is what export refuses with)."""
    inp = tmp_path / "train_base.ply"
    _raw_write(inp, _fields())
    monkeypatch.setattr(export_mod, "finite_geometry_problems", lambda *a: ["SENTINEL-PROBLEM"])
    assert "SENTINEL-PROBLEM" in _export_refused(tmp_path, monkeypatch, inp)


def test_geometry_gate_docstring_names_real_consumers():
    """Every consumer the docstring claims must actually import the shared gate."""
    doc = geometry_gate.__doc__
    for claim, mod in (("export", export_mod), ("vanilla_to_relight", V2R), ("vanilla PLY writer", ply_io)):
        assert claim in doc
        src = inspect.getsource(mod)
        assert "geometry_gate import" in src, claim


# ---- R89 MINOR-3: write_decompose_ply guards its quaternions like the other writers -----
def _decompose_args(quats, label=None):
    rng = np.random.default_rng(5)
    return (rng.normal(size=(N, 3)), rng.normal(size=(N, 3)), np.zeros(N),
            np.log(np.full((N, 3), 0.1)), quats, np.full((N, 3), 0.5),
            np.tile([0.0, 1, 0], (N, 1)), np.full(N, 0.5)), dict(label=label)


@pytest.mark.parametrize("kind", sorted(_BADQ) + ["tiny_1e-23", "zero", "nan", "inf"])
@pytest.mark.parametrize("with_label", [False, True])
def test_write_decompose_ply_refuses_degenerate_quat(tmp_path, kind, with_label):
    if kind == "tiny_1e-23":
        q = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1))
        q[3] = [1e-23, 0, 0, 0]                  # R89's repro: used to write [inf, nan, nan, nan]
    elif kind in _BADQ:
        q = _bad_quats(kind)
    else:
        q = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1))
        q[3] = {"zero": [0, 0, 0, 0], "nan": [np.nan, 0, 0, 0], "inf": [np.inf, 0, 0, 0]}[kind]
    args, kw = _decompose_args(q, np.zeros(N, np.uint8) if with_label else None)
    p = tmp_path / "decompose.ply"
    p.write_bytes(b"prior")
    with warnings.catch_warnings():
        warnings.simplefilter("error")           # the unguarded divide warned (RuntimeWarning)
        with pytest.raises(ValueError, match=r"write_decompose_ply refused: rot: 1 .*\[3\]"):
            ply_io.write_decompose_ply(str(p), *args, **kw)
    assert p.read_bytes() == b"prior"
    assert [q.name for q in tmp_path.iterdir()] == ["decompose.ply"], "no tmp left behind"


def test_write_decompose_ply_valid_quats_still_written_normalised(tmp_path):
    rng = np.random.default_rng(6)
    q = (rng.standard_normal((N, 4)) * 3.7).astype(np.float32)
    args, kw = _decompose_args(q)
    p = tmp_path / "decompose.ply"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        ply_io.write_decompose_ply(str(p), *args, **kw)
    got = ply_io.read_decompose_ply(str(p))["rot"]
    assert np.isfinite(got).all() and np.allclose(np.linalg.norm(got, axis=1), 1.0, atol=1e-6)


def test_geometry_gate_degenerate_message_says_inf_nan_zero():
    """R89 NIT: [1e-23,0,0,0] normalises to [inf, nan, nan, nan], so the message says inf/NaN/0."""
    q = np.tile(np.array([1.0, 0, 0, 0], np.float32), (N, 1))
    q[3] = [1e-23, 0, 0, 0]
    probs = geometry_gate.quat_problems(q)
    assert len(probs) == 1 and "normalisation gives inf/NaN/0" in probs[0], probs


# ---- (2) R78: decompose label dtype ---------------------------------------------------
def _decompose_with_float_label(path, label_values, label_dtype="<f4"):
    """Decompose PLY whose `label` column has the PLY type for numpy dtype `label_dtype`."""
    names = (["x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity", "scale_0", "scale_1",
              "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"] + list(ply_io._DECOMPOSE_EXTRA))
    dt = np.dtype([(n, "<f4") for n in names] + [("label", label_dtype)])
    a = np.zeros(N, dt)
    a["rot_0"] = 1.0
    a["scale_0"] = a["scale_1"] = a["scale_2"] = np.log(0.1)
    a["nx"] = 1.0
    a["rough"] = 0.5
    a["label"] = label_values
    ply_type = {"<f4": "float", "<f8": "double", "<i2": "short", "<u2": "ushort",
                "<i4": "int", "<u4": "uint"}[np.dtype(label_dtype).str]
    hdr = ["ply", "format binary_little_endian 1.0", f"element vertex {N}"]
    hdr += [f"property float {n}" for n in names] + [f"property {ply_type} label", "end_header\n"]
    path.write_bytes("\n".join(hdr).encode() + a.tobytes())


@pytest.mark.parametrize("dtype_str", ["<f4", "<f8", "<i2", "<u2", "<i4", "<u4"])
def test_read_decompose_ply_refuses_float_label(tmp_path, dtype_str):
    """R89 MINOR-1: EVERY non-uchar label dtype is refused (a `== <f4`-only mutation of the
    check must go RED), not just float32."""
    p = tmp_path / "decompose.ply"
    _decompose_with_float_label(p, 300, dtype_str)             # .astype(uint8) -> 44: a "valid" label
    with pytest.raises(ValueError, match=rf"property 'label' has PLY dtype '{dtype_str}', expected uchar \(uint8\)"):
        ply_io.read_decompose_ply(str(p))


def test_read_decompose_ply_uchar_label_still_reads(tmp_path):
    rng = np.random.default_rng(4)
    lab = np.array([0, 1, 2, 3, 4, 2, 2, 1], np.uint8)
    p = tmp_path / "decompose.ply"
    ply_io.write_decompose_ply(str(p), rng.normal(size=(N, 3)), rng.normal(size=(N, 3)),
                               np.zeros(N), np.log(np.full((N, 3), 0.1)),
                               np.tile([1.0, 0, 0, 0], (N, 1)), np.full((N, 3), 0.5),
                               np.tile([0.0, 1, 0], (N, 1)), np.full(N, 0.5), label=lab)
    g = ply_io.read_decompose_ply(str(p))
    assert g["label"].dtype == np.uint8 and np.array_equal(g["label"], lab)


def test_export_from_decompose_does_not_launder_a_float_label(tmp_path, monkeypatch):
    dec = tmp_path / "decompose.ply"
    _decompose_with_float_label(dec, np.float32(2.0))          # a plausible-looking leaf as float
    out = tmp_path / "asset.ply"
    monkeypatch.setattr(sys, "argv", ["export", "--in", str(dec), "--out", str(out),
                                      "--from-decompose", str(dec)])
    with pytest.raises(ValueError, match="expected uchar"):
        export_mod.main()
    assert not out.exists()


# ---- (3) T45e: AtomicPublish.__del__ / SIGTERM exactly-once ---------------------------
def _run_child(code, tmp_path, timeout=60):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    try:
        return subprocess.run([sys.executable, "-c", textwrap.dedent(code), str(tmp_path)], env=env,
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:        # the CI-wrapper equivalent of `timeout 60` -> exit 124
        pytest.fail(f"child hung (>{timeout}s, exit 124 == RED). stderr={e.stderr!r}")


_PRELUDE = """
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
    n.pub._staged.append((d + "/ghost.tmp", d + "/ghost"))
honoured = []
"""


def test_single_sigterm_in_finalizer_is_honoured_once_resend_then_later_write(tmp_path):
    """Resend arrives (Terminated #1, caught by the program); the stale _pending flag must NOT
    raise a second Terminated at the next guarded write."""
    code = _PRELUDE + """
make_cyclic_publish(False)
gc.collect()
try:
    time.sleep(2)                                    # the re-sent SIGTERM lands here
except ply_io.Terminated:
    honoured.append("resend")
try:
    ply_io.atomic_write_bytes(d + "/later", b"later")   # acquire() must not see a stale _pending
except ply_io.Terminated:
    honoured.append("pending")
print("HONOURED", honoured, flush=True)
"""
    r = _run_child(code, tmp_path)
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    assert "HONOURED ['resend']" in r.stdout, (r.stdout, r.stderr)
    assert (tmp_path / "later").read_bytes() == b"later"


def test_single_sigterm_in_finalizer_is_honoured_once_pending_then_no_resend(tmp_path):
    """_pending is consumed at release() of the live hold; the delayed re-send must then be
    cancelled (it used to kill the process by default disposition: rc -15 = a 2nd honour)."""
    code = _PRELUDE + """
_orig_send = ply_io._sigterm_guard._send_sigterm_later
def _late_send():                                    # deterministic: resend lands AFTER release()
    time.sleep(0.4)
    _orig_send()
ply_io._sigterm_guard._send_sigterm_later = staticmethod(_late_send)
make_cyclic_publish(True)
try:
    with ply_io.atomic_open(d + "/live", "wb") as f:
        f.write(b"live")
        gc.collect()
except ply_io.Terminated:
    honoured.append("pending")
try:
    time.sleep(2)                                    # a not-cancelled resend lands here
except ply_io.Terminated:
    honoured.append("resend")
print("HONOURED", honoured, flush=True)
"""
    r = _run_child(code, tmp_path)
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    assert "HONOURED ['pending']" in r.stdout, (r.stdout, r.stderr)


def test_finalizer_has_no_dead_terminated_handling():
    """T45e: the handler defers (stack walk), so Terminated can never be raised inside
    __del__; the dead `except Terminated` / retry / `terminated` flag must be gone."""
    src = inspect.getsource(ply_io.AtomicPublish.__del__)
    code = "\n".join(ln for ln in src.splitlines() if not ln.strip().startswith("#"))
    assert "Terminated" not in code and "terminated" not in code, code
    assert "_attempt" not in code, code


# ---- R89 MINOR-2: the deferred re-send and release() race for ONE single-use token ---------
def test_release_racing_the_resend_thread_honours_one_sigterm_exactly_once(tmp_path):
    """Deterministic repro of R89's `4d`: the resend thread is parked right before os.kill()
    (i.e. AFTER its pending check) while release() runs. Whoever takes the single-use token
    honours the SIGTERM; the other must not: Terminated from release() XOR the process being
    killed by SIGTERM (rc -15). Both = a double honour (the old TOCTOU: rc -15 after a caught
    Terminated). A hang = RED (the child is watchdogged at 60 s)."""
    code = _PRELUDE + """
import threading
real_kill = os.kill
at_kill, go = threading.Event(), threading.Event()
def kill_hook(pid, sig):
    if threading.current_thread() is not threading.main_thread():   # the resend thread
        at_kill.set()
        go.wait(30)
    real_kill(pid, sig)
os.kill = kill_hook
make_cyclic_publish(True)
try:
    with ply_io.atomic_open(d + "/live", "wb") as f:
        f.write(b"live")
        gc.collect()                                  # SIGTERM deferred -> resend thread starts
        assert at_kill.wait(30), "resend thread never reached os.kill"
except ply_io.Terminated:
    honoured.append("release")
print("HONOURED", honoured, flush=True)
go.set()                                              # let the resend thread proceed
time.sleep(2)
print("SURVIVED", flush=True)
"""
    r = _run_child(code, tmp_path)
    assert "HONOURED [" in r.stdout, (r.returncode, r.stdout, r.stderr)
    n_release = r.stdout.split("HONOURED", 1)[1].splitlines()[0].count("release")
    killed = r.returncode == -15
    assert n_release + int(killed) == 1, \
        f"SIGTERM honoured {n_release + int(killed)}x (release={n_release}, killed={killed}): " \
        f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}"
    assert (tmp_path / "live").read_bytes() == b"live"
    assert not list(tmp_path.glob(".*.tmp")), "no tmp left behind"


def test_two_sigterms_within_the_resend_delay_are_honoured_once(tmp_path):
    """Two SIGTERMs deferred in the same finalizer (both within the 5 ms resend delay) coalesce:
    ONE resend, ONE Terminated. (A single bool pending + two resend threads honoured both.)"""
    code = _PRELUDE + """
import itertools, threading
deferred = []
_orig_redeliver = ply_io._sigterm_guard._redeliver
def _counting():
    deferred.append(1)
    _orig_redeliver()
ply_io._sigterm_guard._redeliver = staticmethod(_counting)
real_kill, counter = os.kill, itertools.count()
def kill_hook(pid, sig):
    if threading.current_thread() is not threading.main_thread():   # a resend thread
        time.sleep(0.2 + 0.6 * next(counter))         # stagger: no signal coalescing hides a 2nd resend
    real_kill(pid, sig)
os.kill = kill_hook
twice = []
def hooked2(p):
    if not twice:
        twice.append(1)
        real_kill(os.getpid(), signal.SIGTERM)        # both land inside the finalizer
        real_kill(os.getpid(), signal.SIGTERM)
    real(p)
ply_io._remove_quiet = hooked2
make_cyclic_publish(False)
gc.collect()
for _ in range(2):                                    # a 2nd resend would land in the 2nd window
    try:
        time.sleep(1.5)
    except ply_io.Terminated:
        honoured.append("resend")
print("DEFERRED", len(deferred), "HONOURED", honoured, flush=True)
"""
    r = _run_child(code, tmp_path)
    assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)
    assert "DEFERRED 2 HONOURED ['resend']" in r.stdout, (r.stdout, r.stderr)
