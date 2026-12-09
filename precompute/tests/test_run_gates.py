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
    (proj / "relight" / "tools").mkdir(parents=True, exist_ok=True)   # smoke_test's DEFAULT_ASSET must parse (F2)
    (proj / "relight" / "tools" / "smoke_test.gd").write_text('const DEFAULT_ASSET := "res://gs_assets/x.ply"\n')
    (proj / "gs_assets").mkdir(exist_ok=True)
    (proj / "gs_assets" / "x.ply").write_text("ply")
    fake = tmp_path / "fakegodot"
    # a successful `--import` leaves a .import with dest_files (R72-1 checks that, as real godot does)
    imp = ('case " $* " in *" --import "*) printf \'[deps]\\ndest_files=["res://.godot/imported/x.res"]\\n\' > '
           f'"{proj}/gs_assets/x.ply.import"; exit 0;; esac\n')
    fake.write_text("#!/usr/bin/env bash\n" + imp + body)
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


# ---------------------------------------------------------------------------
# T62 A5-15: ambient test knobs must not change gate verdicts; GATE_TIMEOUT must stay a real bound.
# A5-16: smoke_test must exercise the IMPORTER (fresh import), not the cached .res.
# ---------------------------------------------------------------------------
# every gate-override env var read by the six default gates' scripts (godot/relight/tools/{smoke_test,
# relight_smoke,carpet_smoke}.gd + relight_env_sh.gd; splat_studio_smoke / string_guard_gate /
# ply_loader_gate read none) plus the other RELIGHT_* knobs of the wider tools directory.
GATE_KNOBS = ["SMOKE_ASSET", "SMOKE_MIN_COUNT", "RELIGHT_NO_ENV_SH", "CARPET_SMOKE_EMITTED_JSON",
              "CARPET_SMOKE_EXPECT_GODOT_POS", "RELIGHT_ASSET", "RELIGHT_LUMA_FLOOR"]

_LEAK_FAKE = r"""
for v in %s; do
  if [ -n "${!v+x}" ]; then echo "LEAK: $v=${!v}"; exit 7; fi
done
echo '[x] OK: clean env'
""" % " ".join(GATE_KNOBS)


@pytest.mark.parametrize("knob", GATE_KNOBS)
def test_ambient_gate_knob_does_not_reach_the_gates(tmp_path, knob):
    # The fake godot FAILS if the knob is set in its environment; a caller exporting the knob must
    # still get a PASS because run_gates.sh scrubs it for the gates it runs.
    r = _fake(tmp_path, _LEAK_FAKE, gates="a b", extra={knob: "1"})
    assert r.returncode == 0, f"{knob} leaked into the gate env:\n{r.stdout}{r.stderr}"
    assert _last(r) == "RUN_GATES_RESULT PASS"


@pytest.mark.parametrize("bad", ["0", "-5", "abc", "", "1.5"])
def test_non_positive_gate_timeout_is_rejected(tmp_path, bad):
    r = _fake(tmp_path, "echo '[x] OK: fine'\n", extra={"GATE_TIMEOUT": bad})
    assert r.returncode == 2, r.stdout + r.stderr
    assert "GATE_TIMEOUT" in r.stderr
    assert _last(r) == "RUN_GATES_RESULT FAIL"


def test_gates_glob_is_not_expanded(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    for n in ("alpha", "beta", "gamma"):
        (cwd / n).write_text("")
    proj = tmp_path / "proj"
    (proj / ".godot").mkdir(parents=True)
    fake = tmp_path / "fakegodot"
    fake.write_text("#!/usr/bin/env bash\necho '[x] OK: fine'\n")
    fake.chmod(0o755)
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "*", "TMPDIR": str(tmp_path)}, cwd=cwd)
    rows = [l.split()[0] for l in r.stdout.splitlines()[1:] if l.split() and l.split()[1:2] == ["0"]]
    assert rows == ["*"], r.stdout


