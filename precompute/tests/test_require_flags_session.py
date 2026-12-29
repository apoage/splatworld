"""T48: any REQUIRE_* flag turns ANY skipped test into a nonzero session exit.

Subprocess pytest runs on tiny temp test files (NOT the repo suite). The real conftest.py and
require_flags.py are copied next to them so the hook under test is the real one. Every subprocess
sets PYTHONDONTWRITEBYTECODE and runs with cwd/rootdir on tmp_path, so nothing is written into
the real tests dir.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import conftest as real_conftest
import require_flags

HERE = Path(__file__).resolve().parent
FLAGS = ("REQUIRE_BLENDER", "REQUIRE_GODOT", "REQUIRE_CUDA")
# T73: every subprocess pytest below is bounded (these runs touch tiny temp files; a hang is RED, not a
# frozen lease). subprocess.run(timeout=) kills the child and raises TimeoutExpired -> the test fails.
RUN_TIMEOUT_S = 120

IMPORTORSKIP = (
    "import pytest\n"
    "def test_a():\n"
    "    pytest.importorskip('nonexistent_module_xyz')\n")
PLAINSKIP = "import pytest\ndef test_b():\n    pytest.skip('because-reasons')\n"
PASSING = "def test_ok():\n    assert True\n"
MODULE_SKIP = "import pytest\npytest.importorskip('nonexistent_module_xyz')\ndef test_z():\n    pass\n"


def _setup(tmp_path, files, conftest_edit=None):
    src = (HERE / "conftest.py").read_text()
    if conftest_edit:
        old, new = conftest_edit
        assert old in src
        src = src.replace(old, new)
    (tmp_path / "conftest.py").write_text(src)
    shutil.copy(HERE / "require_flags.py", tmp_path / "require_flags.py")
    for name, body in files.items():
        (tmp_path / name).write_text(body)


def _pytest(tmp_path, args=(), flags=None, conftest_edit=None, files=None):
    if files is not None:
        _setup(tmp_path, files, conftest_edit)
    env = {k: v for k, v in os.environ.items() if k not in FLAGS}
    env.update(flags or {})
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # -q/-rs are registered by the terminal plugin: with `-p no:terminal` they are usage errors (rc 4)
    quiet = [] if "no:terminal" in args else ["-q", "-rs"]
    cmd = [sys.executable, "-m", "pytest", *quiet, "-p", "no:cacheprovider",
           "--rootdir", str(tmp_path), *args]
    if "--co" not in args and not any(a.endswith(".py") for a in args):
        cmd.append(str(tmp_path))
    return subprocess.run(cmd, cwd=tmp_path, env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=RUN_TIMEOUT_S)


def _run(tmp_path, body, args=(), **flags):
    return _pytest(tmp_path, args, flags, files={"test_tmp_case.py": body})


def _out(r):
    return r.stdout + r.stderr


def test_a_flag_unset_skip_is_allowed(tmp_path):
    r = _run(tmp_path, PLAINSKIP)
    assert r.returncode == 0, _out(r)


@pytest.mark.parametrize("flag", FLAGS)
def test_b_each_flag_alone_importorskip_fails_and_names_nodeid(tmp_path, flag):
    """T73: each REQUIRE_* flag by ITSELF (the other two unset) turns an importorskip into a failure."""
    r = _run(tmp_path, IMPORTORSKIP, **{flag: "1"})
    assert r.returncode != 0, _out(r)
    assert "test_tmp_case.py::test_a" in _out(r) and "nonexistent_module_xyz" in _out(r)


@pytest.mark.parametrize("flag", FLAGS)
def test_b0_pytest_helper_gives_the_child_exactly_one_flag(tmp_path, monkeypatch, flag):
    """T74: the "flag alone" tests rest on _pytest() stripping the OTHER two flags from the child env even
    when the parent has them set (replaces an always-true assert)."""
    for k in FLAGS:
        monkeypatch.setenv(k, "1")
    others = [k for k in FLAGS if k != flag]
    body = ("import os\n"
            "def test_env():\n"
            f"    assert os.environ.get({flag!r}) == '1'\n"
            f"    assert not any(k in os.environ for k in {others!r})\n")
    r = _run(tmp_path, body, **{flag: "1"})
    assert r.returncode == 0, _out(r)
    assert "1 passed" in r.stdout, _out(r)


@pytest.mark.parametrize("flag", FLAGS)
def test_c_each_flag_alone_plain_skip_fails(tmp_path, flag):
    r = _run(tmp_path, PLAINSKIP, **{flag: "1"})
    assert r.returncode != 0, _out(r)
    assert "test_tmp_case.py::test_b" in _out(r) and "because-reasons" in _out(r)


def test_c2_module_level_skip_beside_passing_test_fails_and_is_named(tmp_path):
    """A2-11 headline: module-level importorskip inside a suite that otherwise passes."""
    files = {"test_tmp_case.py": MODULE_SKIP, "test_other_pass.py": PASSING}
    r = _pytest(tmp_path, flags={"REQUIRE_CUDA": "1"}, files=files)
    assert r.returncode == 1, _out(r)
    assert "SKIPPED-UNDER-REQUIRE test_tmp_case.py" in r.stdout, _out(r)


def test_f_deselected_tests_are_not_skips(tmp_path):
    files = {"test_tmp_case.py": "def test_keep_a():\n    pass\ndef test_drop():\n    pass\n",
             "test_other_pass.py": "def test_keep_b():\n    pass\n"}
    r = _pytest(tmp_path, args=("-k", "keep"), flags={"REQUIRE_CUDA": "1"}, files=files)
    assert r.returncode == 0, _out(r)
    assert "deselected" in r.stdout, _out(r)


def test_g_only_exit_status_zero_is_promoted(tmp_path):
    # module-skip-only: pytest says 5 (no tests collected); must stay 5, not become 1
    r = _run(tmp_path, "import pytest\npytest.importorskip('nonexistent_module_xyz')\n",
             REQUIRE_CUDA="1")
    assert r.returncode == 5, _out(r)
    # fail + skip: stays 1 (already failing)
    r = _run(tmp_path, PLAINSKIP + "def test_f():\n    assert False\n", REQUIRE_CUDA="1")
    assert r.returncode == 1, _out(r)
    # usage error: stays 4
    r = _run(tmp_path, PLAINSKIP, args=("--no-such-option-xyz",), REQUIRE_CUDA="1")
    assert r.returncode == 4, _out(r)


def test_c3_all_passing_stays_green_under_every_flag(tmp_path):
    r = _run(tmp_path, PASSING, REQUIRE_CUDA="1", REQUIRE_GODOT="1", REQUIRE_BLENDER="1")
    assert r.returncode == 0, _out(r)


def test_c4_xfail_is_not_a_skip(tmp_path):
    """xfail (marker, run=False, imperative pytest.xfail()) is not a skip: rc stays 0 under a flag."""
    body = (
        "import pytest\n"
        "@pytest.mark.xfail\n"
        "def test_x1():\n    assert False\n"
        "@pytest.mark.xfail(run=False)\n"
        "def test_x2():\n    assert False\n"
        "def test_x3():\n    pytest.xfail('known')\n")
    r = _run(tmp_path, body, REQUIRE_CUDA="1")
    assert r.returncode == 0, _out(r)
    assert "3 xfailed" in r.stdout, _out(r)


@pytest.mark.parametrize("flag", FLAGS)
def test_d_flag_zero_or_empty_allows_skips(tmp_path, flag):
    for v in ("0", ""):
        r = _run(tmp_path, PLAINSKIP, **{flag: v})
        assert r.returncode == 0, (flag, v, _out(r))


def test_h_no_terminal_plugin_cannot_bypass(tmp_path):
    r = _run(tmp_path, PLAINSKIP, args=("-p", "no:terminal"), REQUIRE_CUDA="1")
    assert r.returncode == 1, _out(r)  # 1 (hook), not 4 (usage error)


def test_i_allowlist_is_exact_nodeid_match(tmp_path):
    allow = lambda v: ("ALLOWED_SKIPS = ()", f"ALLOWED_SKIPS = ({v!r},)")  # noqa: E731
    files = {"test_tmp_case.py": PLAINSKIP}
    flags = {"REQUIRE_CUDA": "1"}
    # exact entry allows it
    r = _pytest(tmp_path, flags=flags, files=files, conftest_edit=allow("test_tmp_case.py::test_b"))
    assert r.returncode == 0, _out(r)
    # a prefix of the nodeid must NOT allow it (no startswith)
    r = _pytest(tmp_path, flags=flags, files=files, conftest_edit=allow("test_tmp_case.py::test"))
    assert r.returncode == 1, _out(r)
    # and the entry must not over-match a longer sibling
    files2 = {"test_tmp_case.py": PLAINSKIP.replace("test_b", "test_b_other")}
    r = _pytest(tmp_path, flags=flags, files=files2, conftest_edit=allow("test_tmp_case.py::test_b"))
    assert r.returncode == 1, _out(r)


def test_j_empty_allowlist_entry_never_allows_everything(tmp_path):
    r = _pytest(tmp_path, flags={"REQUIRE_CUDA": "1"}, files={"test_tmp_case.py": PLAINSKIP},
                conftest_edit=("ALLOWED_SKIPS = ()", "ALLOWED_SKIPS = ('',)"))
    assert r.returncode == 1, _out(r)
    r = _pytest(tmp_path, flags={"REQUIRE_CUDA": "1"},
                files={"test_tmp_case.py": MODULE_SKIP, "test_other_pass.py": PASSING},
                conftest_edit=("ALLOWED_SKIPS = ()", "ALLOWED_SKIPS = ('',)"))
    assert r.returncode == 1, _out(r)


def test_k_allowlist_nodeid_is_cwd_independent(tmp_path):
    """Relative-to-conftest-dir nodeid matches whether invoked from the dir or from its parent."""
    sub = tmp_path / "sub"
    sub.mkdir()
    _setup(sub, {"test_tmp_case.py": PLAINSKIP},
           ("ALLOWED_SKIPS = ()", "ALLOWED_SKIPS = ('test_tmp_case.py::test_b',)"))
    env = {k: v for k, v in os.environ.items() if k not in FLAGS}
    env.update(REQUIRE_CUDA="1", PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        "--rootdir", str(tmp_path), "sub"],
                       cwd=tmp_path, env=env, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=RUN_TIMEOUT_S)
    assert r.returncode == 0, _out(r)


@pytest.mark.parametrize("value", ["1", "true", "0", "", "yes", None])
def test_l_conftest_and_require_flags_agree_on_truthiness(value):
    env = {} if value is None else {"REQUIRE_CUDA": value}
    assert real_conftest._strict(env) == require_flags.cuda_required(env)
    assert real_conftest._strict(env) == (value == "1")


def test_e_hook_in_a_copy_of_the_tests_dir_governs_a_probe(tmp_path):
    """The conftest + require_flags copied beside a probe test (tests-dir layout, no writes to the
    real tree) fail the session on a skip. Discovery in the real dir is shown by the strict gate."""
    assert "pytest_sessionfinish" in (HERE / "conftest.py").read_text()
    work = tmp_path / "tests"
    work.mkdir()
    shutil.copy(HERE / "conftest.py", work / "conftest.py")
    shutil.copy(HERE / "require_flags.py", work / "require_flags.py")
    (work / "_t48_probe_tmp_test.py").write_text(PLAINSKIP)
    env = {k: v for k, v in os.environ.items() if k not in FLAGS}
    env.update(REQUIRE_CUDA="1", PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", str(work),
         str(work / "_t48_probe_tmp_test.py")],
        cwd=tmp_path, env=env, capture_output=True, text=True,
        stdin=subprocess.DEVNULL, timeout=RUN_TIMEOUT_S)
    assert r.returncode != 0, _out(r)
    assert "_t48_probe_tmp_test.py::test_b" in r.stdout


FIXTURE_SETUP_SKIP = (
    "import pytest\n"
    "@pytest.fixture\n"
    "def f():\n    pytest.skip('fixture-skip')\n"
    "def test_m1(f):\n    pass\n")
SKIPIF_MARK = (
    "import pytest\n"
    "@pytest.mark.skipif(True, reason='skipif-mark')\n"
    "def test_m2():\n    pass\n")
SKIP_MARK = (
    "import pytest\n"
    "@pytest.mark.skip(reason='skip-mark')\n"
    "def test_m3():\n    pass\n")
PYTESTMARK = (
    "import pytest\n"
    "pytestmark = pytest.mark.skipif(True, reason='pytestmark-skip')\n"
    "def test_m4():\n    pass\n")
TEARDOWN_SKIP = (
    "import pytest\n"
    "@pytest.fixture\n"
    "def f():\n    yield\n    pytest.skip('teardown-skip')\n"
    "def test_n(f):\n    pass\n")


@pytest.mark.parametrize("body,name,reason", [
    (FIXTURE_SETUP_SKIP, "test_m1", "fixture-skip"),
    (SKIPIF_MARK, "test_m2", "skipif-mark"),
    (SKIP_MARK, "test_m3", "skip-mark"),
    (PYTESTMARK, "test_m4", "pytestmark-skip"),
])
def test_m_setup_phase_skips_fail_the_session(tmp_path, body, name, reason):
    """Setup-phase skips (fixture skip, skipif/skip marks, pytestmark) are the suite's main skip kind
    (needs_godot / needs_blender): they must fail under a flag, and pass without one."""
    r = _run(tmp_path, body, REQUIRE_CUDA="1")
    assert r.returncode == 1, _out(r)
    assert f"SKIPPED-UNDER-REQUIRE test_tmp_case.py::{name}" in r.stdout or \
        f"SKIPPED-UNDER-REQUIRE test_tmp_case.py: " in r.stdout, _out(r)
    assert reason in r.stdout, _out(r)
    assert _run(tmp_path, body).returncode == 0


def test_n_teardown_skip_fails_the_session(tmp_path):
    """pytest.skip() in fixture teardown yields a skipped TEARDOWN report (R47 F1)."""
    r = _run(tmp_path, TEARDOWN_SKIP, REQUIRE_CUDA="1")
    assert r.returncode == 1, _out(r)
    assert "SKIPPED-UNDER-REQUIRE test_tmp_case.py::test_n" in r.stdout, _out(r)
    assert "teardown-skip" in r.stdout, _out(r)
    assert _run(tmp_path, TEARDOWN_SKIP).returncode == 0


def test_o_each_skip_is_listed_once(tmp_path):
    """A test that skips in setup must not be double counted by the teardown report."""
    r = _run(tmp_path, FIXTURE_SETUP_SKIP, REQUIRE_CUDA="1")
    assert r.stdout.count("SKIPPED-UNDER-REQUIRE test_tmp_case.py::test_m1") == 1, _out(r)


def test_p_x_subset_cacheprovider_and_xpass(tmp_path):
    """-x, -k subsets, -p no:cacheprovider (always passed by _pytest) and xpass do not confuse the hook."""
    body = ("import pytest\n"
            "@pytest.mark.xfail\ndef test_xp():\n    pass\n"
            "def test_ok():\n    pass\n")
    r = _run(tmp_path, body, args=("-x",), REQUIRE_CUDA="1")
    assert r.returncode == 0, _out(r)  # xpass (non-strict) is not a skip
    files = {"test_tmp_case.py": PLAINSKIP + PASSING.replace("test_ok", "test_keep")}
    r = _pytest(tmp_path, args=("-x", "-k", "keep"), flags={"REQUIRE_CUDA": "1"}, files=files)
    assert r.returncode == 0, _out(r)  # skipping test deselected
    r = _pytest(tmp_path, args=("-x",), flags={"REQUIRE_CUDA": "1"}, files=files)
    assert r.returncode == 1, _out(r)


def test_q_inert_without_flag_summary_identical(tmp_path):
    """No REQUIRE_* flag: output byte-identical with and without our conftest (summary line, modulo time)."""
    import re
    files = {"test_tmp_case.py": PLAINSKIP + TEARDOWN_SKIP.split("\n", 1)[1] + PASSING}
    r1 = _pytest(tmp_path, flags={}, files=files)
    (tmp_path / "conftest.py").unlink()
    (tmp_path / "require_flags.py").unlink()
    r2 = _pytest(tmp_path)
    norm = lambda t: re.sub(r"in [0-9.]+s( \([0-9:]+\))?", "in Xs", t)  # noqa: E731
    assert r1.returncode == r2.returncode == 0, (_out(r1), _out(r2))
    assert norm(r1.stdout) == norm(r2.stdout)
    assert "SKIPPED-UNDER-REQUIRE" not in r1.stdout


# --- T73: the REQUIRE_* strictness is snapshotted ONCE at pytest_configure ---------------------------------
# A test that pops/zeroes the flags from os.environ used to switch the hooks off for the rest of the
# session (they re-read os.environ per report), silently turning later skips into passes.
def _mutator(how):
    return {
        "pop": "    for k in KEYS:\n        os.environ.pop(k, None)\n",
        "zero": "    for k in KEYS:\n        os.environ[k] = '0'\n",
        "empty": "    for k in KEYS:\n        os.environ[k] = ''\n",
    }[how]


def _env_mutating_suite(how, skip_in_same_test=False):
    head = ("import os\nimport pytest\n"
            "KEYS = ('REQUIRE_BLENDER', 'REQUIRE_GODOT', 'REQUIRE_CUDA')\n")
    if skip_in_same_test:
        return {"test_tmp_case.py": head + "def test_a_mutate_then_skip():\n" + _mutator(how)
                + "    pytest.skip('same-test-skip')\n"}
    return {"test_tmp_case.py": head + "def test_a_mutate():\n" + _mutator(how)
            + "def test_b_later_skip():\n    pytest.skip('after-env-mutation')\n",
            }


@pytest.mark.parametrize("how", ["pop", "zero", "empty"])
@pytest.mark.parametrize("flag", FLAGS)
def test_r_env_mutation_by_an_earlier_test_does_not_disable_the_gate(tmp_path, flag, how):
    r = _pytest(tmp_path, flags={flag: "1"}, files=_env_mutating_suite(how))
    assert r.returncode == 1, _out(r)
    assert "SKIPPED-UNDER-REQUIRE test_tmp_case.py::test_b_later_skip" in r.stdout, _out(r)
    assert "after-env-mutation" in r.stdout, _out(r)


@pytest.mark.parametrize("how", ["pop", "zero", "empty"])
@pytest.mark.parametrize("flag", FLAGS)
def test_r2_env_mutation_then_skip_in_the_same_test_still_fails(tmp_path, flag, how):
    r = _pytest(tmp_path, flags={flag: "1"},
                files=_env_mutating_suite(how, skip_in_same_test=True))
    assert r.returncode == 1, _out(r)
    assert "SKIPPED-UNDER-REQUIRE test_tmp_case.py::test_a_mutate_then_skip" in r.stdout, _out(r)


def test_r3_flag_set_only_mid_session_does_not_arm_the_gate(tmp_path):
    """The snapshot is taken at configure: strictness is the environment the session STARTED with."""
    body = ("import os\nimport pytest\n"
            "def test_a_set():\n    os.environ['REQUIRE_CUDA'] = '1'\n"
            "def test_b_skip():\n    pytest.skip('late-flag')\n")
    r = _pytest(tmp_path, files={"test_tmp_case.py": body})
    assert r.returncode == 0, _out(r)
    assert "SKIPPED-UNDER-REQUIRE" not in r.stdout, _out(r)


def _collection_mutating_suite(how):
    """test_a_* clobbers the flags while pytest COLLECTS it (module level); test_b_* is collected afterwards
    (alphabetical order) and skips at collection time via a module-level importorskip."""
    head = "import os\nKEYS = ('REQUIRE_BLENDER', 'REQUIRE_GODOT', 'REQUIRE_CUDA')\n"
    return {
        "test_a_clobber_at_collect.py": head + "for k in KEYS:\n    " + {
            "pop": "os.environ.pop(k, None)", "zero": "os.environ[k] = '0'", "empty": "os.environ[k] = ''"}[how]
        + "\ndef test_a_ok():\n    pass\n",
        "test_b_skip_at_collect.py": MODULE_SKIP,
    }


@pytest.mark.parametrize("how", ["pop", "zero", "empty"])
@pytest.mark.parametrize("flag", FLAGS)
def test_t_env_mutation_during_collection_does_not_disable_the_collection_skip_gate(tmp_path, flag, how):
    """R90 MINOR-2: the snapshot must also govern pytest_collectreport. An earlier module that pops/zeroes
    REQUIRE_* while being collected must not let a LATER module's collection-time skip pass silently."""
    r = _pytest(tmp_path, flags={flag: "1"}, files=_collection_mutating_suite(how))
    assert r.returncode == 1, _out(r)
    assert "SKIPPED-UNDER-REQUIRE test_b_skip_at_collect.py" in r.stdout, _out(r)
    assert "nonexistent_module_xyz" in r.stdout, _out(r)


