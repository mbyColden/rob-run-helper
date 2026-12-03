"""Global hotkeys via the Win32 RegisterHotKey API (no extra packages, no keyboard hooks)."""
from __future__ import annotations

import logging
import sys
import threading

log = logging.getLogger("robrun")

MODS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


def parse(combo: str) -> tuple[int, int]:
    """'ctrl+F12' -> (modifiers, virtual key code)."""
    parts = [p.strip().lower() for p in str(combo).split("+")]
    mods = 0
    for p in parts[:-1]:
        if p not in MODS:
            raise ValueError(f"unknown modifier in {combo!r}")
        mods |= MODS[p]
    key = parts[-1]
    if key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    elif len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key.upper())
    else:
        named = {"insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21,
                 "pagedown": 0x22, "pause": 0x13, "scrolllock": 0x91}
        if key not in named:
            raise ValueError(f"unknown key in {combo!r}")
        vk = named[key]
    return mods | MOD_NOREPEAT, vk


class HotkeyThread(threading.Thread):
    def __init__(self, actions: dict):
        super().__init__(daemon=True)
        self.actions = actions

    def run(self):
        if sys.platform != "win32":
            log.info("global hotkeys only work on Windows")
            return
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        ids = {}
        for i, (combo, fn) in enumerate(self.actions.items(), start=1):
            try:
                mods, vk = parse(combo)
            except ValueError as e:
                log.warning("hotkey skipped: %s", e)
                continue
            if user32.RegisterHotKey(None, i, mods, vk):
                ids[i] = fn
            else:
                log.warning("could not register hotkey %s (already used by another app?)", combo)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                try:
                    ids[msg.wParam]()
                except Exception:
                    log.exception("hotkey action failed")