def _import_fake_project(tmp_path):
    """Project with a cached import of the default smoke_test asset + a fake godot that logs calls and
    only 'passes' smoke_test when the cached .res is gone (i.e. a fresh import was forced)."""
    proj = tmp_path / "proj"
    imp = proj / ".godot" / "imported"
    imp.mkdir(parents=True)
    (proj / "gs_assets").mkdir()
    (proj / "relight" / "tools").mkdir(parents=True)
    (proj / "relight" / "tools" / "smoke_test.gd").write_text(
        'const DEFAULT_ASSET := "res://gs_assets/cactus_142k.ply"\n')
    (proj / "gs_assets" / "cactus_142k.ply").write_text("ply")
    (imp / "cactus_142k.ply-abc.res").write_text("stale")
    (imp / "cactus_142k.ply-abc.md5").write_text("md5")
    (imp / "unrelated.ply-def.res").write_text("keep")
    (proj / "gs_assets" / "cactus_142k.ply.import").write_text(
        '[remap]\npath="res://.godot/imported/cactus_142k.ply-abc.res"\n\n[deps]\n'
        'source_file="res://gs_assets/cactus_142k.ply"\n'
        'dest_files=["res://.godot/imported/cactus_142k.ply-abc.res"]\n')
    log = tmp_path / "calls.log"
    fake = tmp_path / "fakegodot"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        f'LOG="{log}"; IMP="{imp}"\n'
        'case " $* " in *" --import "*) echo "IMPORT" >> "$LOG"; '
        '[ "${FAKE_IMPORT_FAILS:-}" = "1" ] || { echo regenerated > "$IMP/cactus_142k.ply-abc.res"; '
        f'printf \'[deps]\\ndest_files=["res://.godot/imported/cactus_142k.ply-abc.res"]\\n\' > "{proj}/gs_assets/cactus_142k.ply.import"; }}; exit 0;; esac\n'
        'echo "RUN $*" >> "$LOG"\n'
        'if [ -e "$IMP/cactus_142k.ply-abc.res" ] && [ "$(cat "$IMP/cactus_142k.ply-abc.res")" = "stale" ]; then '
        'echo "STALE CACHE USED"; echo SMOKE_RESULT PASS; exit 0; fi\n'
        '[ -e "$IMP/cactus_142k.ply-abc.res" ] || { echo "SMOKE_RESULT FAIL"; exit 1; }\n'
        'echo SMOKE_RESULT PASS\n')
    fake.chmod(0o755)
    return proj, fake, log, imp


def test_smoke_test_gate_forces_fresh_import(tmp_path):
    proj, fake, log, imp = _import_fake_project(tmp_path)
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert r.returncode == 0, r.stdout + r.stderr
    calls = log.read_text().splitlines()
    assert calls[0] == "IMPORT" and calls[1].startswith("RUN "), calls
    assert (imp / "unrelated.ply-def.res").read_text() == "keep"      # only the checked asset's cache is dropped
    assert (imp / "cactus_142k.ply-abc.res").read_text().strip() == "regenerated"


def test_failed_reimport_means_gate_fails(tmp_path):
    proj, fake, log, imp = _import_fake_project(tmp_path)
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "smoke_test",
              "TMPDIR": str(tmp_path), "FAKE_IMPORT_FAILS": "1"})
    assert r.returncode != 0, r.stdout + r.stderr
    assert _last(r) == "RUN_GATES_RESULT FAIL"


def test_other_gates_do_not_trigger_the_reimport(tmp_path):
    proj, fake, log, imp = _import_fake_project(tmp_path)
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "relight_smoke", "TMPDIR": str(tmp_path)})
    assert "IMPORT" not in log.read_text()
    assert (imp / "cactus_142k.ply-abc.res").read_text() == "stale"


def test_fresh_import_also_removes_the_import_file_itself(tmp_path):
    """R69-F1: a failed import leaves a valid=false .import with no dest_files; deleting only dest_files
    would then never heal. The .import file itself must be gone before --import runs."""
    proj, fake, log, imp = _import_fake_project(tmp_path)
    imp_file = proj / "gs_assets" / "cactus_142k.ply.import"
    seen = tmp_path / "had_import.txt"
    body = fake.read_text().replace(
        'case " $* " in *" --import "*) echo "IMPORT" >> "$LOG"; ',
        f'case " $* " in *" --import "*) echo "IMPORT" >> "$LOG"; '
        f'[ -e "{imp_file}" ] && echo yes > "{seen}" || echo no > "{seen}"; ')
    fake.write_text(body)
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert seen.read_text().strip() == "no", r.stdout + r.stderr


def test_unparsable_default_asset_fails_run_not_false_green(tmp_path):
    """R69-F2: if the fresh import cannot be set up (DEFAULT_ASSET no longer parses), the run must FAIL
    and say so on stdout, even though the (stale-cache) gate itself would print PASS."""
    proj, fake, log, imp = _import_fake_project(tmp_path)
    (proj / "relight" / "tools" / "smoke_test.gd").write_text(
        'const DEFAULT_ASSET: String = "res://gs_assets/cactus_142k.ply"\n')
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert r.returncode != 0, r.stdout + r.stderr
    assert _last(r) == "RUN_GATES_RESULT FAIL"
    assert "fresh import" in r.stdout and "DEFAULT_ASSET" in r.stdout, r.stdout


def test_import_command_failure_fails_run_with_stdout_report(tmp_path):
    proj, fake, log, imp = _import_fake_project(tmp_path)
    body = fake.read_text().replace('exit 0;; esac', 'exit 7;; esac', 1)
    fake.write_text(body)
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert r.returncode != 0, r.stdout + r.stderr
    assert _last(r) == "RUN_GATES_RESULT FAIL"
    assert "fresh import" in r.stdout, r.stdout


