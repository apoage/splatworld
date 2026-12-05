"""T51 (A3-01): run.py must work as a standalone script, exactly as documented.

T18b added an in-process `from precompute.stages.ingest import ...` to run.py; in script mode
sys.path[0] is precompute/, not the repo root, so every train_base/decompose run without ingest
died with ModuleNotFoundError while every in-process test stayed green. These tests exec run.py
as a SUBPROCESS from a cwd that is not the repo root, with PYTHONPATH unset, against a scratch
copy of the source tree (so raw/built never touch the real assets/)."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STUB = "import sys\nprint('FAKE-STAGE', sys.argv[1:])\n"


@pytest.fixture
def ws(tmp_path):
    """Scratch repo copy (source only, no tests) + a raw workspace `fake` + a foreign cwd."""
    root = tmp_path / "repo"
    shutil.copytree(os.path.join(REPO, "precompute"), root / "precompute",
                    ignore=shutil.ignore_patterns("tests", "__pycache__", "models"))
    raw = root / "assets" / "raw" / "fake"
    (raw / "colmap/dense/sparse_txt").mkdir(parents=True)
    cwd = tmp_path / "elsewhere"
    cwd.mkdir()
    return root, raw, cwd


def _run(root, cwd, *argv):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run([sys.executable, str(root / "precompute" / "run.py"), *argv],
                          cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


def _refuse(raw):
    (raw / "ingest_refused.json").write_text(json.dumps({"reasons": ["T51 fixture"]}))


@pytest.mark.parametrize("stages", ["train_base,export", "decompose,export",
                                    "train_base,decompose,export"])
@pytest.mark.parametrize("mode", ["asset", "all"])
def test_refused_ingest_message_in_script_mode(ws, stages, mode):
    root, raw, cwd = ws
    _refuse(raw)
    who = ["--asset", "fake"] if mode == "asset" else ["--all-assets"]
    r = _run(root, cwd, *who, "--stages", stages, "--gpu", "0", "--out-root", str(cwd / "out"))
    assert "ModuleNotFoundError" not in r.stderr, r.stderr
    assert r.returncode == 1, (r.returncode, r.stderr)
    assert "refusing: [fake] ingest refused this workspace" in r.stderr, r.stderr
    assert not (cwd / "out").exists()


def test_clean_workspace_proceeds_past_check(ws):
    root, raw, cwd = ws
    for s in ("train_base", "export"):
        (root / "precompute" / "stages" / f"{s}.py").write_text(STUB)
    r = _run(root, cwd, "--asset", "fake", "--stages", "train_base,export", "--gpu", "0",
             "--out-root", str(cwd / "out"))
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert r.stdout.count("FAKE-STAGE") == 2 and "ModuleNotFoundError" not in r.stderr
    r = _run(root, cwd, "--all-assets", "--stages", "train_base,export", "--gpus", "0",
             "--out-root", str(cwd / "out"))
    assert r.returncode == 0 and r.stdout.count("FAKE-STAGE") == 2, (r.stdout, r.stderr)


# ---- every documented invocation form, clean-env subprocess, up to the pre-checks --------
SMOKE_VARS = {"ASSET": "fake", "SMOKE_STEPS": "400", "SMOKE_MIN_PSNR": "12",
              "BUILT_ROOT": "OUT"}


def _documented_forms():
    forms = []
    for rel in ("README.md", "docs/pipeline.md", "precompute/smoke.sh"):
        text = open(os.path.join(REPO, rel), encoding="utf-8").read()
        text = re.sub(r"\\\n\s*(?:>\s*)?", " ", text)        # join continuations (incl. `> ` quotes)
        for line in text.splitlines():
            m = re.search(r"python precompute/run\.py (.*)", line)
            if not m:
                continue
            arg = re.split(r"\s+#|`", m.group(1))[0].strip()
            arg = re.sub(r"<[a-z_]+>|pxl_144634", "fake", arg)
            arg = re.sub(r'"?\$\{?([A-Z_]+)\}?"?', lambda g: SMOKE_VARS[g.group(1)], arg)
            forms.append((rel, shlex.split(arg)))
    return forms


def test_documented_forms_were_found():
    srcs = {rel for rel, _ in _documented_forms()}
    assert srcs == {"README.md", "docs/pipeline.md", "precompute/smoke.sh"}, srcs


@pytest.mark.parametrize("rel,argv", _documented_forms(), ids=lambda v: v if isinstance(v, str) else " ".join(v)[:60])
def test_documented_form_runs_as_script(ws, rel, argv):
    root, raw, cwd = ws
    # --help: argparse exit, proves the script itself starts with no PYTHONPATH
    h = _run(root, cwd, "--help")
    assert h.returncode == 0 and "--stages" in h.stdout, h.stderr
    stages = argv[argv.index("--stages") + 1].split(",") if "--stages" in argv else ["all"]
    if "all" in stages or "ingest" in stages or not {"train_base", "decompose"} & set(stages) \
            or "--help" in argv:
        return                                   # would launch real work; --help covered it
    _refuse(raw)
    argv = [a.replace("OUT", str(cwd / "out")) if a == "OUT" else a for a in argv]
    r = _run(root, cwd, *argv)
    assert "ModuleNotFoundError" not in r.stderr, r.stderr
    assert r.returncode == 1 and "ingest refused this workspace" in r.stderr, (argv, r.stderr)
