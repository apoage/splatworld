"""Deliverable B gates — baseline-refresh helper + decompose baseline-path wiring
(2026-07-23-vply-cleanup-roundtrip).

The 48k-clobber guard (decompose.read_verified_baseline_psnr) FATALs when the loaded cloud's
count differs from the baseline metrics' n_gaussians. That guard MUST stay intact; a cleaned
cloud (fewer splats) instead gets a NEW trustworthy baseline from tools/refresh_baseline, and
decompose reads the baseline whose name tracks the --in stem. These gates (fault-injection):

  * refresh_baseline writes the CLEANED count recounted from the ply — NOT the original
    (a decoy stale metrics_train_base.json is present to model the trap);
  * decompose.baseline_metrics_path derives metrics_<in-stem>.json (so train_base_clean.ply
    reads metrics_train_base_clean.json, train_base.ply still reads metrics_train_base.json);
  * the guard ACCEPTS the refreshed baseline for the cleaned count and still REFUSES a wrong
    count — so the budget gate can then evaluate.
"""
import json
import os

import numpy as np

from precompute.core import ply_io
from precompute.stages import decompose as D
from precompute.tools import refresh_baseline as RB


def _write_tiny_standard_ply(path, n, seed=0):
    """A minimal SH-degree-0 vanilla 3DGS ply (no f_rest) with unit quats."""
    rng = np.random.default_rng(seed)
    xyz = rng.standard_normal((n, 3)).astype(np.float32)
    sh0 = rng.standard_normal((n, 3)).astype(np.float32)
    shN = np.zeros((n, 0, 3), np.float32)
    opacity = rng.standard_normal(n).astype(np.float32)
    scales = rng.standard_normal((n, 3)).astype(np.float32)
    quats = rng.standard_normal((n, 4)).astype(np.float32)
    quats /= np.linalg.norm(quats, axis=1, keepdims=True)
    ply_io.write_standard_3dgs_ply(str(path), xyz, sh0, shN, opacity, scales, quats)


def test_baseline_metrics_path_tracks_in_stem(tmp_path):
    """decompose reads the baseline whose NAME tracks the --in stem: the original cloud
    keeps metrics_train_base.json (unchanged behaviour) while a cleaned re-decompose reads
    its own metrics_train_base_clean.json. Would fail if the path stayed hardcoded."""
    out_dir = str(tmp_path)
    assert D.baseline_metrics_path(os.path.join(out_dir, "train_base.ply")) == \
        os.path.join(out_dir, "metrics_train_base.json")
    assert D.baseline_metrics_path(os.path.join(out_dir, "train_base_clean.ply")) == \
        os.path.join(out_dir, "metrics_train_base_clean.json")


def test_refresh_baseline_writes_cleaned_count_not_original(tmp_path):
    """refresh_baseline recomputes n_gaussians FROM THE CLEANED cloud, never copying a stale
    baseline. A decoy original metrics_train_base.json (n_gaussians=999) sits beside it; the
    refreshed metrics_train_base_clean.json must carry the ply's real (smaller) count.

    Mutation reasoning: had the helper written the original count (999) — e.g. by reading the
    stale file instead of recounting — this asserts != 999 and == the cleaned 7. The renderer
    + view loader are injected (no CUDA) so the COUNT/gate logic is what is under test; the
    gsplat re-render path is the same one train_base uses and is exercised by the owner's GPU
    re-decompose."""
    n_clean = 7
    n_original = 999
    clean_ply = tmp_path / "train_base_clean.ply"
    _write_tiny_standard_ply(clean_ply, n_clean)
    # the trap: a stale original baseline claiming the pre-clean count
    (tmp_path / "metrics_train_base.json").write_text(
        json.dumps({"stage": "train_base", "n_gaussians": n_original, "psnr_heldout_db": 30.0}))

    # injected stubs: a handful of tiny views (test_every=8 -> views 0 and 8 held out) and a
    # fixed PSNR — refresh_baseline must still recount n from the CLEANED ply.
    def fake_load_views(sparse, images):
        gts = [np.zeros((4, 4, 3), np.uint8) for _ in range(9)]
        Ks = [None] * 9
        viewmats = [None] * 9
        names = [f"v{i}" for i in range(9)]
        return Ks, viewmats, gts, names

    def fake_heldout_psnr(g, sh, sh_degree, Ks, viewmats, gts, test_idx, W, H, gpu):
        return 24.0

    out = tmp_path / "metrics_train_base_clean.json"
    metrics = RB.refresh_baseline(
        str(clean_ply), "SPARSE", "IMAGES", str(out), test_every=8, gpu=0,
        _load_views=fake_load_views, _heldout_psnr=fake_heldout_psnr)

    written = json.load(open(out))
    assert written["n_gaussians"] == n_clean
    assert written["n_gaussians"] != n_original
    assert metrics["n_gaussians"] == n_clean
    assert written["psnr_heldout_db"] == 24.0
    assert written["test_views"] == 2            # views 0 and 8 with test_every=8


