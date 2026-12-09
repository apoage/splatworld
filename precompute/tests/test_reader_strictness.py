"""A3-02 / Q-LABEL-CAST: read_asset_ply must refuse what the Godot importer
(relight_ply_loader.gd) refuses, instead of silently casting / zero-filling:
  * `label` whose PLY type is not uchar/uint8 (float 300.7 used to wrap to 44),
  * a label value above max(schema.LABELS),
  * a PARTIAL emission triple (only emission_r present used to read as zeros).
Real/valid files (v1 no-emission, v2 full) keep reading identically.
"""
import numpy as np
import pytest

from precompute.core import ply_io, schema

_FLOATS = ["x", "y", "z", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2",
           "rot_3", "opacity", "albedo_r", "albedo_g", "albedo_b", "nx", "ny", "nz",
           "rough", "trans"]
_PLY_T = {"u1": "uchar", "i1": "char", "<f4": "float", "<i4": "int", "<u2": "ushort"}


def _write(path, *, label_dt="u1", labels=None, emission=("emission_r", "emission_g", "emission_b"),
           version=2, n=6):
    rng = np.random.default_rng(1)
    cols = _FLOATS + list(emission)
    dt = np.dtype([(c, "<f4") for c in cols] + [("label", label_dt)])
    a = np.zeros(n, dt)
    for c in cols:
        a[c] = rng.random(n).astype(np.float32)
    a["label"] = np.array([0, 1, 2, 3, 4, 1] if labels is None else labels).astype(label_dt)
    hdr = ["ply", "format binary_little_endian 1.0", f"comment splat_relight_schema {version}",
           f"element vertex {n}"]
    hdr += [f"property float {c}" for c in cols]
    hdr += [f"property {_PLY_T[np.dtype(label_dt).str.lstrip('|') if np.dtype(label_dt).str.startswith('|') else np.dtype(label_dt).str]} label", "end_header\n"]
    with open(path, "wb") as f:
        f.write("\n".join(hdr).encode("ascii"))
        f.write(a.tobytes())
    return str(path)


def test_valid_v2_and_v1_still_read(tmp_path):
    g = ply_io.read_asset_ply(_write(tmp_path / "a.vply"))
    assert g.label.tolist() == [0, 1, 2, 3, 4, 1] and g.emission.shape == (6, 3)
    g1 = ply_io.read_asset_ply(_write(tmp_path / "b.vply", emission=(), version=1))
    assert not g1.emission.any()


def test_float_label_refused(tmp_path):
    p = _write(tmp_path / "f.vply", label_dt="<f4", labels=[0, 1, 2, 3, 4, 300.7])
    with pytest.raises(ValueError, match=r"'label'.*uchar"):
        ply_io.read_asset_ply(p)


def test_int32_label_refused(tmp_path):
    p = _write(tmp_path / "i.vply", label_dt="<i4", labels=[0, 1, 2, 3, 4, 1])
    with pytest.raises(ValueError, match=r"'label'.*uchar"):
        ply_io.read_asset_ply(p)


def test_out_of_range_label_refused(tmp_path):
    bad = max(schema.LABELS) + 1
    p = _write(tmp_path / "o.vply", labels=[0, 1, 2, 3, 4, bad])
    with pytest.raises(ValueError, match=r"'label'.*out of range"):
        ply_io.read_asset_ply(p, strict_label_range=True)


@pytest.mark.parametrize("cols", [("emission_r",), ("emission_g", "emission_b"),
                                  ("emission_r", "emission_b")])
def test_partial_emission_refused(tmp_path, cols):
    p = _write(tmp_path / "e.vply", emission=cols)
    with pytest.raises(ValueError, match=r"partial emission.*missing 'emission_"):
        ply_io.read_asset_ply(p)


def test_out_of_range_label_lenient_by_default(tmp_path):
    # the transmission stage keeps owning its own out-of-schema gate
    p = _write(tmp_path / "l.vply", labels=[0, 1, 2, 3, 4, 9])
    assert ply_io.read_asset_ply(p).label.max() == 9
