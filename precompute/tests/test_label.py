"""Tests for the `label` stage: per-Gaussian material classifier (heuristic v1, M3).

Three gates, each NON-VACUOUS (each can fail):
  1. Golden synthetic — a low brown ground slab, a green leaf cluster up high, a red
     compact opaque blob (pot proxy). After `label`, each region gets its expected class;
     FAILS if the classifier blankets one label or if the pot is called leaf/grass.
  2. Distribution gate — metrics_label.json spans >=2 classes with no class >= ~95%; the
     stage fail-closes (no clobber) if the classifier degenerates to a blanket.
  3. End-to-end trans consequence — label -> export -> transmission: opaque gaussians end
     at trans==0.0 and leaf/grass at >0 (the owner's pot-must-not-glow requirement).

Mirrors test_transmission.py / test_export.py: synthetic file + monkeypatch argv + main().
"""
import json
import sys

import numpy as np
import pytest

from precompute.core import ply_io, schema
from precompute.stages import label as label_mod
from precompute.stages import export as export_mod
from precompute.stages import transmission as trans_mod

# region colors (albedo, linear): brown-neutral / green / terracotta-red.
_BROWN = (0.35, 0.33, 0.28)   # r ~ g -> neither green- nor red-dominant (ground/bark)
_GREEN = (0.20, 0.60, 0.20)   # green-dominant (grass/leaf)
_RED = (0.70, 0.30, 0.20)     # red-dominant, low green (opaque pot)


def _region(n, ylo, yhi, color, rng):
    """n gaussians in a thin y-band [ylo,yhi] (up = +y in these tests) with a fixed color."""
    xyz = np.column_stack([
        rng.uniform(-0.5, 0.5, n),
        rng.uniform(ylo, yhi, n),
        rng.uniform(-0.5, 0.5, n),
    ]).astype(np.float32)
    albedo = np.tile(np.asarray(color, np.float32), (n, 1))
    return xyz, albedo


def _write_scene(path, regions, rng):
    """Write a decompose.vply from a list of (xyz, albedo) region tuples."""
    xyz = np.concatenate([r[0] for r in regions], 0).astype(np.float32)
    albedo = np.concatenate([r[1] for r in regions], 0).astype(np.float32)
    n = xyz.shape[0]
    normal = rng.standard_normal((n, 3)).astype(np.float32)
    normal /= np.linalg.norm(normal, axis=1, keepdims=True)
    ply_io.write_decompose_ply(
        str(path),
        xyz=xyz,
        sh0=rng.standard_normal((n, 3)).astype(np.float32) * 0.1,
        opacity=np.zeros(n, np.float32),
        scales=np.log(np.full((n, 3), 0.1, np.float32)),
        quats=np.tile(np.array([1.0, 0, 0, 0], np.float32), (n, 1)),
        albedo=albedo,
        normal=normal,
        rough=np.full(n, 0.5, np.float32),
    )
    return xyz, albedo


def _run_label(monkeypatch, inp, out, extra=None):
    argv = ["label", "--in", str(inp), "--out", str(out), "--up-axis", "+y"]
    if extra:
        argv += extra
    monkeypatch.setattr(sys, "argv", argv)
    label_mod.main()


