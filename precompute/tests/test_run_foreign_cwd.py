"""T56 (A4-01): run.py pre-checks and stage children must see the SAME directory.

Stage children run with cwd=REPO, so a RELATIVE --out-root resolved against the caller's cwd
by the pre-checks (lone-export overwrite guard) but against REPO by the child let a lone
`export` from a foreign cwd bypass the guard. Decision: every user path argument is resolved
ONCE, relative to the CALLER's cwd, to an absolute path; guard and children get that path.
Fixtures live under tmp_path only; subprocess.run is faked (no stage ever starts)."""
import hashlib
import json
import os
import sys

import pytest

from precompute import run


class _Done:
    returncode = 0


def _md5s(d):
    return {p.name: hashlib.md5(p.read_bytes()).hexdigest() for p in sorted(d.iterdir())}


@pytest.fixture
def env(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(run.subprocess, "run",
                        lambda cmd, env=None, cwd=None: calls.append(list(cmd)) or _Done())
    raw = tmp_path / "raw"
    (raw / "hero" / "colmap/dense/sparse_txt").mkdir(parents=True)
    monkeypatch.setattr(run, "RAW", str(raw))
    foreign = tmp_path / "elsewhere"
    foreign.mkdir()
    out = tmp_path / "work" / "built"
    out.parent.mkdir()

    def fixture(asset, relightable):
        d = out / asset
        d.mkdir(parents=True)
        (d / "asset.vply").write_bytes(b"HERO")
        (d / "metrics_export.json").write_text(json.dumps({"decompose_mode": relightable}))
        if relightable:
            (d / "asset_env_sh.json").write_text("{}")
        return d

    def go(cwd, *argv):
        monkeypatch.chdir(cwd)
        monkeypatch.setattr(sys, "argv", ["run.py", *argv])
        with pytest.raises(SystemExit) as ei:
            run.main()
        return ei.value.code

    return type("E", (), dict(calls=calls, foreign=foreign, out=out, root=tmp_path / "work",
                              fixture=staticmethod(fixture), go=staticmethod(go)))


def test_pin_foreign_cwd_relative_out_root_lone_export_refused(env):
    # PIN (green on pre-T56 main too: the guard always looked at the caller's cwd); not an A4-01 reproducer.
    d = env.fixture("hero", relightable=True)
    before = _md5s(d)
    # relative path valid from env.root, caller cwd = env.root (NOT the repo root)
    code = env.go(env.root, "--asset", "hero", "--stages", "export", "--out-root", "built")
    assert isinstance(code, str) and "refusing: [hero]" in code
    assert env.calls == []                      # no export child started
    assert _md5s(d) == before


def test_repo_root_cwd_still_refuses(env, monkeypatch):
    d = env.fixture("hero", relightable=True)
    monkeypatch.setattr(run, "REPO", str(env.root))
    code = env.go(env.root, "--asset", "hero", "--stages", "export", "--out-root", "built")
    assert isinstance(code, str) and "refusing" in code
    assert env.calls == [] and (d / "asset_env_sh.json").exists()


def test_foreign_cwd_relative_neutral_runs_child_with_absolute_path(env):
    env.fixture("hero", relightable=False)
    code = env.go(env.root, "--asset", "hero", "--stages", "export", "--out-root", "built")
    assert code == 0
    (argv,) = env.calls
    built = os.path.join(str(env.out), "hero")
    assert argv[argv.index("--in") + 1] == os.path.join(built, "train_base.ply")
    assert argv[argv.index("--out") + 1] == os.path.join(built, "asset.vply")
    assert all(not a.startswith("built") for a in argv)


def test_pin_all_assets_listing_guard_uses_caller_dir(env):
    # PIN (green on pre-T56 main too): guard half only; the child half is the next test.
    d = env.fixture("hero", relightable=True)
    code = env.go(env.root, "--all-assets", "--stages", "export", "--out-root", "built")
    assert isinstance(code, str) and "refusing: [hero]" in code
    assert env.calls == [] and (d / "asset_env_sh.json").exists()


def test_all_assets_neutral_child_argv_is_absolute_from_foreign_cwd(env):
    """R63 M8: --all-assets must hand the CHILD the absolute built dir too (guard abs, child
    relative reintroduced A4-01 on this path)."""
    env.fixture("hero", relightable=False)
    code = env.go(env.root, "--all-assets", "--stages", "export", "--out-root", "built")
    assert code == 0
    (argv,) = env.calls
    built = os.path.join(str(env.out), "hero")
    assert argv[argv.index("--in") + 1] == os.path.join(built, "train_base.ply")
    assert argv[argv.index("--out") + 1] == os.path.join(built, "asset.vply")
    assert all(not a.startswith("built") for a in argv)


def test_whitespace_only_out_root_rejected(env):
    code = env.go(env.root, "--asset", "hero", "--stages", "export", "--out-root", "  ")
    assert isinstance(code, str) and "must not be empty" in code


def test_neutral_bypass_unchanged(env):
    env.fixture("hero", relightable=True)
    code = env.go(env.root, "--asset", "hero", "--stages", "export", "--out-root", "built",
                  "--neutral")
    assert code == 0
    (argv,) = env.calls
    assert argv[argv.index("--out") + 1] == os.path.join(str(env.out), "hero", "asset.vply")


def test_empty_out_root_still_rejected(env):
    code = env.go(env.root, "--asset", "hero", "--stages", "export", "--out-root", "")
    assert isinstance(code, str) and "must not be empty" in code


def test_relative_video_resolved_against_caller_cwd(env):
    vid = env.root / "clip.mp4"
    env.root.mkdir(exist_ok=True)
    vid.write_bytes(b"x")
    code = env.go(env.root, "--asset", "hero", "--stages", "ingest", "--video", "clip.mp4",
                  "--out-root", "built")
    assert code == 0
    (argv,) = env.calls
    assert argv[argv.index("--video") + 1] == str(vid)


def test_guard_and_child_see_same_dir_from_foreign_cwd(env, monkeypatch):
    """The TRUE A4-01 reproducer (red on pre-T56 main). The scenario: hero lives under REPO/built; caller (foreign cwd) passes the
    relative `built`. A child spawned with cwd=REPO resolves argv against REPO, so its
    resolved --out must be exactly the directory the guard inspected (the caller's)."""
    repo = env.root / "repo"
    hero = repo / "built" / "hero"
    hero.mkdir(parents=True)
    (hero / "asset.vply").write_bytes(b"HERO")
    (hero / "asset_env_sh.json").write_text("{}")
    before = _md5s(hero)
    monkeypatch.setattr(run, "REPO", str(repo))
    resolved = []

    def fake(cmd, env=None, cwd=None):
        resolved.append(os.path.normpath(os.path.join(cwd, cmd[cmd.index("--out") + 1])))
        return _Done()

    monkeypatch.setattr(run.subprocess, "run", fake)
    env.go(env.foreign, "--asset", "hero", "--stages", "export", "--out-root", "built")
    assert resolved == [str(env.foreign / "built" / "hero" / "asset.vply")]
    assert _md5s(hero) == before and (hero / "asset_env_sh.json").exists()
