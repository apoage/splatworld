"""Static gate: GDScript's `%` operator supports only s c d o x X f v (+ flags/width/precision, %%).
`%e`/`%g`/... log an engine "String formatting error" and push the raw template (message lost).
Scans every string literal followed by `%` under godot/relight/**/*.gd."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "godot" / "relight"
SUPPORTED = set("scdoxXfv")
SPEC = re.compile(r"%(?:%|[-+ #0*]*\d*(?:\.\d*)?([A-Za-z]))")
OPERATOR = re.compile(r"\s*%(?!=)")  # `%` operator after a literal (not `%=`)


def _literals(src: str):
    """Yield (start_index, end_index, body) for each single-line string literal, skipping comments."""
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == "#":
            while i < n and src[i] != "\n":
                i += 1
        elif c in "\"'":
            q = c
            if src.startswith(q * 3, i):
                end = src.find(q * 3, i + 3)
                end = n if end < 0 else end + 3
                yield i, end, src[i + 3:end - 3]
                i = end
                continue
            j = i + 1
            while j < n and src[j] != q and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            yield i, j + 1, src[i + 1:j]
            i = j + 1
        else:
            i += 1


def scan_source(src: str, name: str = "<src>"):
    hits = []
    for _s, e, body in _literals(src):
        if not OPERATOR.match(src, e):
            continue
        for m in SPEC.finditer(body):
            if m.group(1) and m.group(1) not in SUPPORTED:
                line = src.count("\n", 0, _s) + 1
                hits.append(f"{name}:{line}: unsupported format specifier {m.group(0)!r}")
    return hits


def test_no_unsupported_gdscript_format_specifiers():
    files = sorted(ROOT.rglob("*.gd"))
    assert files, f"no .gd files found under {ROOT}"
    hits = []
    for f in files:
        hits += scan_source(f.read_text(encoding="utf-8"), str(f.relative_to(ROOT.parents[1])))
    assert not hits, "unsupported GDScript format specifiers:\n" + "\n".join(hits)


def test_scanner_detects_and_accepts():
    assert scan_source('x = "a %g b" % v\n')
    assert scan_source('x = "err %.3e" % v\n')
    assert not scan_source('x = "ok %.3f %d %s %x %%" % [a, b, c, d]\n')
    assert not scan_source('x = "100%e not operand"\n')  # no % operator follows
    assert not scan_source('# "%g" % v\n')