def test_golden_three_regions(tmp_path, monkeypatch):
    """Gate 1: known geometry+color -> expected class per region; the pot is NOT foliage."""
    rng = np.random.default_rng(0)
    # heights (up=+y): ground lowest, pot mid, leaf highest.
    ground = _region(20, 0.0, 0.4, _BROWN, rng)
    pot = _region(10, 1.6, 2.4, _RED, rng)
    leaf = _region(20, 4.0, 5.0, _GREEN, rng)
    inp = tmp_path / "decompose.vply"
    _write_scene(inp, [ground, pot, leaf], rng)

    out = tmp_path / "decompose_out.vply"
    # --ground-pct 0.45 so the whole ground band (max rank ~0.39 of 50) reads as ground.
    _run_label(monkeypatch, inp, out, ["--ground-pct", "0.45"])

    lab = ply_io.read_decompose_ply(str(out))["label"]
    lid = schema.LABEL_IDS
    g_lab, p_lab, l_lab = lab[:20], lab[20:30], lab[30:]

    # each region's DOMINANT label is the expected class (tolerant: allows a few edge splats)
    def dominant(a):
        v, c = np.unique(a, return_counts=True)
        return int(v[int(np.argmax(c))])
    assert dominant(g_lab) == lid["ground"]
    assert dominant(l_lab) == lid["leaf"]
    assert dominant(p_lab) == lid["opaque"]
    # STRICT pot-must-not-be-foliage: not a single pot gaussian may be leaf/grass.
    assert not np.isin(p_lab, [lid["leaf"], lid["grass"]]).any()
    # NOT a blanket: at least 3 distinct classes present overall.
    assert len(np.unique(lab)) >= 3

    m = json.loads((tmp_path / "metrics_label.json").read_text())
    assert m["n_classes"] >= 3
    assert m["max_class_frac"] < 0.95
    assert m["label_histogram"]["opaque"] == 10
    assert m["unknown_labels"] == []


def test_blanket_classification_fails_gate_without_clobber(tmp_path, monkeypatch):
    """Gate 2: if the classifier degenerates to ONE label (the pre-label blanket behavior
    this stage kills), the distribution gate MUST fail-close BEFORE writing — never
    clobbering a prior good decompose.vply and writing no metrics."""
    rng = np.random.default_rng(1)
    ground = _region(20, 0.0, 0.4, _BROWN, rng)
    leaf = _region(20, 4.0, 5.0, _GREEN, rng)
    inp = tmp_path / "decompose.vply"
    _write_scene(inp, [ground, leaf], rng)

    out = tmp_path / "decompose_out.vply"
    sentinel = b"SENTINEL-do-not-clobber"
    out.write_bytes(sentinel)

    # stub classify to blanket everything as leaf (simulate a degenerate classifier).
    monkeypatch.setattr(label_mod, "classify",
                        lambda xyz, albedo, up, **kw: np.full(len(xyz),
                                                              schema.LABEL_IDS["leaf"], np.uint8))
    monkeypatch.setattr(sys, "argv",
                        ["label", "--in", str(inp), "--out", str(out), "--up-axis", "+y"])
    with pytest.raises(SystemExit):
        label_mod.main()

    assert out.read_bytes() == sentinel                     # not clobbered
    assert not (tmp_path / "metrics_label.json").exists()   # no metrics written


def test_distribution_gate_passes_records_histogram(tmp_path, monkeypatch):
    """Gate 2 positive: a real multi-class run records a >=2-class histogram in metrics."""
    rng = np.random.default_rng(2)
    ground = _region(20, 0.0, 0.4, _BROWN, rng)
    leaf = _region(20, 4.0, 5.0, _GREEN, rng)
    inp = tmp_path / "decompose.vply"
    _write_scene(inp, [ground, leaf], rng)
    out = tmp_path / "decompose_out.vply"
    _run_label(monkeypatch, inp, out, ["--ground-pct", "0.6"])

    m = json.loads((tmp_path / "metrics_label.json").read_text())
    assert m["n_classes"] >= 2
    assert m["max_class_frac"] <= 0.95
    assert set(m["label_histogram"]) >= {"ground", "leaf"}


