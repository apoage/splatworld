"""Static gate: GDScript `%` supports only s c d o x X f v with flags [-+0], width/precision (or `*`), %%.
`%e`/`%g`/space/`#` flags log an engine "String formatting error" and push the raw template (message lost).
Strictly scans EVERY string literal under godot/relight/**/*.gd; literal prose `%` must be written `%%`."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "godot" / "relight"
# Godot 4.7 grammar (probed by R16): flags only [-+0] (space and `#` are REJECTED), width/precision may be `*`.
SPEC = re.compile(r"%(?:%|[-+0]*(?:\d+|\*)?(?:\.(?:\d*|\*))?-?[scdoxXfv])")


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
    """Strict: EVERY string literal is checked (covers parenthesised/continued templates);
    any `%` that is not a valid spec must be written `%%`."""
    hits = []
    for _s, _e, body in _literals(src):
        i = body.find("%")
        while i >= 0:
            m = SPEC.match(body, i)
            if m:
                i = body.find("%", m.end())
                continue
            line = src.count("\n", 0, _s) + 1 + body.count("\n", 0, i)
            hits.append(f"{name}:{line}: unsupported format specifier {body[i:i + 6]!r}")
            i = body.find("%", i + 1)
    return hits


def test_no_unsupported_gdscript_format_specifiers():
    files = sorted(ROOT.rglob("*.gd"))
    assert files, f"no .gd files found under {ROOT}"
    hits = []
    for f in files:
        hits += scan_source(f.read_text(encoding="utf-8"), str(f.relative_to(ROOT.parents[1])))
    assert not hits, "unsupported GDScript format specifiers:\n" + "\n".join(hits)


ACCEPTED = ["%*d", "%-5d", "%+.2f", "%v", "%%", "%05d", "%.*f", "%c", "%o", "%s", "%x", "%X", "%5-d"]
REJECTED = ["%e", "%g", "%E", "%i", "%5.2q", "% d", "%#x", "%.*e", "%.3e", "50% done", "100%"]


def test_scanner_spec_table():
    for t in ACCEPTED:
        assert not scan_source(f'x = "a {t} b" % v\n'), t
    for t in REJECTED:
        assert scan_source(f'x = "a {t} b" % v\n'), t


def test_scanner_covers_all_literals_and_forms():
    assert scan_source('x = ("a %e " + "b") % 1.0\n')  # paren-concat template
    assert scan_source('x = "n=% d" % 3\n')
    assert scan_source('x = "n=%#x" % 3\n')
    assert scan_source('x = "err %.*e" % [3, v]\n')
    assert scan_source('x = "a %g \\\n b" % v\n')  # backslash line continuation inside literal
    assert scan_source('var t = "a %g"\n')  # template held in a var
    assert scan_source('x = "a %e"\n' ) and scan_source("x = 'a %g' % v\n")
    assert not scan_source('# "%g" % v\n')
    assert not scan_source('x = "ok %.3f %d %s %x %%" % [a, b, c, d]\n')
