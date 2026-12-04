"""T17: train_base must gate BEFORE publishing; a refused run leaves the prior ply+metrics intact."""
import json
import pytest

tb = pytest.importorskip("precompute.stages.train_base")

KW = dict(n_final=10, psnr=30.0, n_test=2, n_imgs=16, min_psnr=15.0,
          max_gaussians=None, test_every=8)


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
    assert not (tmp_path / "train_base.ply.tmp").exists()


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
