"""Repo hygiene (A2-04 + perf-target wording).

* no tracked file is a symlink (git mode 120000): worktree setup symlinks datasets/ etc.,
  and `git add -A` must never be able to commit one.
* every ignored DATA directory is ignored whether it is a directory OR a symlink
  (`foo/` only matches directories). Checked in a scratch repo under $TMPDIR/tmp_path.
* CLAUDE.md perf-target sentence (owner decision 2026-12-06) is pinned.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# directories ignored in .gitignore that could be symlinked into a worktree
IGNORED_DIRS = ["datasets", ".smoke", ".perf", "scaffold", ".claude", ".venv", "venv",
                "godot/.godot", "godot/shots", "assets/synthetic"]


def _git(*a, cwd=ROOT, check=True):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=check)


def test_no_tracked_symlinks():
    out = _git("ls-files", "-s").stdout.splitlines()
    links = [l for l in out if l.startswith("120000")]
    assert links == []


@pytest.mark.parametrize("name", IGNORED_DIRS)
@pytest.mark.parametrize("kind", ["dir", "symlink"])
def test_data_dirs_ignored_as_dir_or_symlink(tmp_path, name, kind):
    repo = tmp_path / "scratch"
    repo.mkdir()
    _git("init", "-q", cwd=repo)
    shutil.copy(ROOT / ".gitignore", repo / ".gitignore")
    target = repo / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if kind == "dir":
        target.mkdir()
        (target / "f").write_text("x")
        probe = name + "/f"
    else:
        real = tmp_path / "real_target"
        real.mkdir(exist_ok=True)
        target.symlink_to(real)
        probe = name
    r = _git("check-ignore", "-q", probe, cwd=repo, check=False)
    assert r.returncode == 0, f"{probe} ({kind}) not ignored"


def test_claude_md_perf_target_pinned():
    s = (ROOT / "CLAUDE.md").read_text()
    assert ("Target 60 fps @ 1080p with as many visible splats as possible" in s)
    assert "docs/2026-07-18-perf-3b-findings.md" in s
    assert "1.45M" in s and "277 fps" in s
    assert "≤ 1.5 M visible splats" not in s
