"""T46 (A2-03): NaN/Inf/bool must not be able to disable a decompose gate.

Conventions (unchanged): enforce_* raise SystemExit(str) which persist_metrics_and_finalize
turns into rc 3 (GATE_REFUSED_EXIT) + metrics_decompose_refused.json; the baseline reader
raises SystemExit(str) (rc 1) early in main(); argparse rejects bad flags with rc 2."""
import json
import math
import os
import sys

import numpy as np
import pytest

from precompute.stages import decompose as D

NAN, INF = float("nan"), float("inf")


# ---- enforce_rerender_budget -------------------------------------------------
def test_budget_nan_drop_refuses():
    # the exact A2-03 probe: 5 dB vs a 25 dB baseline with a NaN drop used to PASS
    with pytest.raises(SystemExit, match="--min-psnr-drop"):
        D.enforce_rerender_budget(5.0, True, 25.0, NAN)


@pytest.mark.parametrize("bad", [NAN, INF, True, "25"])
def test_budget_bad_baseline_refuses(bad):
    with pytest.raises(SystemExit, match="baseline PSNR"):
        D.enforce_rerender_budget(5.0, True, bad, 1.5)


def test_budget_nan_psnr_with_finite_flag_refuses():
    # computed-NaN psnr while the caller's psnr_finite flag says True
    with pytest.raises(SystemExit, match="not finite"):
        D.enforce_rerender_budget(NAN, True, 25.0, 1.5)


@pytest.mark.parametrize("bad", [True, False, INF, -INF, "1"])
def test_budget_bad_drop_refuses(bad):
    # S1: bool min_psnr_drop (True == 1.0 dB) must refuse, not act as a number
    with pytest.raises(SystemExit, match="--min-psnr-drop"):
        D.enforce_rerender_budget(30.0, True, 25.0, bad)


def test_budget_huge_int_refuses_cleanly():
    # F5: math.isfinite(10**400) raises OverflowError -> must be SystemExit(str)
    with pytest.raises(SystemExit, match="baseline PSNR"):
        D.enforce_rerender_budget(5.0, True, 10**400, 1.5)
    with pytest.raises(SystemExit, match="--min-psnr-drop"):
        D.enforce_rerender_budget(5.0, True, 25.0, 10**400)
    with pytest.raises(SystemExit, match="not finite"):
        D.enforce_rerender_budget(10**400, True, 25.0, 1.5)


def test_baseline_psnr_huge_int_is_clean_systemexit(tmp_path):
    p = tmp_path / "m.json"
    p.write_text('{"n_gaussians": 10, "psnr_heldout_db": 1' + "0" * 400 + '}')
    with pytest.raises(SystemExit, match="psnr_heldout_db") as ei:
        D.read_verified_baseline_psnr(str(p), 10)
    assert isinstance(ei.value.code, str)


def test_budget_ok_returns_none_when_non_finite():
    # F4: code agrees with the docstring ("None when ... non-finite")
    assert D.budget_ok(NAN, True, 25.0, 1.5) is None
    assert D.budget_ok(INF, True, 25.0, 1.5) is None
    assert D.budget_ok(24.0, True, NAN, 1.5) is None
    assert D.budget_ok(24.0, True, 25.0, NAN) is None
    assert D.budget_ok(24.0, False, 25.0, 1.5) is None
    assert D.budget_ok(24.0, True, 25.0, None) is None
    assert D.budget_ok(24.0, True, None, 1.5) is None
    assert D.budget_ok(24.0, True, 25.0, 1.5) is True
    assert D.budget_ok(23.0, True, 25.0, 1.5) is False


def test_budget_valid_still_passes_and_fails_as_before():
    D.enforce_rerender_budget(24.0, True, 25.0, 1.5)
    D.enforce_rerender_budget(1.0, True, 25.0, None)
    with pytest.raises(SystemExit, match="budget"):
        D.enforce_rerender_budget(5.0, True, 25.0, 1.5)


# ---- baseline psnr_heldout_db read ------------------------------------------
@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity", "true", '"25"', "[1]"])
def test_baseline_psnr_bad_value_refuses(tmp_path, raw):
    p = tmp_path / "metrics_train_base.json"
    p.write_text('{"n_gaussians": 10, "psnr_heldout_db": %s}' % raw)
    with pytest.raises(SystemExit, match="psnr_heldout_db") as ei:
        D.read_verified_baseline_psnr(str(p), 10)
    assert isinstance(ei.value.code, str)          # rc 1 convention, same as the n_gaussians guard


