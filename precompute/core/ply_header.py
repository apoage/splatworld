"""Binary-PLY HEADER parsing — the ONE header reader. Stdlib only, by design.

Split out of `ply_io.py` (which still owns every PLY *byte* read/write and the whole
extended-schema round trip) so that ONE header parser serves both lanes. The carpet
exporter must validate a variant `.vply` — does the path resolve, is it one of ours, how
many splats does it declare — WITHOUT loading millions of Gaussians, and the alternative
was mirroring a second header parser into the Blender lane, which would put two PLY
parsers in the repo and break the standing invariant that all PLY read/write lives in one
place (CLAUDE.md, invariant #2). Instead the header half lives HERE, so `ply_io` and
`blender/splat_carpet_export.py` consume the SAME function: `ply_io._parse_header` is a
thin re-export and `ply_io._parse_header is ply_header.parse_header` holds (asserted by
`test_header_matches_ply_io`). Exactly one implementation.

**NOT the reason, though this docstring used to claim it:** that the Blender addon
*cannot* import `ply_io`. It can. Blender 5.2 bundles numpy 2.3.4
(`/snap/blender/<rev>/5.2/python/lib/python3.13/site-packages/numpy/`), and
`from precompute.core import ply_io` succeeds under Blender (resolved via SPLAT_BLENDER/PATH) — verified
directly, not assumed. So the split does not rest on an impossibility. What it buys beyond
the single implementation is a Blender-lane import surface with NO third-party dependency
and nothing to pay for at import time: answering "is this one of our PLYs" should not be
coupled to whichever numpy the host application happens to ship, nor cost a numpy import.
That is a robustness-and-cost argument. Keep this module import-free so it stays true.

Property types come back as numpy dtype STRINGS ("<f4", "|u1", ...) — those are plain
`str`; assembling the actual `np.dtype` is the numpy-side caller's job. That split is
what keeps this module dependency-free.

Reads the HEADER ONLY and leaves the file positioned at the first data byte. It never
touches the vertex body, which is what lets the Blender addon accept a header-only or
truncated `.vply`.
"""

from __future__ import annotations

# PLY property type name -> numpy dtype STRING (plain str; no numpy import required).
PLY_TO_NP = {
    "float": "<f4", "float32": "<f4", "f4": "<f4",
    "double": "<f8", "float64": "<f8",
    "uchar": "|u1", "uint8": "|u1", "u1": "|u1",
    "int": "<i4", "int32": "<i4",
    "uint": "<u4", "uint32": "<u4",
    "short": "<i2", "ushort": "<u2",
}


def parse_header(f):
    """Read a PLY header from a binary file positioned at 0. Returns
    (props:list[(name, np_type_str)], n_vertex:int, data_offset:int, comments:list[str]).

    Comments are collected (decoded, sans the leading `comment` keyword) so callers can
    validate provenance markers such as `splat_relight_schema N`.
    """
    line = f.readline()
    if line.strip() != b"ply":
        raise ValueError("not a PLY file")
    fmt = f.readline().strip()
    if fmt != b"format binary_little_endian 1.0":
        raise ValueError(f"unsupported PLY format: {fmt!r} (need binary_little_endian 1.0)")
    props: list[tuple[str, str]] = []
    comments: list[str] = []
    n_vertex = 0
    in_vertex = False
    while True:
        raw = f.readline()
        if not raw:
            raise ValueError("unexpected EOF in PLY header")
        parts = raw.split()
        kw = parts[0]
        if kw == b"comment":
            comments.append(b" ".join(parts[1:]).decode("ascii", "replace"))
            continue
        if kw == b"element":
            in_vertex = (parts[1] == b"vertex")
            if in_vertex:
                n_vertex = int(parts[2])
        elif kw == b"property" and in_vertex:
            if parts[1] == b"list":
                raise ValueError("list properties unsupported in vertex element")
            ply_type = parts[1].decode()
            name = parts[2].decode()
            props.append((name, PLY_TO_NP[ply_type]))
        elif kw == b"end_header":
            break
    return props, n_vertex, f.tell(), comments
