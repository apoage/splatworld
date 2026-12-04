"""T38: sub-gate pins closing R33's gaps (each fails when that ONE gate alone is mutated off).

(a) decompose frozen-albedo finalize gate; (b) label min_classes alone; (c) label
max_class_frac alone; (d) ingest main() -> finalize wiring.
"""
import ast
import inspect
import os
import sys
import textwrap

import numpy as np
import pytest

from precompute.core import schema
from precompute.stages import decompose as D
from precompute.stages import ingest as ingest_mod
from precompute.stages import label as label_mod
from precompute.tests.test_decompose import _good_finalize_kwargs
from precompute.tests.test_label import _BROWN, _GREEN, _region, _write_scene


def test_decompose_frozen_albedo_finalize_gate_fires(tmp_path):
    """(a) every OTHER finalize gate passes (albedo itself varies, in range); only the
    recorded `albedo_std` is degenerate -> the frozen-albedo gate alone must refuse."""
    kw = _good_finalize_kwargs(str(tmp_path))
    D.finalize_decompose(**kw)                       # control: passes with real albedo_std
    os.remove(kw["out"]); os.remove(kw["env_out"])
    kw["metrics"]["albedo_std"] = 0.0
    with pytest.raises(SystemExit, match="albedo is ~constant across Gaussians"):
        D.finalize_decompose(**kw)
    assert not os.path.exists(kw["out"]) and not os.path.exists(kw["env_out"])


def _label_with_stub(tmp_path, monkeypatch, ids, extra):
    rng = np.random.default_rng(1)
    inp = tmp_path / "decompose.vply"
    _write_scene(inp, [_region(20, 0.0, 0.4, _BROWN, rng), _region(20, 4.0, 5.0, _GREEN, rng)], rng)
    out = tmp_path / "out.vply"
    sentinel = b"SENTINEL"
    out.write_bytes(sentinel)
    monkeypatch.setattr(label_mod, "classify", lambda xyz, albedo, up, **kw: np.asarray(ids, np.uint8))
    monkeypatch.setattr(sys, "argv", ["label", "--in", str(inp), "--out", str(out),
                                      "--up-axis", "+y"] + extra)
    return out, sentinel


def test_label_min_classes_alone_fires(tmp_path, monkeypatch):
    """(b) 1 class (frac 1.0) with --max-class-frac 1.0 (1.0 > 1.0 is False): only
    min_classes can refuse."""
    out, s = _label_with_stub(tmp_path, monkeypatch, [schema.LABEL_IDS["leaf"]] * 40,
                              ["--max-class-frac", "1.0"])
    with pytest.raises(SystemExit, match=r"expected >= 2"):
        label_mod.main()
    assert out.read_bytes() == s and not (tmp_path / "metrics_label.json").exists()


def test_label_max_class_frac_alone_fires(tmp_path, monkeypatch):
    """(c) 2 classes (min_classes satisfied) but one claims 39/40 = 0.975 > 0.95: only
    max_class_frac can refuse. Also proves the 2-class control passes at --max-class-frac 1.0."""
    ids = [schema.LABEL_IDS["leaf"]] * 39 + [schema.LABEL_IDS["ground"]]
    out, s = _label_with_stub(tmp_path, monkeypatch, ids, ["--min-classes", "1"])
    with pytest.raises(SystemExit, match="degenerate near-blanket classification"):
        label_mod.main()
    assert out.read_bytes() == s and not (tmp_path / "metrics_label.json").exists()
    monkeypatch.setattr(sys, "argv", ["label", "--in", str(tmp_path / "decompose.vply"),
                                      "--out", str(out), "--up-axis", "+y", "--max-class-frac", "1.0"])
    label_mod.main()                                  # control: same data passes without the gate
    assert (tmp_path / "metrics_label.json").exists()


def test_ingest_main_wiring_calls_finalize_unconditionally():
    """(d) main() cannot reach its end without finalize(): exactly one call, a top-level
    statement of main() (not inside if/try/def), and the last statement, with the
    positional args (W, sparse_txt, dense_images, args, video, t0)."""
    fn = ast.parse(textwrap.dedent(inspect.getsource(ingest_mod.main))).body[0]
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "finalize"]
    assert len(calls) == 1, "main() must call finalize exactly once"
    last = fn.body[-1]
    assert isinstance(last, ast.Expr) and last.value is calls[0], \
        "finalize(...) must be the final top-level statement of main()"
    assert len(calls[0].args) == len(inspect.signature(ingest_mod.finalize).parameters)
