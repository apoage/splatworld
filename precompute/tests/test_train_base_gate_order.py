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
    "rot": np.tile([1.0, 0, 0, 0], (10, 1)), "opacity": np.zeros(10), "sh0": np.zeros((10, 1, 3)), "shN": np.zeros((10, 3, 3))})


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
    ref = json.loads((tmp_path / "metrics_train_base_refused.json").read_text())
    assert ref["psnr_heldout_db"] == 5.0
    assert ref["refused"] is True and "PSNR" in ref["refused_reason"]   # T59 pure addition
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


def _main_tree():
    return ast.parse(textwrap.dedent(inspect.getsource(tb.main))).body[0]


def _is_geo_sub(v):
    return (isinstance(v, ast.Subscript) and isinstance(v.value, ast.Name)
            and v.value.id == "_geo")


def test_main_finalize_gates_the_same_arrays_it_writes():
    """T59 (R61 MINOR-1, M14/M15): main() cannot run in tests, so pin structurally that the
    gated `geometry` IS the dict `_geo` and the writer reads every array from `_geo[...]`."""
    tree = _main_tree()
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    fin = [c for c in calls if _fname(c) == "finalize_train_base"]
    assert len(fin) == 1
    geo = {k.arg: k.value for k in fin[0].keywords}.get("geometry")
    assert isinstance(geo, ast.Name) and geo.id == "_geo", ast.dump(geo) if geo else geo
    owner = _owners(tree)
    writers = [c for c in calls if _fname(c) == "write_standard_3dgs_ply"]
    assert len(writers) == 1 and owner[id(writers[0])] == "_write_ply"
    arrays = {k.arg: k.value for k in writers[0].keywords}
    assert set(arrays) == {"xyz", "sh0", "shN", "opacity", "scales", "quats"}
    bad = [k for k, v in arrays.items() if not _is_geo_sub(v)]
    assert bad == [], f"writer array kwargs not read from _geo[...]: {bad}"
    assert [a.id for a in writers[0].args if isinstance(a, ast.Name)] == ["path"] \
        and len(writers[0].args) == 1, "only `path` may be positional (arrays must be kwargs)"
    # T60 (R66 MINOR-2/NIT-3): _geo is bound exactly once in main() by ANY binding form, and
    # never (re)bound/shadowed in _write_ply
    def binds_geo(root):
        n = 0
        for x in ast.walk(root):
            tg = []
            if isinstance(x, ast.Assign):
                tg = x.targets
            elif isinstance(x, (ast.AnnAssign, ast.AugAssign, ast.For, ast.comprehension)):
                tg = [x.target]
            elif isinstance(x, ast.NamedExpr):
                tg = [x.target]
            elif isinstance(x, (ast.With, ast.AsyncWith)):
                tg = [i.optional_vars for i in x.items if i.optional_vars]
            elif isinstance(x, (ast.FunctionDef, ast.Lambda)):
                a = x.args
                n += sum(p.arg == "_geo" for p in a.args + a.kwonlyargs + a.posonlyargs)
            for t in tg:
                n += sum(isinstance(y, ast.Name) and y.id == "_geo" for y in ast.walk(t))
        return n
    wfn = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_write_ply"][0]
    assert binds_geo(wfn) == 0, "_write_ply rebinds/shadows _geo"
    assert binds_geo(tree) == 1, "_geo must be bound exactly once in main()"
    assigns = [n for n in ast.walk(tree) if isinstance(n, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == "_geo" for t in n.targets)]
    assert len(assigns) == 1 and isinstance(assigns[0].value, ast.DictComp)
    # no derived/mutated entry: nothing assigns into _geo[...] (the old `_geo["sh"]` concat)
    sub_w = [n for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign))
             and any(_is_geo_sub(t) for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
    assert sub_w == [], "_geo[...] must not be written after construction"
    # DictComp value is exactly params[n].detach().cpu().numpy(), over the pinned key/name pairs
    dc = assigns[0].value
    assert ast.dump(dc.value) == ast.dump(ast.parse("params[n].detach().cpu().numpy()", mode="eval").body)
    assert len(dc.generators) == 1 and not dc.generators[0].ifs
    g0 = dc.generators[0]
    assert ast.dump(g0.target) == ast.dump(ast.parse("(k, n)", mode="eval").body.__class__(
        elts=[ast.Name("k", ast.Store()), ast.Name("n", ast.Store())], ctx=ast.Store()))
    assert isinstance(dc.key, ast.Name) and dc.key.id == "k"
    pairs = [tuple(e.value for e in t.elts) for t in g0.iter.elts]
    assert pairs == [("xyz", "means"), ("sh0", "sh0"), ("shN", "shN"), ("opacity", "opacities"),
                     ("scale", "scales"), ("rot", "quats")], pairs
    # every writer kwarg reads the key of its own name (xyz<-"xyz", scales<-"scale", quats<-"rot")
    kwkey = {"xyz": "xyz", "sh0": "sh0", "shN": "shN", "opacity": "opacity",
             "scales": "scale", "quats": "rot"}
    for k, v in arrays.items():
        assert _is_geo_sub(v) and isinstance(v.slice, ast.Constant) and v.slice.value == kwkey[k], \
            f"writer kwarg {k} must read _geo[{kwkey[k]!r}]"
    # gate and writer cover the same key set: the gate reads xyz/scale/rot/opacity/sh0/shN
    gate_src = inspect.getsource(tb.check_gates)
    for key in ('geometry["xyz"]', 'geometry["scale"]', 'geometry["rot"]'):
        assert key in gate_src
    assert 'for key in ("opacity", "sh0", "shN")' in gate_src
    assert {p[0] for p in pairs} == {"xyz", "scale", "rot", "opacity", "sh0", "shN"}