def test_guard_accepts_refreshed_baseline_and_refuses_wrong_count(tmp_path):
    """The 48k-clobber guard stays intact: given the refreshed baseline, decompose ACCEPTS it
    for the cleaned count (returns the PSNR so the 1.5 dB budget gate can evaluate) and REFUSES
    a mismatched count (SystemExit). Fault-injection on the exact guard the task must not
    weaken."""
    n_clean = 7
    clean_ply = tmp_path / "train_base_clean.ply"
    _write_tiny_standard_ply(clean_ply, n_clean)

    def fake_load_views(sparse, images):
        gts = [np.zeros((4, 4, 3), np.uint8) for _ in range(9)]
        return [None] * 9, [None] * 9, gts, [f"v{i}" for i in range(9)]

    def fake_heldout_psnr(*a, **k):
        return 24.0

    out = str(tmp_path / "metrics_train_base_clean.json")
    RB.refresh_baseline(str(clean_ply), "S", "I", out, test_every=8, gpu=0,
                        _load_views=fake_load_views, _heldout_psnr=fake_heldout_psnr)

    # accepts the cleaned count -> returns the baseline PSNR (budget gate then evaluates)
    assert D.read_verified_baseline_psnr(out, n_clean) == 24.0
    # still fires on a wrong count (the guard was NOT weakened)
    import pytest
    with pytest.raises(SystemExit):
        D.read_verified_baseline_psnr(out, 999)

    # and the returned PSNR flows through the budget gate exactly (in-budget passes, sub fails)
    D.enforce_rerender_budget(24.0, True, 25.0, 1.5)          # 24.0 >= 25.0 - 1.5 -> ok
    with pytest.raises(SystemExit):
        D.enforce_rerender_budget(22.0, True, 25.0, 1.5)      # 22.0 < 23.5 -> FATAL


def _stub_views_and_psnr(psnr):
    def lv(sparse, images):
        return [None] * 9, [None] * 9, [np.zeros((4, 4, 3), np.uint8) for _ in range(9)], \
            [f"v{i}" for i in range(9)]

    def hp(*a, **k):
        return psnr
    return lv, hp


def test_refresh_baseline_refuses_psnr_below_train_base_floor(tmp_path, capsys):
    """T16(5): a 3 dB held-out PSNR must NOT be accepted as a baseline (it would turn the
    decompose budget gate into gate-off). Floor = train_base's constant, not a duplicate."""
    import pytest
    from precompute.stages import train_base as TB
    ply = tmp_path / "train_base_clean.ply"
    _write_tiny_standard_ply(ply, 7)
    lv, hp = _stub_views_and_psnr(3.0)
    out = str(tmp_path / "metrics_train_base_clean.json")
    with pytest.raises(SystemExit) as ei:
        RB.refresh_baseline(str(ply), "S", "I", out, _load_views=lv, _heldout_psnr=hp)
    assert ei.value.code == RB.GATE_REFUSED_EXIT == 3
    assert "below --min-psnr" in capsys.readouterr().out
    # explicit override lowers the floor; default floor is train_base's constant
    assert RB.DEFAULT_MIN_PSNR_DB == TB.DEFAULT_MIN_PSNR_DB
    RB.refresh_baseline(str(ply), "S", "I", out, min_psnr=2.0, _load_views=lv, _heldout_psnr=hp)