def test_end_to_end_pot_does_not_glow(tmp_path, monkeypatch):
    """Gate 3: label -> export(--from-decompose) -> transmission. Opaque (pot) gaussians end
    at trans==0.0; leaf/grass end at >0. The owner's pot-must-not-glow prior, executable."""
    rng = np.random.default_rng(3)
    lid = schema.LABEL_IDS
    # ground(low brown) grass(low green) pot(mid red) leaf(high green) — 10 each.
    ground = _region(10, 0.0, 0.3, _BROWN, rng)
    grass = _region(10, 0.8, 1.2, _GREEN, rng)
    pot = _region(10, 1.8, 2.2, _RED, rng)
    leaf = _region(10, 4.0, 5.0, _GREEN, rng)
    dec = tmp_path / "decompose.vply"
    _write_scene(dec, [ground, grass, pot, leaf], rng)

    # 1) label (in place)
    _run_label(monkeypatch, dec, dec)
    labelled = ply_io.read_decompose_ply(str(dec))["label"]
    assert (labelled == lid["opaque"]).sum() == 10          # pot classified opaque
    assert (labelled == lid["grass"]).any() and (labelled == lid["leaf"]).any()

    # 2) export consuming the real labels (from-decompose preserves the label column)
    asset = tmp_path / "asset.vply"
    monkeypatch.setattr(sys, "argv",
                        ["export", "--in", str(dec), "--out", str(asset),
                         "--from-decompose", str(dec)])
    export_mod.main()
    ex = ply_io.read_asset_ply(str(asset))
    # export must PRESERVE the mix, not blanket it (source == "decompose")
    m_ex = json.loads((tmp_path / "metrics_export.json").read_text())
    assert m_ex["label_source"] == "decompose"
    assert np.array_equal(np.sort(ex.label), np.sort(labelled))

    # 3) transmission
    monkeypatch.setattr(sys, "argv",
                        ["transmission", "--in", str(asset), "--out", str(asset)])
    trans_mod.main()
    a = ply_io.read_asset_ply(str(asset))

    assert np.all(a.trans[a.label == lid["opaque"]] == 0.0)   # POT DOES NOT GLOW
    assert np.all(a.trans[a.label == lid["ground"]] == 0.0)
    assert np.all(a.trans[a.label == lid["leaf"]] > 0.0)      # foliage glows
    assert np.all(a.trans[a.label == lid["grass"]] > 0.0)


def test_export_flag_fallback_when_no_label_column(tmp_path, monkeypatch):
    """A decompose.vply that predates the label stage (no label column) still exports via
    the --label blanket fallback — back-compat for the neutral/legacy path."""
    rng = np.random.default_rng(4)
    ground = _region(8, 0.0, 0.4, _BROWN, rng)
    leaf = _region(8, 4.0, 5.0, _GREEN, rng)
    dec = tmp_path / "decompose.vply"
    _write_scene(dec, [ground, leaf], rng)               # NO label stage run
    assert "label" not in ply_io.read_decompose_ply(str(dec))

    asset = tmp_path / "asset.vply"
    monkeypatch.setattr(sys, "argv",
                        ["export", "--in", str(dec), "--out", str(asset),
                         "--from-decompose", str(dec), "--label", "3"])
    export_mod.main()
    ex = ply_io.read_asset_ply(str(asset))
    assert np.all(ex.label == 3)                          # blanket fallback applied
    m = json.loads((tmp_path / "metrics_export.json").read_text())
    assert m["label_source"] == "flag"


def test_in_place_rewrite_preserves_geometry(tmp_path, monkeypatch):
    """--out omitted rewrites --in in place; only the label column is added, geometry and
    solved material columns round-trip unchanged."""
    rng = np.random.default_rng(5)
    ground = _region(10, 0.0, 0.4, _BROWN, rng)
    leaf = _region(10, 4.0, 5.0, _GREEN, rng)
    inp = tmp_path / "decompose.vply"
    xyz0, alb0 = _write_scene(inp, [ground, leaf], rng)
    before = ply_io.read_decompose_ply(str(inp))

    monkeypatch.setattr(sys, "argv", ["label", "--in", str(inp), "--up-axis", "+y"])
    label_mod.main()
    after = ply_io.read_decompose_ply(str(inp))

    assert "label" in after
    np.testing.assert_array_equal(after["xyz"], before["xyz"])
    np.testing.assert_array_equal(after["albedo"], before["albedo"])
    np.testing.assert_array_equal(after["normal"], before["normal"])
    np.testing.assert_array_equal(after["rough"], before["rough"])
