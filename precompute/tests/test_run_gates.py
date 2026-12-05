"""T36: godot/relight/tools/run_gates.sh - SCRIPT ERROR / formatting-error anywhere => nonzero.

Real-godot tests SKIP when the binary is absent unless REQUIRE_GODOT=1 (then they FAIL),
same semantics as require_flags.py (GODOT_BIN -> ~/godot/godot). The fake-binary test needs no godot.
"""
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from require_flags import resolve_godot, skip_godot_unless_required

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "godot" / "relight" / "tools" / "run_gates.sh"
GODOT = resolve_godot()
needs_godot = pytest.mark.skipif(
    skip_godot_unless_required(GODOT), reason="godot binary absent (set REQUIRE_GODOT=1 to fail)")


_REAL_TMP = Path(os.environ.get("TMPDIR") or "/tmp")


@pytest.fixture(autouse=True)
def _no_run_gates_dir_leak():
    """T50/A3-07: run_gates.sh keeps $TMPDIR/run_gates.XXXXXX on FAIL; no test may leave one in the real TMPDIR."""
    before = {p.name for p in _REAL_TMP.glob("run_gates.*")}
    yield
    leaked = sorted({p.name for p in _REAL_TMP.glob("run_gates.*")} - before)
    for n in leaked:
        shutil.rmtree(_REAL_TMP / n, ignore_errors=True)
    assert leaked == [], f"test leaked run_gates dirs into real TMPDIR: {leaked}"


def _run(env_extra, cwd=None):
    env = dict(os.environ)
    env.update({k: v for k, v in env_extra.items() if v is not None})
    for k, v in env_extra.items():
        if v is None:
            env.pop(k, None)  # None = ensure UNSET
    return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=env, cwd=cwd)


def _row(out, gate):
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0] == gate:
            return parts
    raise AssertionError(f"no table row for {gate}:\n{out}")


