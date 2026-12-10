#!/usr/bin/env python3
"""T67: write a scaled budget-carpet instances.json (same 2 stride-14 variants, N instances).

usage: make_perf_carpet.py --count N --out PATH   (N=9 matches the July budget carpet positions and variants; yaws differ on 6 of 9 instances)
Pure stdlib; no display. Instances on a ceil(sqrt(N))-wide grid, A/B checkerboard, step 6.0.
"""
import argparse, json, math, os, sys

# Variants are copied from the July budget carpet json (keeps the scratch asset names out of this file).
DEFAULT_VARIANTS_FROM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "gs_assets",
                                     "perf_carpet_budget.instances.json")


def load_variants(path: str) -> list:
    with open(path) as f:
        v = json.load(f)["variants"]
    if len(v) != 2:
        raise ValueError("variants source must define exactly 2 variants")
    return v


def build(count: int, variants=None) -> dict:
    if count < 1:
        raise ValueError("count must be >= 1")
    w = math.ceil(math.sqrt(count))
    step = 6.0
    inst = []
    for i in range(count):
        gz, gx = divmod(i, w)
        inst.append({
            "variant": "a" if (gx + gz) % 2 == 0 else "b",
            "pos": [(gx - (w - 1) / 2.0) * step, 0.0, (gz - (w - 1) / 2.0) * step],
            "yaw": round(i * 0.3, 6), "scale": 1.0, "seed": i,
        })
    ext = (w * step) / 2.0
    return {"schema": "splat_carpet 1", "frame": "godot",
            "region": {"min": [-ext, -ext], "max": [ext, ext], "ground_y": 0.0},
            "variants": variants if variants is not None else load_variants(DEFAULT_VARIANTS_FROM), "instances": inst}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--variants-from", default=DEFAULT_VARIANTS_FROM)
    a = ap.parse_args(argv)
    try:
        doc = build(a.count, load_variants(a.variants_from))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    with open(a.out, "w") as f:
        json.dump(doc, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
