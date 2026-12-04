"""G8 gate matrix: docs/gate-matrix.md is the single source of truth.

(a) one doc row per run.STAGE_ORDER stage, no unknown-stage rows;
(b) every test named in a row's `tests` column exists (AST), CALLS the stage (module alias of
    precompute.stages.<stage>, finalize*, check_gates) and drives a refusal
    (pytest.raises(SystemExit...) or an `rc`/`returncode` != comparison, directly or through a same-file helper),
    and file or test name references the stage; every stage has >= 1 such test.
Pure parsing: no GPU, no stage execution.
"""
import ast
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DOC = os.path.join(ROOT, "docs", "gate-matrix.md")
sys.path.insert(0, os.path.join(ROOT, "precompute"))
import run  # noqa: E402

ROW = re.compile(r"^\|\s*`([A-Za-z0-9_]+)`\s*\|")
TEST_REF = re.compile(r"`([A-Za-z0-9_]+\.py)::([A-Za-z0-9_]+)`")


def parse_doc(text):
    """-> {stage: [(file, testname), ...]} (stage rows only; the tests column is col 4)."""
    rows = {}
    for line in text.splitlines():
        m = ROW.match(line)
        if not m:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows[m.group(1)] = TEST_REF.findall(cells[3]) if len(cells) > 3 else []
    return rows


def _parse(path):
    with open(path) as f:
        return ast.parse(f.read())


def _funcs(path):
    return {n.name: n for n in ast.walk(_parse(path)) if isinstance(n, ast.FunctionDef)}


def _stage_aliases(path, stage):
    """Names bound to the module precompute.stages.<stage> in this test file."""
    out = set()
    for n in ast.walk(_parse(path)):
        if isinstance(n, ast.ImportFrom) and n.module == "precompute.stages":
            out |= {a.asname or a.name for a in n.names if a.name == stage}
        elif isinstance(n, ast.Import):
            out |= {a.asname for a in n.names
                    if a.name == f"precompute.stages.{stage}" and a.asname}
    return out


def _called_fns(fn, funcs):
    """fn plus every same-file helper it reaches (transitive; cycle-safe)."""
    seen, todo = [], [fn]
    while todo:
        f = todo.pop()
        if any(f is x for x in seen):
            continue
        seen.append(f)
        for node in ast.walk(f):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in funcs:
                todo.append(funcs[node.func.id])
    return seen


def _drives_stage(fn, funcs, aliases):
    """The test (or a same-file helper it reaches) CALLS the real stage: <alias>.<anything>(...) on the
    precompute.stages.<stage> module, or finalize*/check_gates directly."""
    for f in _called_fns(fn, funcs):
        for node in ast.walk(f):
            if not isinstance(node, ast.Call):
                continue
            c = node.func
            if isinstance(c, ast.Attribute):
                if isinstance(c.value, ast.Name) and c.value.id in aliases:
                    return True
                if c.attr.startswith("finalize") or c.attr == "check_gates":
                    return True
            elif isinstance(c, ast.Name) and (c.id.startswith("finalize") or c.id == "check_gates"):
                return True
    return False


_RC_NAMES = {"rc", "returncode"}


