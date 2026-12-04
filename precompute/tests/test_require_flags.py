"""Unit tests of the REQUIRE_CUDA / REQUIRE_GODOT flag + resolver logic (no GPU/Godot needed)."""
from pathlib import Path

import pytest
import torch

import require_flags as rf


def test_require_cuda_flag():
    assert rf.cuda_required({"REQUIRE_CUDA": "1"})
    assert not rf.cuda_required({"REQUIRE_CUDA": "0"})
    assert not rf.cuda_required({})


def test_require_godot_flag():
    assert rf.godot_required({"REQUIRE_GODOT": "1"})
    assert not rf.godot_required({"REQUIRE_GODOT": "0"})
    assert not rf.godot_required({})


def test_resolve_godot_order():
    d = Path("/nonexistent/default")
    assert rf.resolve_godot({"GODOT_BIN": "/x/g"}, default=d) == Path("/x/g")
    assert rf.resolve_godot({}, default=d) == d
    assert rf.resolve_godot({"GODOT_BIN": ""}, default=d) == d


def test_skip_cuda_logic():
    assert rf.skip_cuda_unless_required(False, {})
    assert not rf.skip_cuda_unless_required(False, {"REQUIRE_CUDA": "1"})
    assert not rf.skip_cuda_unless_required(True, {})


def test_skip_godot_logic(tmp_path):
    missing = tmp_path / "nope"
    present = tmp_path / "g"
    present.write_text("x")
    assert rf.skip_godot_unless_required(missing, {})
    assert not rf.skip_godot_unless_required(missing, {"REQUIRE_GODOT": "1"})
    assert not rf.skip_godot_unless_required(present, {})


def test_cuda_available_when_required():
    if rf.cuda_required():
        assert torch.cuda.is_available(), "REQUIRE_CUDA=1 but no CUDA device is visible"


def test_godot_available_when_required():
    if rf.godot_required():
        assert rf.resolve_godot().exists(), (
            f"REQUIRE_GODOT=1 but Godot not found at {rf.resolve_godot()} (GODOT_BIN -> ~/godot/godot)")