def test_baseline_psnr_valid_and_absent_unchanged(tmp_path):
    p = tmp_path / "m.json"
    p.write_text('{"n_gaussians": 10, "psnr_heldout_db": 27.5}')
    assert D.read_verified_baseline_psnr(str(p), 10) == 27.5
    p.write_text('{"n_gaussians": 10}')
    assert D.read_verified_baseline_psnr(str(p), 10) is None      # enforce_rerender_budget decides


# ---- enforce_sign_consistency ------------------------------------------------
def _block(*, frac=0.02, deg=0.001, cov=0.99, max_opp=0.05, max_deg=0.005, min_cov=0.9):
    return {"normal_sign": {
        "opposition_8nn": {"frac_opposed": frac},
        "opposition_domain": {"scale": "adaptive", "coverage_frac": cov, "frac_opposed": frac},
        "degenerate_mean_frac": deg, "min_domain_neighbors": 4.0,
        "min_domain_coverage_frac": min_cov,
        "max_opposition": max_opp, "max_degenerate_mean": max_deg}}


def test_sign_valid_still_passes():
    D.enforce_sign_consistency(_block())


@pytest.mark.parametrize("kw,match", [
    (dict(frac=NAN), "sign-opposition"),
    (dict(cov=NAN), "coverage"),
    (dict(deg=NAN), "degenerate"),
    (dict(max_opp=NAN), "max-sign-opposition"),
    (dict(max_deg=NAN), "max-degenerate-mean"),
    (dict(min_cov=NAN), "coverage"),
    (dict(frac=INF), "sign-opposition"),
    (dict(max_opp=True), "max-sign-opposition"),       # S3: bool refused
    (dict(max_deg=True), "max-degenerate-mean"),
    (dict(max_opp=INF), "max-sign-opposition"),        # S4: +/-inf refused
    (dict(max_opp=-INF), "max-sign-opposition"),
    (dict(max_deg=INF), "max-degenerate-mean"),
    (dict(cov=INF), "coverage"),
    (dict(min_cov=INF), "coverage"),
    (dict(max_opp=10**400), "max-sign-opposition"),    # F5: huge int, no OverflowError
])
def test_sign_non_finite_refuses(kw, match):
    with pytest.raises(SystemExit, match=match):
        D.enforce_sign_consistency(_block(**kw))


def test_sign_radius_mode_nan_refuses():
    b = _block()
    b["normal_sign"]["opposition_domain"] = {
        "scale": "radius", "radius": 0.1, "n_query_with_neighbors": 5,
        "mean_neighbors": NAN, "frac_opposed": 0.0}
    with pytest.raises(SystemExit, match="mean_neighbors"):
        D.enforce_sign_consistency(b)


@pytest.mark.parametrize("kw,match", [
    (dict(min_nb=NAN), "min_domain_neighbors"),        # F1
    (dict(min_nb=INF), "min_domain_neighbors"),
    (dict(min_nb=True), "min_domain_neighbors"),
    (dict(n_qwn=NAN), "n_query_with_neighbors"),       # S2
    (dict(n_qwn=INF), "n_query_with_neighbors"),
])
def test_sign_radius_mode_other_non_finite_refuses(kw, match):
    b = _block()
    b["normal_sign"]["min_domain_neighbors"] = kw.get("min_nb", 4.0)
    b["normal_sign"]["opposition_domain"] = {
        "scale": "radius", "radius": 0.1, "n_query_with_neighbors": kw.get("n_qwn", 5),
        "mean_neighbors": 6.0, "frac_opposed": 0.0}
    with pytest.raises(SystemExit, match=match):
        D.enforce_sign_consistency(b)


def test_sign_radius_mode_valid_unchanged():
    b = _block()
    b["normal_sign"]["opposition_domain"] = {
        "scale": "radius", "radius": 0.1, "n_query_with_neighbors": 5,
        "mean_neighbors": 6.0, "frac_opposed": 0.0}
    D.enforce_sign_consistency(b)
    b["normal_sign"]["min_domain_neighbors"] = 8.0       # mean 6 < 8 -> undersampled
    with pytest.raises(SystemExit, match="measured too"):
        D.enforce_sign_consistency(b)


# ---- CLI flags ----------------------------------------------------------------
FLAGS = ["--min-psnr-drop", "--max-sign-opposition", "--max-degenerate-mean",
         "--sign-opposition-min-coverage", "--sign-opposition-min-neighbors",
         "--sign-opposition-radius"]


