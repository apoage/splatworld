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
         "--out", os.path.join(os.path.abspath("OUT"), "a1", "train_base.ply"),
         "--gpu", "0", "--steps", "50"],
        [sys.executable, "-m", "precompute.stages.export",
         "--in", os.path.join(os.path.abspath("OUT"), "a1", "train_base.ply"),
         "--out", os.path.join(os.path.abspath("OUT"), "a1", "asset.vply")],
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


def test_duplicate_stage_rejected(driver):
    code, calls = driver("--asset", "a1", "--stages", "export,export")
    assert isinstance(code, str) and "listed twice" in code and "export" in code
    assert calls == []


@pytest.mark.parametrize("flag,stage", [("--steps", "train_base"), ("--fps", "ingest")])
@pytest.mark.parametrize("val", ["0", "-3"])
def test_nonpositive_steps_fps_rejected(driver, flag, stage, val):
    code, calls = driver("--asset", "a1", "--stages", stage, flag, val)
    assert isinstance(code, str) and flag in code and "must be > 0" in code
    assert calls == []


def test_positive_steps_fps_pass_through(driver):
    code, calls = driver("--asset", "a1", "--stages", "train_base", "--steps", "1")
    assert code == 0 and calls[0][-2:] == ["--steps", "1"]
    code, calls = driver("--asset", "a1", "--stages", "ingest", "--fps", "2")
    assert code == 0 and calls[-1][-2:] == ["--fps", "2"]


def test_all_assets_missing_raw_dir_clean_error(driver, monkeypatch, tmp_path):
    monkeypatch.setattr(run, "RAW", str(tmp_path / "nope"))
    code, calls = driver("--all-assets", "--stages", "export")
    assert isinstance(code, str) and "raw directory not found" in code
    assert calls == []


@pytest.mark.parametrize("bad", ["", "0,,1", "a"])
def test_bad_gpus_clean_error(driver, bad):
    d = driver.raw / "a1" / "colmap/dense/sparse_txt"
    d.mkdir(parents=True)
    code, calls = driver("--all-assets", "--stages", "export", "--gpus", bad)
    assert isinstance(code, str) and "--gpus" in code
    assert calls == []


# ---- A1-01: lone `export` must not clobber a decompose-built asset ----
def _built(tmp_path, decompose_mode, with_asset=True):
    import json
    d = tmp_path / "built" / "a1"
    d.mkdir(parents=True)
    if with_asset:
        (d / "asset.vply").write_bytes(b"x")
        if decompose_mode:  # export writes the sidecar ONLY in decompose mode
            (d / "asset_env_sh.json").write_text("{}")
        (d / "metrics_export.json").write_text(json.dumps({"decompose_mode": decompose_mode}))
    return tmp_path / "built"


def test_lone_export_refused_on_decompose_asset(driver, tmp_path):
    root = _built(tmp_path, True)
    code, calls = driver("--asset", "a1", "--stages", "export", "--out-root", str(root))
    assert isinstance(code, str) and "a1" in code and "--neutral" in code
    assert "decompose" in code
    assert calls == []


def test_lone_export_refused_also_with_transmission(driver, tmp_path):
    root = _built(tmp_path, True)
    code, calls = driver("--asset", "a1", "--stages", "export,transmission",
                         "--out-root", str(root))
    assert isinstance(code, str) and "--neutral" in code and calls == []


def test_all_assets_refused_before_any_subprocess(driver, tmp_path):
    (driver.raw / "a1" / "colmap/dense/sparse_txt").mkdir(parents=True)
    (driver.raw / "a0" / "colmap/dense/sparse_txt").mkdir(parents=True)  # a0: fresh
    root = _built(tmp_path, True)  # a1 relightable
    code, calls = driver("--all-assets", "--stages", "export", "--out-root", str(root))
    assert isinstance(code, str) and "a1" in code and calls == []


def test_neutral_flag_restores_argv(driver, tmp_path):
    root = _built(tmp_path, True)
    code, calls = driver("--asset", "a1", "--stages", "export", "--neutral",
                         "--out-root", str(root))
    b = os.path.join(str(root), "a1")
    assert code == 0
    assert calls == [[sys.executable, "-m", "precompute.stages.export",
                      "--in", os.path.join(b, "train_base.ply"),
                      "--out", os.path.join(b, "asset.vply")]]