def test_decompose_refuses_baseline_without_n_gaussians(tmp_path):
    """T16(6): a baseline metrics json lacking n_gaussians cannot be verified against the
    loaded cloud -> REFUSE, not trust (audit probe P4 returned 5.0)."""
    import pytest
    p = tmp_path / "metrics_train_base.json"
    p.write_text(json.dumps({"psnr_heldout_db": 5.0}))
    with pytest.raises(SystemExit, match="lacks n_gaussians"):
        D.read_verified_baseline_psnr(str(p), 2000)


def _refuse(ply, out, psnr=3.0, **kw):
    lv, hp = _stub_views_and_psnr(psnr)
    import pytest
    with pytest.raises(SystemExit) as ei:
        RB.refresh_baseline(str(ply), "S", "I", out, _load_views=lv, _heldout_psnr=hp, **kw)
    return ei.value


def test_refused_baseline_never_lands_at_trusted_path(tmp_path):
    """R13 MAJOR-1 probe: stub PSNR 3.0, n=7. The trusted path must NOT exist afterwards,
    decompose must fail on it, and the refusal record sits in metrics_<stem>_refused.json."""
    import pytest
    ply = tmp_path / "train_base_clean.ply"
    _write_tiny_standard_ply(ply, 7)
    out = str(tmp_path / "metrics_train_base_clean.json")
    e = _refuse(ply, out)
    assert e.code == 3
    assert not os.path.exists(out)
    refused = json.load(open(tmp_path / "metrics_train_base_clean_refused.json"))
    assert refused["n_gaussians"] == 7 and refused["psnr_heldout_db"] == 3.0
    # absent baseline -> decompose gets None (gate then refuses unverifiable), never 3.0
    assert D.read_verified_baseline_psnr(out, 7) is None


def test_refused_run_leaves_prior_good_baseline_byte_identical(tmp_path):
    ply = tmp_path / "train_base_clean.ply"
    _write_tiny_standard_ply(ply, 7)
    out = tmp_path / "metrics_train_base_clean.json"
    lv, hp = _stub_views_and_psnr(24.0)
    RB.refresh_baseline(str(ply), "S", "I", str(out), _load_views=lv, _heldout_psnr=hp)
    before = out.read_bytes()
    assert _refuse(ply, str(out)).code == 3
    assert out.read_bytes() == before
    assert (tmp_path / "metrics_train_base_clean_refused.json").exists()
    assert not (tmp_path / "metrics_train_base_clean.json.tmp").exists()


def test_success_removes_stale_refused_file(tmp_path):
    ply = tmp_path / "train_base_clean.ply"
    _write_tiny_standard_ply(ply, 7)
    out = str(tmp_path / "metrics_train_base_clean.json")
    _refuse(ply, out)
    refused = tmp_path / "metrics_train_base_clean_refused.json"
    assert refused.exists()
    lv, hp = _stub_views_and_psnr(24.0)
    RB.refresh_baseline(str(ply), "S", "I", out, _load_views=lv, _heldout_psnr=hp)
    assert os.path.exists(out) and not refused.exists()


def test_main_wires_min_psnr_from_argv(monkeypatch):
    seen = {}
    monkeypatch.setattr(RB, "refresh_baseline", lambda *a, **k: seen.update(k))
    monkeypatch.setattr("sys.argv", ["rb", "--in", "x.ply", "--sparse", "s", "--images", "i",
                                     "--min-psnr", "20"])
    RB.main()
    assert seen["min_psnr"] == 20.0


def test_nonfinite_min_psnr_rejected_refresh_baseline(tmp_path, monkeypatch, capsys):
    import pytest
    for bad in ("nan", "inf", "-inf"):
        monkeypatch.setattr("sys.argv", ["rb", "--in", "x.ply", "--sparse", "s", "--images",
                                         "i", "--min-psnr=" + bad])
        with pytest.raises(SystemExit) as ei:
            RB.main()
        assert ei.value.code == 2
        assert "must be finite" in capsys.readouterr().err
    # programmatic path too (NaN floor would disable the gate)
    ply = tmp_path / "a.ply"
    _write_tiny_standard_ply(ply, 7)
    lv, hp = _stub_views_and_psnr(3.0)
    with pytest.raises(SystemExit, match="must be finite"):
        RB.refresh_baseline(str(ply), "S", "I", str(tmp_path / "m.json"), min_psnr=float("nan"),
                            _load_views=lv, _heldout_psnr=hp)
    assert not (tmp_path / "m.json").exists()