@pytest.mark.parametrize("flag", FLAGS)
@pytest.mark.parametrize("val", ["nan", "inf", "-inf", "abc"])
def test_cli_flag_rejects_non_finite(monkeypatch, capsys, flag, val):
    # `--flag=-inf` (NOT `--flag -inf`: argparse rejects that as option-like before the type
    # runs) so the finite_float_flag type is really exercised
    monkeypatch.setattr(sys, "argv", ["decompose", "--in", "x", "--sparse", "x",
                                      "--images", "x", "--out", "x", f"{flag}={val}"])
    with pytest.raises(SystemExit) as ei:
        D.main()
    assert ei.value.code == 2
    err = capsys.readouterr().err
    assert flag in err
    assert "must be" in err                          # the type ran (not argparse's arity error)


# ---- rc 3 + refused file through the real persist path -----------------------
def test_nan_drop_is_rc3_with_refused_file(tmp_path):
    n = 8
    rng = np.random.default_rng(0)
    albedo = rng.uniform(0.2, 0.8, (n, 3)).astype(np.float32)
    normal = rng.normal(size=(n, 3)).astype(np.float32)
    normal /= np.linalg.norm(normal, axis=1, keepdims=True)
    metrics = {"n_gaussians": n,
               "albedo": {"min": 0.2, "max": 0.8, "nan": 0, "inf": 0},
               "rough": {"min": 0.5, "max": 0.5, "nan": 0, "inf": 0},
               "normal_unit_err": 0.0, "albedo_std": D.albedo_variation(albedo)}
    kw = dict(out=str(tmp_path / "d.ply"), env_out=str(tmp_path / "e.json"),
              metrics=metrics, gate_psnr=5.0, psnr_finite=True, tb_psnr=25.0,
              min_psnr_drop=NAN, tb_metrics_path="",
              xyz=rng.normal(size=(n, 3)).astype(np.float32),
              sh0=np.zeros((n, 3), np.float32), opacity=np.zeros(n, np.float32),
              scales=np.log(np.full((n, 3), 0.1, np.float32)),
              quats=np.tile(np.array([1.0, 0, 0, 0], np.float32), (n, 1)),
              albedo=albedo, normal=normal, rough=np.full(n, 0.5, np.float32),
              env_json={"stage": "decompose", "ambient_sh": [[0.0, 0.0, 0.0]]})
    refused = tmp_path / "metrics_decompose_refused.json"
    with pytest.raises(SystemExit) as ei:
        D.persist_metrics_and_finalize(
            metrics=metrics, metrics_ok_path=str(tmp_path / "metrics_decompose.json"),
            metrics_refused_path=str(refused), finalize_kwargs=kw)
    assert ei.value.code == D.GATE_REFUSED_EXIT == 3
    assert refused.exists() and not (tmp_path / "d.ply").exists()


# ---- run.py forwarding ---------------------------------------------------------
@pytest.mark.parametrize("val", ["nan", "inf", "-inf", "abc"])
def test_run_py_rejects_non_finite_min_psnr_drop(tmp_path, val):
    import subprocess
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    r = subprocess.run([sys.executable, "-I", os.path.join(root, "precompute", "run.py"),
                        "--asset", "nope", "--stages", "decompose", "--out-root", str(tmp_path),
                        f"--min-psnr-drop={val}"], capture_output=True, text=True, cwd=str(tmp_path))
    assert r.returncode == 2 and "--min-psnr-drop" in r.stderr, (r.returncode, r.stderr)


# ---- F6: run.py's inline _finite_min_psnr_drop == cli_types.finite_float_flag ----
def _load_run_py():
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    spec = importlib.util.spec_from_file_location("_run_py_parity", os.path.join(root, "precompute", "run.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("val", ["nan", "NaN", "inf", "-inf", "Infinity", "1e999", "abc", "", " ",
                                 "0", "1.5", "-1", "1e-3", " 2", "1_0", None])
def test_run_py_type_parity_with_cli_types(val):
    import argparse
    from precompute.core.cli_types import finite_float_flag
    run_t = _load_run_py()._finite_min_psnr_drop
    ref_t = finite_float_flag("--min-psnr-drop")

    def call(f):
        try:
            return ("ok", f(val))
        except argparse.ArgumentTypeError as e:
            return ("err", str(e))
    assert call(run_t) == call(ref_t)
