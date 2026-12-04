"""G8 gate matrix: docs/gate-matrix.md is the single source of truth.

(a) one doc row per run.STAGE_ORDER stage, no unknown-stage rows;
(b) every test named in a row's `tests` column exists (AST) and drives a refusal
    (pytest.raises(SystemExit...) or rc!=0 assertion, directly or through a same-file helper),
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


def _funcs(path):
    tree = ast.parse(open(path).read())
    return {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


def _refuses(fn, funcs, depth=1):
    """Body asserts a refusal: pytest.raises(SystemExit...), rc/returncode/exit code != 0
    comparison, or (one level) a call to a same-file helper that does."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "raises" and node.args \
                and "SystemExit" in ast.dump(node.args[0]):
            return True
        if isinstance(node, ast.Compare) and any(isinstance(o, (ast.NotEq, ast.NotIn)) for o in node.ops):
            s = ast.dump(node)
            if any(k in s for k in ("returncode", "'code'", "rc'")):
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
            if s not in fname and s not in tname and not (s == "decompose" and "decompose" in fname):
                problems.append(f"{s}: {fname}::{tname} does not reference the stage")
                continue
            if not _refuses(funcs[tname], funcs):
                problems.append(f"{s}: {fname}::{tname} has no SystemExit/rc!=0 refusal assertion")
                continue
            ok += 1
        if s in rows and ok == 0:
            problems.append(f"{s}: no valid refusal test named")
    return problems


def _doc():
    return open(DOC).read()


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
