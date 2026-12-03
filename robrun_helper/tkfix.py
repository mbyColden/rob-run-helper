"""Keeps Tk from aborting the whole program when Python frees a Tk object on another thread.

Python's garbage collector runs on whichever thread happens to allocate memory, here often
a scan thread. If it frees a Tk variable or image there (one left over from the loading
window or a closed popup), Tcl aborts the process: "Tcl_AsyncDelete: async handler deleted
by the wrong thread". Such objects are now freed only on the main (Tk) thread; elsewhere
they are left alone, which costs a few bytes at most.
"""
from __future__ import annotations

import threading


def _main_only(cls, attr="__del__"):
    orig = getattr(cls, attr, None)
    if orig is None or getattr(orig, "_main_only", False):
        return

    def guarded(self, *a, **k):
        if threading.current_thread() is threading.main_thread():
            try:
                orig(self, *a, **k)
            except Exception:  # noqa: BLE001 - interpreter already gone
                pass

    guarded._main_only = True
    setattr(cls, attr, guarded)


def install():
    import tkinter
    _main_only(tkinter.Variable)
    _main_only(tkinter.Image)
    try:
        from PIL import ImageTk
        _main_only(ImageTk.PhotoImage)
    except ImportError:
        pass