def test_non_decompose_and_fresh_assets_unaffected(driver, tmp_path):
    root = _built(tmp_path, False)
    code, calls = driver("--asset", "a1", "--stages", "export", "--out-root", str(root))
    assert code == 0 and len(calls) == 1 and "--from-decompose" not in calls[0]
    fresh = tmp_path / "fresh"
    n = len(calls)
    code, calls = driver("--asset", "a1", "--stages", "export", "--out-root", str(fresh))
    assert code == 0 and len(calls) == n + 1 and "--from-decompose" not in calls[-1]


def test_decompose_in_run_not_refused(driver, tmp_path):
    root = _built(tmp_path, True)
    code, calls = driver("--asset", "a1", "--stages", "label,export", "--out-root", str(root))
    assert code == 0 and "--from-decompose" in calls[-1]


def test_unreadable_metrics_with_asset_fails_closed(driver, tmp_path):
    # T27: corrupt metrics + existing asset.vply -> cannot prove it is neutral -> refuse.
    root = _built(tmp_path, False)
    (root / "a1" / "metrics_export.json").write_text("{not json")
    code, calls = driver("--asset", "a1", "--stages", "export", "--out-root", str(root))
    assert isinstance(code, str) and "unreadable" in code and "--neutral" in code
    assert calls == []


def test_unreadable_metrics_without_asset_not_refused(driver, tmp_path):
    root = _built(tmp_path, False)
    (root / "a1" / "asset.vply").unlink()
    (root / "a1" / "metrics_export.json").write_text("{not json")
    code, calls = driver("--asset", "a1", "--stages", "export", "--out-root", str(root))
    assert code == 0 and len(calls) == 1


def test_env_sh_marker_alone_refuses(driver, tmp_path):
    root = _built(tmp_path, True)
    (root / "a1" / "metrics_export.json").unlink()
    code, calls = driver("--asset", "a1", "--stages", "export", "--out-root", str(root))
    assert isinstance(code, str) and "asset_env_sh.json" in code and "--neutral" in code
    assert calls == []


def test_metrics_decompose_without_asset_or_marker_not_refused(driver, tmp_path):
    root = _built(tmp_path, True)
    (root / "a1" / "asset.vply").unlink()
    (root / "a1" / "asset_env_sh.json").unlink()
    code, calls = driver("--asset", "a1", "--stages", "export", "--out-root", str(root))
    assert code == 0 and len(calls) == 1


def test_no_asset_message_does_not_claim_built_asset(driver, tmp_path):
    root = _built(tmp_path, True)
    (root / "a1" / "asset.vply").unlink()  # sidecar still present -> refuse
    code, calls = driver("--asset", "a1", "--stages", "export", "--out-root", str(root))
    assert isinstance(code, str) and "asset.vply is absent" in code
    assert "built asset is decompose-built" not in code


def test_all_assets_neutral_proceeds_on_decompose_asset(driver, tmp_path):
    (driver.raw / "a1" / "colmap/dense/sparse_txt").mkdir(parents=True)
    root = _built(tmp_path, True)
    code, calls = driver("--all-assets", "--stages", "export", "--neutral",
                         "--out-root", str(root))
    assert code == 0 and len(calls) == 1 and "--from-decompose" not in calls[0]


def test_all_assets_refusal_lists_every_offender(driver, tmp_path):
    import json
    for n in ("a1", "a2"):
        (driver.raw / n / "colmap/dense/sparse_txt").mkdir(parents=True)
    root = _built(tmp_path, True)
    d2 = root / "a2"
    d2.mkdir()
    (d2 / "asset.vply").write_bytes(b"x")
    (d2 / "metrics_export.json").write_text(json.dumps({"decompose_mode": True}))
    code, calls = driver("--all-assets", "--stages", "export", "--out-root", str(root))
    assert isinstance(code, str) and "[a1]" in code and "[a2]" in code and calls == []


def test_neutral_without_export_warns(driver, capsys):
    code, calls = driver("--asset", "a1", "--stages", "train_base", "--neutral")
    assert code == 0 and len(calls) == 1
    assert "--neutral has no effect" in capsys.readouterr().err


def test_neutral_with_export_no_warning(driver, capsys):
    code, calls = driver("--asset", "a1", "--stages", "export", "--neutral")
    assert "no effect" not in capsys.readouterr().err


def test_docstring_examples_are_not_refused_forms():
    doc = run.__doc__
    assert "--stages train_base,export --gpu 0" not in doc
    assert "--all-assets --stages export  " not in doc
