"""T18b: a refused ingest must stop downstream (A2-09 / A1-14). Fixtures under tmp_path only."""
import argparse
import json
import os
import subprocess
import sys
import textwrap

import pytest

from precompute import run
from precompute.stages import ingest
from precompute.tests.test_ingest_finalize import _model


GOOD_M = {"registered_frames": 5, "dense_images": 5, "mean_reproj_error_px": 0.64}


def _args():
    return argparse.Namespace(asset="a", fps=10, camera_model="OPENCV")


def _finalize(W, n_reg, errs, dense_n=None):
    os.makedirs(os.path.join(W, "images"), exist_ok=True)
    di = os.path.join(W, "dense", "images")
    os.makedirs(di, exist_ok=True)
    for i in range(n_reg if dense_n is None else dense_n):
        open(os.path.join(di, f"frame_{i:05d}.jpg"), "w").close()
    sp = _model(W, n_reg, errs) if not os.path.isdir(os.path.join(W, "dense", "sparse_txt")) \
        else os.path.join(W, "dense", "sparse_txt")
    ingest.finalize(W, sp, di, _args(), None, 0.0)


def _ws(root, name):
    d = root / name
    (d / "colmap/dense/sparse_txt").mkdir(parents=True)
    return d


@pytest.fixture
def driver(monkeypatch, tmp_path):
    calls = []

    class _D:
        returncode = 0

    monkeypatch.setattr(run.subprocess, "run", lambda cmd, env=None, cwd=None: calls.append(list(cmd)) or _D())
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr(run, "RAW", str(raw))

    def go(*argv):
        monkeypatch.setattr(sys, "argv", ["run.py", *argv, "--out-root", str(tmp_path / "out")])
        with pytest.raises(SystemExit) as ei:
            run.main()
        return ei.value.code

    go.raw, go.calls = raw, calls
    return go


# ---- ingest writes / clears the marker ----
def test_refused_ingest_writes_marker(tmp_path):
    W = str(tmp_path / "w")
    with pytest.raises(SystemExit, match="px budget"):
        _finalize(W, 3, [2.5, 2.5])
    m = json.load(open(os.path.join(W, ingest.REFUSAL_MARKER)))
    assert m["refused"] is True and "px budget" in m["reasons"][0]
    assert os.path.exists(os.path.join(W, "metrics_ingest.json"))
    assert not [f for f in os.listdir(W) if f.endswith(".tmp")]


def test_mismatch_and_zero_registered_write_marker(tmp_path):
    W = str(tmp_path / "w")
    with pytest.raises(SystemExit, match="dense/images count"):
        _finalize(W, 3, [0.5], dense_n=2)
    assert os.path.exists(os.path.join(W, ingest.REFUSAL_MARKER))


def test_successful_reingest_removes_marker(tmp_path):
    W = str(tmp_path / "w")
    ingest.write_refusal_marker(W if os.makedirs(W) is None else W, ["old"])
    _finalize(W, 3, [0.5])
    assert not os.path.exists(os.path.join(W, ingest.REFUSAL_MARKER))


def test_clean_ingest_writes_no_marker(tmp_path):
    W = str(tmp_path / "w")
    _finalize(W, 3, [0.5])
    assert not os.path.exists(os.path.join(W, ingest.REFUSAL_MARKER))
    assert ingest.refusal_reason(W) is None


# ---- run.py ----
def test_all_assets_skips_and_lists_refused(driver):
    good, bad = _ws(driver.raw, "good"), _ws(driver.raw, "bad")
    ingest.write_refusal_marker(str(bad), ["reproj 3px"])
    code = driver("--all-assets", "--stages", "train_base")
    assert code == 1
    trained = [c for c in driver.calls if "precompute.stages.train_base" in c]
    assert len(trained) == 1 and any("good" in a for a in trained[0])
    assert not any("bad" in a for c in driver.calls for a in c)


def test_all_assets_clean_unchanged(driver):
    _ws(driver.raw, "a1")
    assert driver("--all-assets", "--stages", "train_base") == 0
    assert len(driver.calls) == 1


def test_asset_refused_before_any_stage(driver):
    ingest.write_refusal_marker(str(_ws(driver.raw, "bad")), ["reproj 3px"])
    code = driver("--asset", "bad", "--stages", "train_base,export")
    assert isinstance(code, str) and "ingest_refused.json" in code and "reproj 3px" in code
    assert driver.calls == []


