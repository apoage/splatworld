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


def int_flag(flag, *, minimum=1):
    """argparse `type=` factory: an integer >= `minimum` (default positive) or
    ArgumentTypeError naming `flag`. Rejects nan/inf/floats/garbage."""
    def _conv(s):
        try:
            v = int(s)
        except (TypeError, ValueError):
            raise argparse.ArgumentTypeError(f"{flag} must be an integer >= {minimum}, got {s!r}")
        if v < minimum:
            raise argparse.ArgumentTypeError(f"{flag} must be >= {minimum}, got {s!r}")
        return v
    return _conv


def positive_finite_float_flag(flag):
    """argparse `type=` factory: a finite float > 0 or ArgumentTypeError naming `flag`."""
    base = finite_float_flag(flag)

    def _conv(s):
        v = base(s)
        if v <= 0.0:
            raise argparse.ArgumentTypeError(f"{flag} must be > 0, got {s!r}")
        return v
    return _conv
