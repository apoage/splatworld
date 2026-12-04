"""Shared REQUIRE_* switches: turn silent environment skips into failures (mirrors REQUIRE_BLENDER).

REQUIRE_CUDA=1  -> a missing CUDA device FAILS the CUDA tests instead of skipping them.
REQUIRE_GODOT=1 -> a missing Godot binary FAILS the Godot tests instead of skipping them.
Godot lookup order: GODOT_BIN (explicit, never falls through if set) -> ~/godot/godot.
All functions take an injectable env so the logic is unit-testable.
"""
import os
from pathlib import Path

DEFAULT_GODOT = Path.home() / "godot" / "godot"


def _flag(name, env=None):
    return (os.environ if env is None else env).get(name) == "1"


def cuda_required(env=None):
    return _flag("REQUIRE_CUDA", env)


def godot_required(env=None):
    return _flag("REQUIRE_GODOT", env)


def resolve_godot(env=None, default=DEFAULT_GODOT):
    """GODOT_BIN -> ~/godot/godot. Returns a Path (may not exist: caller decides skip vs fail)."""
    env = os.environ if env is None else env
    explicit = env.get("GODOT_BIN")
    return Path(explicit) if explicit else default


def skip_cuda_unless_required(cuda_available, env=None):
    """skipif condition: skip only when CUDA is absent AND REQUIRE_CUDA is not set."""
    return (not cuda_available) and not cuda_required(env)


def skip_godot_unless_required(godot_path, env=None):
    return (not Path(godot_path).exists()) and not godot_required(env)