@needs_godot
def test_broken_gdgs_decoder_fails_then_restored_decoder_passes(project_copy, tmp_path):
    """A5-16 mutation proof on a scratch copy: a GDGS importer that always errors must FAIL the gate even
    though a valid cached .res exists; and (R69-F1) once the decoder is restored the SAME project must
    PASS again - a failed import may not leave the project poisoned."""
    assert GODOT.exists(), "REQUIRE_GODOT=1 but godot binary missing"
    plug = project_copy / "addons" / "gdgs" / "importers" / "gaussian_import_plugin.gd"
    orig = plug.read_bytes()
    marker = "func _decode_source(source_file: String) -> Dictionary:\n"
    src = orig.decode()
    assert marker in src
    env = {"GODOT_BIN": str(GODOT), "GODOT_PROJECT_DIR": str(project_copy), "GATES": "smoke_test"}
    try:
        plug.write_text(src.replace(
            marker, marker + '\treturn {"ok": false, "error": ERR_CANT_OPEN, "message": "mutated decoder"}\n', 1))
        r = _run({**env, "TMPDIR": str(tmp_path)})
        assert r.returncode != 0, r.stdout + r.stderr
        assert _last(r) == "RUN_GATES_RESULT FAIL"
    finally:
        plug.write_bytes(orig)
    r = _run({**env, "TMPDIR": str(tmp_path)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert _last(r) == "RUN_GATES_RESULT PASS"


def test_computed_string_default_asset_fails_run_not_false_green(tmp_path):
    """R72-1: `"res://gs_assets/" + "cactus_142k.ply"` makes the sed capture only the prefix; the resolved
    path is a directory, not a regular file, so no fresh import can be set up -> the run must FAIL."""
    proj, fake, log, imp = _import_fake_project(tmp_path)
    (proj / "relight" / "tools" / "smoke_test.gd").write_text(
        'const DEFAULT_ASSET := "res://gs_assets/" + "cactus_142k.ply"\n')
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert r.returncode != 0, r.stdout + r.stderr
    assert _last(r) == "RUN_GATES_RESULT FAIL"
    assert "fresh import" in r.stdout, r.stdout


def test_default_asset_missing_source_file_fails_run(tmp_path):
    proj, fake, log, imp = _import_fake_project(tmp_path)
    (proj / "gs_assets" / "cactus_142k.ply").unlink()
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert r.returncode != 0, r.stdout + r.stderr
    assert "fresh import" in r.stdout, r.stdout


def test_import_that_leaves_no_dest_files_fails_run(tmp_path):
    """R72-1: --import exits 0 but the .import is absent / has no dest_files (nothing was imported)."""
    proj, fake, log, imp = _import_fake_project(tmp_path)
    body = fake.read_text().replace('exit 0;; esac', 'rm -f "' + str(proj) + '/gs_assets/cactus_142k.ply.import"; exit 0;; esac', 1)
    fake.write_text(body)
    r = _run({"GODOT_BIN": str(fake), "GODOT_PROJECT_DIR": str(proj), "GATES": "smoke_test", "TMPDIR": str(tmp_path)})
    assert r.returncode != 0, r.stdout + r.stderr
    assert "fresh import" in r.stdout and "dest_files" in r.stdout, r.stdout


@needs_godot
def test_computed_string_const_plus_broken_decoder_fails_real_godot(project_copy, tmp_path):
    """R72-1 on a real project copy: the retyped const must not silently disable the fresh import."""
    assert GODOT.exists(), "REQUIRE_GODOT=1 but godot binary missing"
    plug = project_copy / "addons" / "gdgs" / "importers" / "gaussian_import_plugin.gd"
    orig = plug.read_bytes()
    marker = "func _decode_source(source_file: String) -> Dictionary:\n"
    src = orig.decode()
    assert marker in src
    gate = project_copy / "relight" / "tools" / "smoke_test.gd"
    gsrc = gate.read_text()
    old = 'const DEFAULT_ASSET := "res://gs_assets/cactus_142k.ply"'
    assert old in gsrc
    env = {"GODOT_BIN": str(GODOT), "GODOT_PROJECT_DIR": str(project_copy), "GATES": "smoke_test"}
    try:
        gate.write_text(gsrc.replace(old, 'const DEFAULT_ASSET := "res://gs_assets/" + "cactus_142k.ply"', 1))
        plug.write_text(src.replace(
            marker, marker + '\treturn {"ok": false, "error": ERR_CANT_OPEN, "message": "mutated decoder"}\n', 1))
        r = _run({**env, "TMPDIR": str(tmp_path)})
        assert r.returncode != 0, r.stdout + r.stderr
        assert _last(r) == "RUN_GATES_RESULT FAIL"
    finally:
        plug.write_bytes(orig)
        gate.write_text(gsrc)
    # heal: restored decoder + original const on the same copy passes again
    r = _run({**env, "TMPDIR": str(tmp_path)})
    assert r.returncode == 0, r.stdout + r.stderr