def test_asset_lone_ingest_allowed_on_refused(driver):
    ingest.write_refusal_marker(str(_ws(driver.raw, "bad")), ["x"])
    assert driver("--asset", "bad", "--stages", "ingest") == 0
    assert len(driver.calls) == 1


@pytest.mark.parametrize("content", ["{not json", "[]"])
def test_corrupt_metrics_fails_closed(driver, content):
    open(_ws(driver.raw, "bad") / "metrics_ingest.json", "w").write(content)
    code = driver("--asset", "bad", "--stages", "train_base")
    assert isinstance(code, str) and "unreadable/corrupt" in code and driver.calls == []
    assert driver("--all-assets", "--stages", "train_base") == 1 and driver.calls == []


def test_passed_false_metrics_refused(driver):
    open(_ws(driver.raw, "bad") / "metrics_ingest.json", "w").write(json.dumps(dict(GOOD_M, passed=False)))
    code = driver("--asset", "bad", "--stages", "train_base")
    assert isinstance(code, str) and "passed: false" in code and driver.calls == []


def test_clean_metrics_asset_unchanged(driver):
    open(_ws(driver.raw, "ok") / "metrics_ingest.json", "w").write(json.dumps(dict(GOOD_M, passed=True)))
    assert driver("--asset", "ok", "--stages", "train_base") == 0


# ---- train_base entry ----
def test_train_base_refuses_marker_at_entry(tmp_path):
    W = tmp_path / "w"
    (W / "colmap/dense/sparse_txt").mkdir(parents=True)
    ingest.write_refusal_marker(str(W), ["reproj 3px"])
    r = subprocess.run([sys.executable, "-m", "precompute.stages.train_base",
                        "--sparse", str(W / "colmap/dense/sparse_txt"),
                        "--images", str(W / "colmap/dense/images"),
                        "--out", str(tmp_path / "o.ply")],
                       cwd=run.REPO, capture_output=True, text=True)
    assert r.returncode != 0
    assert "ingest_refused.json" in r.stderr and "reproj 3px" in r.stderr


# ---- R52 rework: M-1 (metrics content re-judged), T-1..T-6, N-1 ----
def _put_metrics(ws, **kw):
    with open(os.path.join(str(ws), "metrics_ingest.json"), "w") as f:
        json.dump(dict(GOOD_M, **kw), f)


@pytest.mark.parametrize("kw,text", [
    (dict(mean_reproj_error_px=3.1), "px budget"),
    (dict(registered_frames=0, dense_images=0), "zero frames"),
    (dict(dense_images=4), "dense/images count"),
    (dict(mean_reproj_error_px=float("nan")), "not finite"),
    (dict(mean_reproj_error_px=float("inf")), "not finite"),
    (dict(mean_reproj_error_px="x"), "missing/non-numeric"),
    (dict(registered_frames=None), "missing/non-numeric"),
])
def test_legacy_failing_metrics_without_marker_refused(driver, kw, text):
    _put_metrics(_ws(driver.raw, "legacy"), **kw)
    code = driver("--asset", "legacy", "--stages", "train_base")
    assert isinstance(code, str) and text in code and driver.calls == []
    assert driver("--all-assets", "--stages", "train_base") == 1
    assert driver.calls == []


def test_metrics_missing_key_refused(driver):
    ws = _ws(driver.raw, "legacy")
    json.dump({"registered_frames": 5}, open(ws / "metrics_ingest.json", "w"))
    assert "missing/non-numeric" in driver("--asset", "legacy", "--stages", "train_base")


def test_good_legacy_metrics_not_refused(driver):
    _put_metrics(_ws(driver.raw, "ok"))
    assert driver("--asset", "ok", "--stages", "train_base") == 0


def test_finalize_and_refusal_reason_share_the_guards(tmp_path):
    for n, errs, dense in [(3, [2.5], None), (3, [0.5], 2), (0, [], None)]:
        W = str(tmp_path / f"w{n}{dense}")
        with pytest.raises(SystemExit):
            _finalize(W, n, errs, dense_n=dense)
        os.remove(os.path.join(W, ingest.REFUSAL_MARKER))   # judge by metrics content alone
        assert ingest.refusal_reason(W)


