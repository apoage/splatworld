"""T17: train_base must gate BEFORE publishing; a refused run leaves the prior ply+metrics intact."""
import ast
import inspect
import json
import textwrap
import numpy as np
import pytest

# Plain import on purpose (T26/MINOR-5): if gsplat/torch can't import, collection ERRORS
# loudly instead of the whole gate silently skipping.
import precompute.stages.train_base as tb

KW = dict(n_final=10, psnr=30.0, n_test=2, n_imgs=16, min_psnr=15.0,
          max_gaussians=None, test_every=8, geometry={
    "xyz": np.zeros((10, 3)), "scale": np.zeros((10, 3)),
    "rot": np.tile([1.0, 0, 0, 0], (10, 1)), "opacity": np.zeros(10), "sh": np.zeros((10, 12))})


def _w(data):
    def write_ply(path):
        with open(path, "wb") as f:
            f.write(data)
    return write_ply


def _seed(tmp_path):
    out = tmp_path / "train_base.ply"
    m = tmp_path / "metrics_train_base.json"
    out.write_bytes(b"GOOD-PLY")
    m.write_text('{"psnr_heldout_db": 31.0}')
    return out, m


def test_refused_low_psnr_keeps_prior_pair(tmp_path):
    out, m = _seed(tmp_path)
    with pytest.raises(SystemExit) as ei:
        tb.finalize_train_base(out=str(out), metrics={"psnr_heldout_db": 5.0},
                               write_ply=_w(b"BAD-PLY"), **{**KW, "psnr": 5.0})
    assert ei.value.code == tb.GATE_REFUSED_EXIT and ei.value.code != 0
    assert out.read_bytes() == b"GOOD-PLY"
    assert m.read_text() == '{"psnr_heldout_db": 31.0}'
    assert json.loads((tmp_path / "metrics_train_base_refused.json").read_text())["psnr_heldout_db"] == 5.0
    # non-vacuous: no tmp litter and the prior ply is untouched
    assert not list(tmp_path.glob("*.tmp")) and out.read_bytes() == b"GOOD-PLY"


def test_refused_never_calls_write_ply(tmp_path):
    out, _ = _seed(tmp_path)
    called = []
    with pytest.raises(SystemExit):
        tb.finalize_train_base(out=str(out), metrics={}, write_ply=lambda p: called.append(p),
                               **{**KW, "psnr": 5.0})
    assert called == []


def test_refusal_reason_mirrored_to_stderr(tmp_path, capsys):
    out, _ = _seed(tmp_path)
    with pytest.raises(SystemExit):
        tb.finalize_train_base(out=str(out), metrics={}, write_ply=_w(b"X"),
                               **{**KW, "psnr": 5.0})
    cap = capsys.readouterr()
    assert "held-out PSNR 5.00 dB" in cap.out
    assert "held-out PSNR 5.00 dB" in cap.err


@pytest.mark.parametrize("fail_in", ["ply", "metrics"])
def test_write_failure_keeps_prior_pair_and_leaves_no_tmp(tmp_path, monkeypatch, fail_in):
    out, m = _seed(tmp_path)

    def bad_write(path):
        with open(path, "wb") as f:
            f.write(b"PARTIAL")
        if fail_in == "ply":
            raise OSError("disk full")

    if fail_in == "metrics":
        def boom(*a, **k):
            raise OSError("disk full")
        monkeypatch.setattr(tb.json, "dump", boom)
    with pytest.raises(OSError, match="disk full"):
        tb.finalize_train_base(out=str(out), metrics={"a": 1}, write_ply=bad_write, **KW)
    assert out.read_bytes() == b"GOOD-PLY"
    assert m.read_text() == '{"psnr_heldout_db": 31.0}'
    assert not list(tmp_path.glob("*.tmp"))


def _fname(c):
    f = c.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)


def _owners(tree):
    owner = {}
    def walk(n, cur):
        for c in ast.iter_child_nodes(n):
            nc = c.name if isinstance(c, ast.FunctionDef) else cur
            owner[id(c)] = nc
            walk(c, nc)
    walk(tree, "main")
    return owner


def test_main_wiring_publishes_only_via_finalize_callback():
    """T26/MAJOR-1: pin the order inside main(). main() needs CUDA + COLMAP data (dev="cuda"
    tensors), so this is a structural (AST) pin: the ply writer is reachable only through the
    write_ply callback handed to finalize_train_base (which gates first), and main() itself
    does no file publishing."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(tb.main))).body[0]
    owner = _owners(tree)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    writers = [c for c in calls if _fname(c) == "write_standard_3dgs_ply"]
    assert writers, "writer call vanished; update this pin"
    assert all(owner[id(c)] == "_write_ply" for c in writers)
    assert not [c for c in calls if _fname(c) == "_write_ply"], "main() calls _write_ply directly"
    fin = [c for c in calls if _fname(c) == "finalize_train_base"]
    assert len(fin) == 1 and owner[id(fin[0])] == "main"
    kw = {k.arg: k.value for k in fin[0].keywords}
    assert isinstance(kw.get("write_ply"), ast.Name) and kw["write_ply"].id == "_write_ply"
    banned = {"open", "dump", "replace", "save", "write_text", "write_bytes", "rename"}
    bad = [_fname(c) for c in calls if _fname(c) in banned and owner[id(c)] == "main"]
    assert bad == [], f"main() publishes directly: {bad}"


def test_refused_cap_leak_keeps_prior_pair(tmp_path, capsys):
    out, m = _seed(tmp_path)
    with pytest.raises(SystemExit):
        tb.finalize_train_base(out=str(out), metrics={}, write_ply=_w(b"BAD"),
                               **{**KW, "n_final": 99, "max_gaussians": 50})
    assert "exceeds the hard cap" in capsys.readouterr().out
    assert out.read_bytes() == b"GOOD-PLY"


def test_success_publishes_and_clears_stale_refused(tmp_path):
    out, m = _seed(tmp_path)
    (tmp_path / "metrics_train_base_refused.json").write_text("{}")
    tb.finalize_train_base(out=str(out), metrics={"psnr_heldout_db": 30.0},
                           write_ply=_w(b"NEW-PLY"), **KW)
    assert out.read_bytes() == b"NEW-PLY"
    assert json.loads(m.read_text()) == {"psnr_heldout_db": 30.0}
    assert m.read_text() == json.dumps({"psnr_heldout_db": 30.0}, indent=2)
    assert not (tmp_path / "metrics_train_base_refused.json").exists()
    assert not list(tmp_path.glob("*.tmp"))