def test_s_sessionfinish_reads_the_config_snapshot_not_the_module_global(tmp_path):
    """R90 NIT: pytest_sessionfinish must read session.config._strict_snapshot directly (like the terminal
    summary), not the module-level _CONFIG indirection: with the global cleared after the skip was
    recorded, the exit status must still be promoted to 1."""
    body = ("import pytest\n"
            "def test_a_skip():\n    pytest.skip('recorded-first')\n"
            "def test_b_clear_global():\n    import conftest\n    conftest._CONFIG[0] = None\n")
    r = _run(tmp_path, body, REQUIRE_CUDA="1")
    assert r.returncode == 1, _out(r)
    assert "SKIPPED-UNDER-REQUIRE test_tmp_case.py::test_a_skip" in r.stdout, _out(r)


def test_u_every_subprocess_run_in_this_file_is_bounded_and_has_no_stdin():
    """R90 MINOR-1: the file's own claim ("every subprocess pytest below is bounded") is checked, not trusted:
    every subprocess.run(...) call passes timeout=RUN_TIMEOUT_S and stdin=subprocess.DEVNULL."""
    import ast
    tree = ast.parse(Path(__file__).read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "run" and getattr(n.func.value, "id", "") == "subprocess"]
    assert len(calls) >= 3, "expected the _pytest/test_k/test_e subprocess calls"
    for c in calls:
        kw = {k.arg: ast.unparse(k.value) for k in c.keywords}
        assert kw.get("timeout") == "RUN_TIMEOUT_S", (c.lineno, kw)
        assert kw.get("stdin") == "subprocess.DEVNULL", (c.lineno, kw)
