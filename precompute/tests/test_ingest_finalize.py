"""ingest.finalize fail-closed gates (AUDIT-A1 A1-08): each gate has a RED case with the
real FATAL text + metrics_ingest.json behaviour (written BEFORE the guards, so it exists
even on refusal), plus a passing control and the warning-only low_registration case."""
import argparse
import json
import os
import time

import pytest

from precompute.stages import ingest


def _model(root, n_reg, errs):
    """Fake COLMAP TXT model: n_reg images (2 lines each), one point per entry of errs."""
    d = os.path.join(root, "dense", "sparse_txt")
    os.makedirs(d)
    open(os.path.join(d, "cameras.txt"), "w").write(
        "# cameras\n1 PINHOLE 64 64 50 50 32 32\n")
    with open(os.path.join(d, "images.txt"), "w") as f:
        f.write("# images\n")
        for i in range(n_reg):
            f.write(f"{i+1} 1 0 0 0 0 0 0 1 frame_{i:05d}.jpg\n1.0 2.0 -1\n")
    with open(os.path.join(d, "points3D.txt"), "w") as f:
        f.write("# points\n")
        for i, e in enumerate(errs):
            f.write(f"{i+1} 0 0 {i} 10 10 10 {e} 1 0 2 1\n")
    return d


def _run(tmp_path, n_reg, errs, dense_n, raw_n=0):
    W = str(tmp_path)
    st = _model(W, n_reg, errs)
    di = os.path.join(W, "dense", "images")
    os.makedirs(di)
    for i in range(dense_n):
        open(os.path.join(di, f"frame_{i:05d}.jpg"), "w").close()
    if raw_n:
        os.makedirs(os.path.join(W, "images"))
        for i in range(raw_n):
            open(os.path.join(W, "images", f"frame_{i:05d}.jpg"), "w").close()
    args = argparse.Namespace(asset="t", fps=10, camera_model="PINHOLE")
    return W, lambda: ingest.finalize(W, st, di, args, None, time.time())


def _metrics(W):
    return json.load(open(os.path.join(W, "metrics_ingest.json")))


def test_control_passes(tmp_path, capsys):
    W, go = _run(tmp_path, 3, ["0.5", "0.7"], 3)
    go()
    m = _metrics(W)
    assert m["registered_frames"] == 3 and m["dense_images"] == 3
    assert m["mean_reproj_error_px"] == 0.6 and m["low_registration"] is False
    assert "DONE" in capsys.readouterr().out


def test_zero_registered_fails(tmp_path):
    W, go = _run(tmp_path, 0, ["0.5"], 0)
    with pytest.raises(SystemExit, match=r"FAIL: COLMAP registered zero frames"):
        go()
    assert _metrics(W)["registered_frames"] == 0


def test_dense_count_mismatch_fails(tmp_path):
    W, go = _run(tmp_path, 3, ["0.5"], 2)
    with pytest.raises(SystemExit, match=r"dense/images count 2 != registered 3"):
        go()
    assert _metrics(W)["dense_images"] == 2


@pytest.mark.parametrize("bad", ["nan", "inf"])
def test_nonfinite_reproj_fails(tmp_path, bad):
    W, go = _run(tmp_path, 2, ["0.5", bad], 2)
    with pytest.raises(SystemExit, match=r"mean reprojection error is not finite"):
        go()
    assert os.path.exists(os.path.join(W, "metrics_ingest.json"))


def test_reproj_budget_fails_at_boundary(tmp_path):
    W, go = _run(tmp_path, 2, ["2.0", "2.0"], 2)
    with pytest.raises(SystemExit, match=r"mean reproj error 2\.0 px >= 2\.0 px budget"):
        go()
    assert _metrics(W)["mean_reproj_error_px"] == 2.0


def test_reproj_just_under_budget_passes(tmp_path):
    W, go = _run(tmp_path, 2, ["1.99", "1.99"], 2)
    go()


def test_low_registration_is_warning_only(tmp_path, capsys):
    W, go = _run(tmp_path, 1, ["0.5"], 1, raw_n=4)
    go()  # 1/4 registered: warning, no exit
    out = capsys.readouterr().out
    assert _metrics(W)["low_registration"] is True
    assert "WARNING: < 50% frames registered" in out and "DONE" in out
