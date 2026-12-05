"""Shared argparse types. A NaN/Inf threshold makes every `x < t` / `x > t` gate comparison
False, i.e. silently turns the gate off; reject at parse time, naming the flag."""
from __future__ import annotations

import argparse
import math


def finite_float_flag(flag):
    """argparse `type=` factory: a finite float or ArgumentTypeError naming `flag`."""
    def _conv(s):
        try:
            v = float(s)
        except (TypeError, ValueError):
            raise argparse.ArgumentTypeError(f"{flag} must be a finite number, got {s!r}")
        if not math.isfinite(v):
            raise argparse.ArgumentTypeError(f"{flag} must be finite, got {s!r}")
        return v
    return _conv
