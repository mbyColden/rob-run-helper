"""Every Win32 function called through ctypes must declare its argument types.

Without them ctypes converts handles to 32-bit ints, and the helper crashes at launch
("int too long to convert") as soon as Windows gives out a handle above 2**31 (v1.3.0 bug).
"""
import re
from pathlib import Path

SRC = Path(__file__).parents[1] / "robrun_helper"


def test_overlay_calls_have_argtypes():
    text = (SRC / "overlay.py").read_text("utf-8")
    called = set(re.findall(r"\b(?:u32|g32|k32|self\.user32|self\.gdi32)\.(\w+)\(", text))
    declared = set(re.findall(r"\.(\w+)\.argtypes\s*=", text))
    declared |= set(re.findall(r'\("(\w+)", \[', text))  # the (name, argtypes) table
    missing = called - declared
    assert not missing, f"no argtypes for {sorted(missing)}"


def test_no_handle_passed_to_untyped_windll():
    """windll.<dll>.<fn>(...) calls (no argtypes) may only take None, numbers, strings or byref()."""
    for p in SRC.glob("*.py"):
        for call in re.findall(r"windll\.\w+\.\w+\(([^)]*)\)", p.read_text("utf-8")):
            assert not re.search(r"\b(hwnd|hdc|handle|hbmp)\b", call, re.I), f"{p.name}: {call}"


def test_big_handle_round_trip():
    """A 64-bit handle value survives the declared types (what failed on Alex's PC)."""
    import ctypes
    from ctypes import wintypes as wt
    big = 0x7FF7_1234_5678
    proto = ctypes.CFUNCTYPE(ctypes.c_void_p, wt.HDC)
    echo = proto(lambda h: h)
    assert echo(big) == big