def test_nonfinite_min_psnr_rejected_train_base(monkeypatch, capsys):
    import pytest
    from precompute.stages import train_base as TB
    for bad in ("nan", "inf"):
        monkeypatch.setattr("sys.argv", ["tb", "--sparse", "s", "--images", "i", "--out", "o",
                                         "--min-psnr", bad])
        with pytest.raises(SystemExit) as ei:
            TB.main()
        assert ei.value.code == 2
        assert "must be finite" in capsys.readouterr().err


def test_decompose_refuses_non_numeric_or_bool_n_gaussians(tmp_path):
    import pytest
    p = tmp_path / "metrics_train_base.json"
    for bad in ('"7"', "true", "[7]", "7.5", '"abc"'):
        p.write_text('{"n_gaussians": %s, "psnr_heldout_db": 20.0}' % bad)
        with pytest.raises(SystemExit, match="n_gaussians"):
            D.read_verified_baseline_psnr(str(p), 1)
    p.write_text('{"n_gaussians": 7, "psnr_heldout_db": 20.0}')
    assert D.read_verified_baseline_psnr(str(p), 7) == 20.0


# --- A5-11 (T64): ONE baseline location -- beside --in -- for refresh_baseline AND decompose ---
def _refresh_into_default(clean_ply, n, psnr=24.0, cwd_rel=False):
    lv, hp = _stub_views_and_psnr(psnr)
    out = None
    RB_out = os.path.join(os.path.dirname(os.path.abspath(str(clean_ply))),
                          "metrics_" + os.path.splitext(os.path.basename(str(clean_ply)))[0] + ".json")
    RB.refresh_baseline(str(clean_ply), "S", "I", RB_out, test_every=8, gpu=0,
                        _load_views=lv, _heldout_psnr=hp)
    return RB_out


def test_decompose_finds_refresh_baseline_output_with_split_in_out_dirs(tmp_path):
    """--in and --out in DIFFERENT dirs: the baseline refresh_baseline wrote beside --in is the
    one decompose resolves (before T64 decompose looked beside --out and missed / mis-read it)."""
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    clean_ply = in_dir / "train_base_clean.ply"
    _write_tiny_standard_ply(clean_ply, 7)
    written = _refresh_into_default(clean_ply, 7)
    assert D.baseline_metrics_path(str(clean_ply)) == written
    assert D.resolve_baseline_psnr(str(clean_ply), 7, 1.5) == 24.0


def test_baseline_resolution_is_cwd_independent_for_relative_in(tmp_path, monkeypatch):
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    clean_ply = in_dir / "train_base_clean.ply"
    _write_tiny_standard_ply(clean_ply, 7)
    written = _refresh_into_default(clean_ply, 7)
    other = tmp_path / "elsewhere"
    other.mkdir()
    monkeypatch.chdir(tmp_path)
    rel = os.path.join("in", "train_base_clean.ply")
    assert D.baseline_metrics_path(rel) == written       # absolute, from the caller's cwd
    monkeypatch.chdir(other)
    assert D.baseline_metrics_path(str(clean_ply)) == written


def test_missing_baseline_refuses_early_naming_the_path(tmp_path):
    import pytest
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    clean_ply = in_dir / "train_base_clean.ply"
    _write_tiny_standard_ply(clean_ply, 7)
    # a decoy beside a (different) --out dir must NOT satisfy the lookup
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "metrics_train_base_clean.json").write_text(json.dumps({"n_gaussians": 7, "psnr_heldout_db": 99.0}))
    with pytest.raises(SystemExit, match=r"baseline.*missing.*metrics_train_base_clean\.json.*refresh_baseline"):
        D.resolve_baseline_psnr(str(clean_ply), 7, 1.5)
    # gate disabled (min_psnr_drop None): no baseline needed, no refusal
    assert D.resolve_baseline_psnr(str(clean_ply), 7, None) is None