def test_crash_between_metrics_and_marker_is_refused(tmp_path):
    W = tmp_path / "w"
    code = textwrap.dedent("""
        import os, sys, argparse
        from precompute.stages import ingest
        from precompute.tests.test_ingest_refusal_marker import _model
        W = sys.argv[1]
        os.makedirs(W + "/images"); os.makedirs(W + "/dense/images")
        for i in range(3): open(f"{W}/dense/images/f{i}.jpg", "w").close()
        sp = _model(W, 3, [2.5, 2.5])
        ingest.write_refusal_marker = lambda *a, **k: os._exit(137)
        ingest.finalize(W, sp, W + "/dense/images",
                        argparse.Namespace(asset="a", fps=10, camera_model="OPENCV"), None, 0.0)
    """)
    r = subprocess.run([sys.executable, "-c", code, str(W)], cwd=run.REPO, capture_output=True, text=True)
    assert r.returncode == 137, r.stderr
    assert (W / "metrics_ingest.json").exists() and not (W / ingest.REFUSAL_MARKER).exists()
    assert "px budget" in ingest.refusal_reason(str(W))


def test_zero_registered_writes_marker(tmp_path):
    W = str(tmp_path / "w")
    with pytest.raises(SystemExit, match="zero frames"):
        _finalize(W, 0, [])
    assert os.path.exists(os.path.join(W, ingest.REFUSAL_MARKER))


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_nonfinite_reproj_writes_marker(tmp_path, bad):
    W = str(tmp_path / "w")
    with pytest.raises(SystemExit, match="not finite"):
        _finalize(W, 3, [bad])
    assert os.path.exists(os.path.join(W, ingest.REFUSAL_MARKER))


def test_ingest_in_stages_exempts_refused_workspace(driver):
    ingest.write_refusal_marker(str(_ws(driver.raw, "bad")), ["x"])
    assert driver("--asset", "bad", "--stages", "ingest,train_base") == 0
    assert len(driver.calls) == 2


def test_decompose_is_a_consumer(driver):
    ingest.write_refusal_marker(str(_ws(driver.raw, "bad")), ["reproj 3px"])
    code = driver("--asset", "bad", "--stages", "decompose")
    assert isinstance(code, str) and "ingest_refused.json" in code and driver.calls == []


def test_marker_write_is_atomic_tmp_replace(tmp_path, monkeypatch):
    W = str(tmp_path / "w")
    os.makedirs(W)
    seen = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (seen.append((a, b, os.path.exists(b))), real(a, b))[1])
    ingest.write_refusal_marker(W, ["r"])
    assert len(seen) == 1
    src, dst, dst_existed = seen[0]
    assert src != dst and src.endswith(".tmp") and dst.endswith(ingest.REFUSAL_MARKER) and not dst_existed


def test_marker_write_fsyncs_directory(tmp_path, monkeypatch):
    W = str(tmp_path / "w")
    os.makedirs(W)
    targets = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (targets.append(os.readlink(f"/proc/self/fd/{fd}")), real(fd))[1])
    ingest.write_refusal_marker(W, ["r"])
    assert W in targets


def test_unreadable_marker_refused(driver):
    (_ws(driver.raw, "bad") / ingest.REFUSAL_MARKER).mkdir()
    code = driver("--asset", "bad", "--stages", "train_base")
    assert isinstance(code, str) and "marker unreadable" in code and driver.calls == []


def test_refusal_survives_marker_write_oserror(tmp_path, monkeypatch, capsys):
    W = str(tmp_path / "w")
    monkeypatch.setattr(ingest, "write_refusal_marker",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("read-only fs")))
    with pytest.raises(SystemExit, match="px budget"):
        _finalize(W, 3, [2.5])
    assert "could not write ingest_refused.json" in capsys.readouterr().err


def test_train_base_checks_before_any_output_write(tmp_path):
    W = tmp_path / "w"
    (W / "colmap/dense/sparse_txt").mkdir(parents=True)
    ingest.write_refusal_marker(str(W), ["reproj 3px"])
    out = tmp_path / "newdir" / "o.ply"
    r = subprocess.run([sys.executable, "-m", "precompute.stages.train_base",
                        "--sparse", str(W / "colmap/dense/sparse_txt"),
                        "--images", str(W / "colmap/dense/images"), "--out", str(out)],
                       cwd=run.REPO, capture_output=True, text=True)
    assert r.returncode != 0 and "reproj 3px" in r.stderr
    assert not out.parent.exists()
