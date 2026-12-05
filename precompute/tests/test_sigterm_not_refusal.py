"""R46-02: SIGTERM during the decompose publish is a TERMINATION (rc 143), never a gate refusal:
no metrics_decompose_refused.json, no `REFUSED` text, prior shipped files intact, no tmp left."""
import hashlib
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from precompute.core import ply_io

REPO = Path(__file__).resolve().parents[2]

_SCRIPT = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, sys.argv[1])
    from precompute.stages import decompose

    d = sys.argv[2]

    def slow_finalize(*, publisher, **kw):
        def w(tmp):
            with open(tmp, "wb") as f:
                f.write(b"partial")
                f.flush()
                print("READY", flush=True)
                time.sleep(60)
        publisher.stage_with(d + "/decompose.ply", w)

    decompose.finalize_decompose = slow_finalize
    decompose.persist_metrics_and_finalize(
        metrics={"psnr": 30.0}, metrics_ok_path=d + "/metrics_decompose.json",
        metrics_refused_path=d + "/metrics_decompose_refused.json", finalize_kwargs={})
""")


def test_terminated_is_a_systemexit_143():
    assert issubclass(ply_io.Terminated, SystemExit)
    assert ply_io.Terminated(143).code == 143


def test_sigterm_during_decompose_publish_is_not_a_refusal(tmp_path):
    ply = tmp_path / "decompose.ply"
    met = tmp_path / "metrics_decompose.json"
    ply.write_bytes(b"PRIOR-PLY")
    met.write_text('{"prior": true}')
    before = (ply.read_bytes(), met.read_bytes())
    p = subprocess.Popen([sys.executable, "-I", "-c", _SCRIPT, str(REPO), str(tmp_path)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "READY"
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=60)
    assert p.returncode == 143, (p.returncode, out, err)
    assert "REFUSED" not in out + err
    assert not (tmp_path / "metrics_decompose_refused.json").exists()
    assert (ply.read_bytes(), met.read_bytes()) == before
    assert [n.name for n in tmp_path.iterdir() if n.name.endswith(".tmp")] == []