@needs_godot
def test_real_gates_pass_from_foreign_cwd(tmp_path):
    assert GODOT.exists(), "REQUIRE_GODOT=1 but godot binary missing"
    r = _run({"GODOT_BIN": str(GODOT)}, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip().splitlines()[-1] == "RUN_GATES_RESULT PASS"


@pytest.fixture(scope="session")
def _project_copy_session(tmp_path_factory):
    """ONE copy of godot/ (1.3 GB incl .godot) per session, reflinked where supported, removed on teardown."""
    base = tmp_path_factory.mktemp("godotcopy")
    dst = base / "godot"
    try:
        subprocess.run(["cp", "-a", "--reflink=auto", str(REPO / "godot"), str(dst)], check=True)
        yield dst
    finally:
        shutil.rmtree(base, ignore_errors=True)


@pytest.fixture
def project_copy(_project_copy_session):
    """Per-test view of the shared copy: smoke_test.gd is restored afterwards (success or failure)."""
    f = _project_copy_session / "relight" / "tools" / "smoke_test.gd"
    orig = f.read_bytes()
    try:
        yield _project_copy_session
    finally:
        f.write_bytes(orig)


def _inject(project, line):
    f = project / "relight" / "tools" / "smoke_test.gd"
    src = f.read_text()
    marker = "func _initialize() -> void:\n"
    assert marker in src
    f.write_text(src.replace(marker, marker + "\t" + line + "\n", 1))


@needs_godot
def test_negative_control_script_error(project_copy, tmp_path):
    assert GODOT.exists(), "REQUIRE_GODOT=1 but godot binary missing"
    _inject(project_copy, "var _x := String(5)")
    r = _run({"GODOT_BIN": str(GODOT), "GODOT_PROJECT_DIR": str(project_copy), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert r.returncode != 0, r.stdout + r.stderr
    assert r.stdout.strip().splitlines()[-1] == "RUN_GATES_RESULT FAIL"
    row = _row(r.stdout, "smoke_test")
    assert int(row[2]) >= 1, r.stdout  # SCRIPT_ERRORS column (parse error), not the exit code


@needs_godot
def test_negative_control_script_error_counted(project_copy, tmp_path):
    assert GODOT.exists(), "REQUIRE_GODOT=1 but godot binary missing"
    _inject(project_copy, "var _x: int = \"a\".to_int() + null")
    r = _run({"GODOT_BIN": str(GODOT), "GODOT_PROJECT_DIR": str(project_copy), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert r.returncode != 0, r.stdout + r.stderr
    assert int(_row(r.stdout, "smoke_test")[2]) >= 1, r.stdout


@needs_godot
def test_negative_control_formatting_error(project_copy, tmp_path):
    assert GODOT.exists(), "REQUIRE_GODOT=1 but godot binary missing"
    # literal "%g" is a PARSE error (SCRIPT ERROR); a runtime-built format string hits the engine's
    # generic "String formatting error" path instead - the class the formatting counter targets.
    _inject(project_copy, 'var _f := "%" + "g"; var _y := _f % 1.0')
    r = _run({"GODOT_BIN": str(GODOT), "GODOT_PROJECT_DIR": str(project_copy), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert r.returncode != 0, r.stdout + r.stderr
    assert int(_row(r.stdout, "smoke_test")[3]) >= 1, r.stdout


def test_fake_godot_log_scan_independent_of_exit_code(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".godot").mkdir(parents=True)
    fake = tmp_path / "fakegodot"
    fake.write_text("#!/usr/bin/env bash\necho 'SCRIPT ERROR: x'\nexit 0\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "a b", "TMPDIR": str(tmp_path)})
    assert r.returncode != 0
    assert r.stdout.strip().splitlines()[-1] == "RUN_GATES_RESULT FAIL"
    assert _row(r.stdout, "a")[1:3] == ["0", "1"]


def _fake(tmp_path, body, gates="a", extra=None):
    proj = tmp_path / "proj"
    (proj / ".godot").mkdir(parents=True, exist_ok=True)
    fake = tmp_path / "fakegodot"
    fake.write_text("#!/usr/bin/env bash\n" + body)
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    env = {"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": gates, "TMPDIR": str(tmp_path)}
    env.update(extra or {})
    return _run(env)


def _last(r):
    return r.stdout.strip().splitlines()[-1]


def test_fake_godot_clean_passes(tmp_path):
    r = _fake(tmp_path, "echo '[x] OK: fine'\nexit 0\n")
    assert r.returncode == 0 and _last(r) == "RUN_GATES_RESULT PASS"
    assert not list(tmp_path.glob("run_gates.*")), "log dir must be removed on PASS"


def test_fake_godot_clean_log_nonzero_exit_fails(tmp_path):
    r = _fake(tmp_path, "echo 'X_RESULT PASS'\nexit 3\n")
    assert r.returncode != 0 and _last(r) == "RUN_GATES_RESULT FAIL"
    row = _row(r.stdout, "a")
    assert row[1] == "3" and row[2] == "0" and row[3] == "0", r.stdout


def test_fake_godot_sigsegv_fails(tmp_path):
    r = _fake(tmp_path, "echo 'X_RESULT PASS'\nkill -SEGV $$\n")
    assert r.returncode != 0 and _last(r) == "RUN_GATES_RESULT FAIL"
    assert _row(r.stdout, "a")[1] == "139", r.stdout


def test_fake_godot_timeout_fails(tmp_path):
    r = _fake(tmp_path, "sleep 30\n", extra={"GATE_TIMEOUT": "2"})
    assert r.returncode != 0 and _last(r) == "RUN_GATES_RESULT FAIL"
    assert _row(r.stdout, "a")[1] == "124", r.stdout


def test_fake_godot_empty_log_fails(tmp_path):
    r = _fake(tmp_path, "exit 0\n")
    assert r.returncode != 0 and _last(r) == "RUN_GATES_RESULT FAIL"
    assert _row(r.stdout, "a")[4] == "0", r.stdout
    assert "logs:" in r.stdout and list(tmp_path.glob("run_gates.*")), "log dir kept on FAIL"


def test_no_gates_named_fails(tmp_path):
    r = _fake(tmp_path, "echo '[x] OK: fine'\n", gates="   ")
    assert r.returncode != 0 and _last(r) == "RUN_GATES_RESULT FAIL"
    assert "nothing ran" in r.stderr


def test_empty_gates_env_fails_nothing_ran(tmp_path):
    # T47/A2-10: GATES="" is "no gate named" = FAIL (rc 1), not a silent fallback to all six.
    r = _fake(tmp_path, "echo '[x] OK: fine'\n", gates="")
    assert r.returncode == 1 and _last(r) == "RUN_GATES_RESULT FAIL", r.stdout + r.stderr
    assert "nothing ran" in r.stderr
    assert "smoke_test" not in r.stdout


def test_default_gate_list_has_six_incl_ply_loader_gate(tmp_path):
    r = _fake(tmp_path, "echo '[x] OK: fine'\n", gates=None)
    assert r.returncode == 0, r.stdout + r.stderr
    names = [l.split()[0] for l in r.stdout.splitlines()[1:] if l.split() and l.split()[1:2] == ["0"]]
    assert names == ["smoke_test", "relight_smoke", "carpet_smoke", "splat_studio_smoke",
                     "string_guard_gate", "ply_loader_gate"], r.stdout


def test_refuses_without_dot_godot(tmp_path):
    r = _run({"GODOT_PROJECT_DIR": str(tmp_path), "GATES": "a"})
    assert r.returncode != 0
    assert ".godot" in r.stderr and "--import" in r.stderr
    assert "RUN_GATES_RESULT PASS" not in r.stdout
