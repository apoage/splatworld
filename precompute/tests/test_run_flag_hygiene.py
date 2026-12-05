"""T61 (A5-05/06/10/13): run.py flag hygiene + ingest --workspace path agreement + M1 doc recipe.

All fixtures under tmp_path; subprocess.run is faked everywhere (no stage/child ever starts);
nothing here touches assets/raw, assets/built or datasets."""
import os
import re
import subprocess
import sys

import pytest

from precompute import run
from precompute.stages import ingest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _Done:
    returncode = 0
    stdout = ""


@pytest.fixture
def env(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(run.subprocess, "run",
                        lambda cmd, env=None, cwd=None: calls.append(list(cmd)) or _Done())
    raw = tmp_path / "raw"
    for n in ("aa", "cc"):
        (raw / n / "colmap/dense/sparse_txt").mkdir(parents=True)
    monkeypatch.setattr(run, "RAW", str(raw))
    out = tmp_path / "out"

    def go(*argv):
        monkeypatch.setattr(sys, "argv", ["run.py", *argv, "--out-root", str(out)])
        with pytest.raises(SystemExit) as ei:
            run.main()
        return ei.value.code

    return type("E", (), dict(calls=calls, raw=raw, out=out, go=staticmethod(go)))


# ---- A5-05 ----
@pytest.mark.parametrize("extra", [[], ["--neutral"]])
def test_asset_and_all_assets_are_mutually_exclusive(env, capsys, extra):
    rc = env.go("--asset", "aa", "--all-assets", "--stages", "export", *extra)
    err = capsys.readouterr().err
    assert rc == 2
    assert "--asset" in err and "--all-assets" in err and "not allowed with" in err
    assert env.calls == [], "no child may start when the flags conflict"


def test_all_assets_alone_still_runs(env):
    assert env.go("--all-assets", "--stages", "export", "--neutral") == 0
    assert len(env.calls) == 2


# ---- A5-13 ----
@pytest.mark.parametrize("bad", ["/abs/x", "/", "..", ".", "../x", "a/../../x", "assets/raw/../x",
                                 "assets/raw//abs", "x/y", "a\\..\\b", "assets/raw/", "assets/raw", "  "])
def test_asset_must_be_a_bare_name(env, monkeypatch, bad):
    monkeypatch.setattr(sys, "argv", ["run.py", "--asset", bad, "--stages", "export", "--neutral",
                                      "--out-root", str(env.out)])
    with pytest.raises(SystemExit) as ei:
        run.main()
    assert "bare asset name" in str(ei.value.code), ei.value.code
    assert env.calls == []


@pytest.mark.parametrize("ok,bare", [("aa", "aa"), ("assets/raw/aa", "aa"), ("assets/raw/aa/", "aa"),
                                     ("/home/u/repo/assets/raw/aa", "aa"), ("assets\\raw\\aa", "aa")])
def test_accepted_spellings_unchanged(env, ok, bare):
    assert env.go("--asset", ok, "--stages", "export", "--neutral") == 0
    assert any(os.path.join(str(env.out), bare, "asset.vply") in c for c in env.calls)


# ---- A5-10 ----
def test_ingest_relative_workspace_resolved_once(monkeypatch, tmp_path):
    """Children run cwd=REPO; a relative --workspace must be made absolute against the CALLER's cwd."""
    foreign = tmp_path / "elsewhere"
    foreign.mkdir()
    monkeypatch.chdir(foreign)
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    seen = []

    def fake_run(cmd, tail=8):
        seen.append(list(cmd))
        raise RuntimeError("stop after the first child")

    monkeypatch.setattr(ingest, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["ingest", "--asset", "a5", "--workspace", "ws_rel",
                                      "--video", str(clip), "--fps", "2"])
    with pytest.raises(RuntimeError):
        ingest.main()
    imgs = [a for a in seen[0] if a.endswith("frame_%04d.jpg")]
    assert imgs and os.path.isabs(imgs[0]), seen[0]
    assert imgs[0] == str(foreign / "ws_rel" / "images" / "frame_%04d.jpg")
    assert (foreign / "ws_rel" / "images").is_dir()


# ---- A5-06 ----
def _real_names():
    d = os.path.join(REPO, "assets", "built")
    names = set(os.listdir(d)) if os.path.isdir(d) else set()
    tracked = subprocess.run(["git", "ls-files", "assets/built"], cwd=REPO, capture_output=True,
                             text=True, timeout=30).stdout.split()
    names |= {p.split("/")[2] for p in tracked if p.count("/") >= 3}
    return {n for n in names if not n.startswith(".")}


def _tracked_docs():
    out = subprocess.run(["git", "ls-files", "-z", "*.md"], cwd=REPO, capture_output=True, text=True,
                         timeout=30).stdout.split("\0")
    return [p for p in out if p and not p.startswith(("orch/", "datasets/"))]


def _commands(text):
    # join backslash continuations, then yield each run.py command line
    text = re.sub(r"\\\s*\n[\s>]*", " ", text)
    for line in text.splitlines():
        if "run.py" in line and "--neutral" in line:
            yield line


def test_real_name_set_is_nonempty():
    assert {"pxl_144634", "pxl_131945"} <= _real_names()


def test_no_doc_neutral_on_real_asset_without_out_root():
    names = _real_names()
    bad = []
    for rel in _tracked_docs():
        text = open(os.path.join(REPO, rel), encoding="utf-8").read()
        for cmd in _commands(text):
            if any(re.search(rf"--asset\s+{re.escape(n)}\b", cmd) for n in names) and "--out-root" not in cmd:
                bad.append((rel, cmd.strip()))
    assert not bad, bad


def test_m1_recipe_defaults_to_scratch_and_spells_out_the_loss():
    t = re.sub(r"[\s>]+", " ", open(os.path.join(REPO, "docs/pipeline.md"), encoding="utf-8").read())
    i = t.index("### Reproduce M1")
    blk = t[i:t.index("Fresh clip (no raw workspace yet)", i)]
    assert "--out-root .smoke/built" in blk
    assert "567 MB" in blk and "asset_env_sh.json" in blk and "untracked" in blk