def _refuses(fn, funcs, depth=1):
    """Body asserts a refusal: pytest.raises(SystemExit...), or an rc/returncode/exit-code
    `!=`/`not in` comparison on EXACTLY those names, or (one level) a same-file helper that does."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "raises" and node.args \
                and "SystemExit" in ast.dump(node.args[0]):
            return True
        if isinstance(node, ast.Compare) and any(isinstance(o, (ast.NotEq, ast.NotIn)) for o in node.ops):
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Name) and sub.id in _RC_NAMES) \
                        or (isinstance(sub, ast.Attribute) and sub.attr in _RC_NAMES) \
                        or (isinstance(sub, ast.Constant) and sub.value == "code"):
                    return True
    if depth:
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in funcs and funcs[node.func.id] is not fn \
                    and _refuses(funcs[node.func.id], funcs, depth - 1):
                return True
    return False


def check_matrix(text, stages, tests_dir=HERE):
    """Return a list of problem strings (empty = green)."""
    rows = parse_doc(text)
    problems = []
    for s in stages:
        if s not in rows:
            problems.append(f"missing row for stage {s}")
    for s in rows:
        if s not in stages:
            problems.append(f"row for unknown stage {s}")
    for s in stages:
        refs = rows.get(s, [])
        ok = 0
        for fname, tname in refs:
            path = os.path.join(tests_dir, fname)
            if not os.path.isfile(path):
                problems.append(f"{s}: test file {fname} not found")
                continue
            funcs = _funcs(path)
            if tname not in funcs:
                problems.append(f"{s}: test {fname}::{tname} does not exist")
                continue
            if s not in fname and s not in tname:
                problems.append(f"{s}: {fname}::{tname} does not reference the stage")
                continue
            if not _drives_stage(funcs[tname], funcs, _stage_aliases(path, s)):
                problems.append(f"{s}: {fname}::{tname} never calls the stage "
                                f"(precompute.stages.{s} / finalize* / check_gates)")
                continue
            if not _refuses(funcs[tname], funcs):
                problems.append(f"{s}: {fname}::{tname} has no SystemExit/rc!=0 refusal assertion")
                continue
            ok += 1
        if s in rows and ok == 0:
            problems.append(f"{s}: no valid refusal test named")
    return problems


def _doc():
    with open(DOC) as f:
        return f.read()


def test_matrix_green():
    assert check_matrix(_doc(), run.STAGE_ORDER) == []


def test_label_unknown_labels_marked_not_counted():
    t = _doc()
    assert "unknown_labels" in t and "vacuous" in t and "NOT counted" in t


# ---- RED proofs (the checker itself must fail on broken inputs) ----
def test_red_deleted_stage_row():
    text = "\n".join(l for l in _doc().splitlines() if not l.startswith("| `export`"))
    assert any("missing row for stage export" in p for p in check_matrix(text, run.STAGE_ORDER))


def test_red_nonexistent_test_name():
    text = _doc().replace("test_zero_registered_fails", "test_no_such_gate_zzz")
    assert any("does not exist" in p for p in check_matrix(text, run.STAGE_ORDER))


def test_red_fake_stage_in_stage_order():
    assert any("missing row for stage fake_stage" in p
               for p in check_matrix(_doc(), run.STAGE_ORDER + ["fake_stage"]))


def test_red_unknown_stage_row():
    text = _doc() + "\n| `bogus` | x | x | x | x |\n"
    assert any("unknown stage bogus" in p for p in check_matrix(text, run.STAGE_ORDER))


def test_red_non_refusing_test_rejected():
    text = _doc().replace("test_ingest_finalize.py::test_zero_registered_fails",
                          "test_ingest_finalize.py::test_control_passes")
    probs = check_matrix(text, ["ingest"])
    assert any("test_control_passes has no SystemExit" in p for p in probs)


def _plant(tmp_path, body, stage="label", extra_imports="from precompute.stages import label as label_mod\n"):
    (tmp_path / f"test_{stage}.py").write_text(
        "import pytest\n" + extra_imports + body)
    doc = f"| `{stage}` | g | e | `test_{stage}.py::test_planted_zzz` | m |\n"
    return check_matrix(doc, [stage], tests_dir=str(tmp_path))


def test_red_vacuous_test_that_never_calls_stage(tmp_path):
    """R33: pytest.raises around a bare `raise SystemExit`, stage never called -> RED."""
    probs = _plant(tmp_path, "def test_planted_zzz():\n"
                             "    with pytest.raises(SystemExit):\n"
                             "        raise SystemExit(1)\n")
    assert any("never calls the stage" in p for p in probs), probs


def test_red_rc_substring_is_not_a_refusal(tmp_path):
    """R33: `src = 1; assert src != 0` must NOT count as an rc!=0 assertion."""
    probs = _plant(tmp_path, "def test_planted_zzz():\n"
                             "    label_mod.main\n    label_mod.finalize_x()\n"
                             "    src = 1\n    assert src != 0\n")
    assert any("no SystemExit/rc!=0 refusal" in p for p in probs), probs


def test_planted_control_green(tmp_path):
    """Control: a test that calls the stage AND asserts `rc != 0` is accepted (RED proofs
    above fail for the stated reason only)."""
    probs = _plant(tmp_path, "def test_planted_zzz():\n"
                             "    rc = label_mod.main()\n    assert rc != 0\n")
    assert probs == [], probs
    probs = _plant(tmp_path, "def test_planted_zzz():\n"
                             "    with pytest.raises(SystemExit):\n        label_mod.main()\n")
    assert probs == [], probs
