"""run.py driver tests — fake subprocess.run, no GPU, no real stages."""
import os
import sys

import pytest

from precompute import run


class _Done:
    returncode = 0


@pytest.fixture
def driver(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, env=None, cwd=None):
        calls.append(list(cmd))
        return _Done()

    monkeypatch.setattr(run.subprocess, "run", fake_run)
    raw = tmp_path / "raw"
    (raw / "a1").mkdir(parents=True)
    monkeypatch.setattr(run, "RAW", str(raw))

    def go(*argv):
        monkeypatch.setattr(sys, "argv", ["run.py", *argv])
        with pytest.raises(SystemExit) as ei:
            run.main()
        return ei.value.code, calls

    go.raw = raw
    return go


def test_canonical_argv_unchanged(driver):
    code, calls = driver("--asset", "a1", "--stages", "train_base,export",
                         "--steps", "50", "--out-root", "OUT")
    assert code == 0
    raw = os.path.join(run.RAW, "a1")
    assert calls == [
        [sys.executable, "-m", "precompute.stages.train_base",
         "--sparse", os.path.join(raw, "colmap/dense/sparse_txt"),
         "--images", os.path.join(raw, "colmap/dense/images"),
         "--out", os.path.join("OUT", "a1", "train_base.ply"),
         "--gpu", "0", "--steps", "50"],
        [sys.executable, "-m", "precompute.stages.export",
         "--in", os.path.join("OUT", "a1", "train_base.ply"),
         "--out", os.path.join("OUT", "a1", "asset.vply")],
    ]


def test_out_of_order_stages_rejected(driver):
    code, calls = driver("--asset", "a1", "--stages", "transmission,export")
    assert isinstance(code, str) and "out of order" in code
    assert calls == []


def test_in_order_subset_ok(driver):
    code, calls = driver("--asset", "a1", "--stages", "export,transmission")
    assert code == 0 and len(calls) == 2


def test_all_assets_zero_found_exits_nonzero(driver):
    code, calls = driver("--all-assets", "--stages", "export")
    assert isinstance(code, str) and "no assets" in code
    assert calls == []


def test_all_assets_found_ok(driver):
    d = driver.raw / "a1" / "colmap/dense/sparse_txt"
    d.mkdir(parents=True)
    code, calls = driver("--all-assets", "--stages", "export")
    assert code == 0 and len(calls) == 1


def test_zero_steps_passed_through(driver):
    code, calls = driver("--asset", "a1", "--stages", "train_base", "--steps", "0")
    assert code == 0
    assert calls[0][-2:] == ["--steps", "0"]


def test_zero_fps_passed_through(driver):
    code, calls = driver("--asset", "a1", "--stages", "ingest", "--fps", "0")
    assert code == 0
    assert calls[0][-2:] == ["--fps", "0"]
