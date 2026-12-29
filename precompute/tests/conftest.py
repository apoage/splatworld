"""Session-level strict gate: under any REQUIRE_* flag, a skipped test fails the session (T48).

pytest exits 0 with skips, so the strict release gate's "0 skipped" used to be checked by eye, and
`pytest.importorskip("gsplat")` skipped even under REQUIRE_CUDA=1. With REQUIRE_BLENDER /
REQUIRE_GODOT / REQUIRE_CUDA set per require_flags._flag (single source of truth for truthiness),
ANY skip (runtime, skipif/skip marks, importorskip, collection-time) makes the exit status nonzero
and each skipped nodeid + reason is printed. With no flag set nothing changes.

Skips are collected by our own pytest_runtest_logreport (setup/call/teardown skip) and pytest_collectreport
(collection-time skip) hooks, NOT from the terminal reporter, so `-p no:terminal` cannot bypass it.
Only a nonzero-able session is touched: exitstatus 0 -> 1; any other status (fail 1, usage 4,
no-tests 5, ...) is left as is. Deselected tests (-k/-m) never produce a report, so they are not skips.
Strictness is snapshotted ONCE at pytest_configure (T73): a test that later pops/zeroes REQUIRE_* in
os.environ cannot disarm the gate for the rest of the session (nor can a late-set flag arm it).
xfail is NOT a skip: an xfailed report carries `wasxfail` and is ignored (xfail(run=False) is a
not-run test this hook does not catch either; the suite uses no xfail today).
"""
from pathlib import Path

from require_flags import _flag

REQUIRE_FLAGS = ("REQUIRE_BLENDER", "REQUIRE_GODOT", "REQUIRE_CUDA")
HERE = Path(__file__).resolve().parent

# Explicit allowlist of EXACT nodeids (relative to this conftest's directory, e.g.
# "test_x.py::test_y" or "test_x.py" for a collection skip) that may legitimately skip even under a
# REQUIRE flag, for reasons unrelated to the environment being absent. Each entry needs a comment
# saying why. Matching is exact (no prefix); an empty entry matches nothing.
# Expected: none today (verified: the strict gate reports 0 skipped).
ALLOWED_SKIPS = ()


def _strict(env=None):
    return any(_flag(f, env) for f in REQUIRE_FLAGS)


def _norm(config, nodeid):
    """nodeid relative to the conftest dir, independent of rootdir/cwd of the invocation."""
    path, sep, rest = nodeid.partition("::")
    if path:
        try:
            path = (Path(config.rootpath) / path).resolve().relative_to(HERE).as_posix()
        except ValueError:
            pass
    return path + sep + rest


def _allowed(norm):
    return bool(norm) and norm in ALLOWED_SKIPS


def _record(config, rep):
    if not rep.skipped or hasattr(rep, "wasxfail"):
        return
    nodeid = getattr(rep, "nodeid", "") or "<collection>"
    if _allowed(_norm(config, nodeid)):
        return
    lr = rep.longrepr
    reason = lr[2] if isinstance(lr, tuple) and len(lr) == 3 else str(lr)
    config._strict_skips.append((nodeid, reason))


_CONFIG = [None]


def _session_strict():
    """Strictness as snapshotted ONCE at pytest_configure (T73). The hooks must NOT re-read os.environ:
    a test that pops/zeroes REQUIRE_* mid-session would otherwise silently disarm the skip-to-failure
    gate for every later test."""
    cfg = _CONFIG[0]
    return bool(cfg is not None and getattr(cfg, "_strict_snapshot", False))


def pytest_configure(config):
    config._strict_skips = []
    config._strict_snapshot = _strict()  # the ONE read of the environment
    _CONFIG[0] = config


def pytest_runtest_logreport(report):
    # skips surface in ANY phase: setup (skipif/skip marks, fixture skip), call, and teardown
    # (pytest.skip() in fixture teardown yields a skipped teardown report; pytest counts it too)
    if _session_strict() and report.when in ("setup", "call", "teardown"):
        _record(_CONFIG[0], report)


def pytest_collectreport(report):
    if _session_strict():
        _record(_CONFIG[0], report)


def pytest_sessionfinish(session, exitstatus):
    if getattr(session.config, "_strict_snapshot", False) and exitstatus == 0 and session.config._strict_skips:
        session.exitstatus = 1


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if not getattr(config, "_strict_snapshot", False):
        return
    entries = config._strict_skips
    if entries:
        terminalreporter.section("REQUIRE_* strict: skipped tests are failures", red=True)
        for nodeid, reason in entries:
            terminalreporter.write_line(f"SKIPPED-UNDER-REQUIRE {nodeid}: {reason}")
