"""The on-screen overlay window.

On Windows it is a per-pixel-alpha layered window (UpdateLayeredWindow): real
transparency, soft glows, click-through, always on top, hidden from screenshots.
Elsewhere (development only) it falls back to a plain Tk preview window.
"""
from __future__ import annotations

import queue
import sys
import time

from .render import Box, MapMark, MapPanel, SetView, render

__all__ = ["Overlay", "Box"]


class _LayeredWindow:
    """Minimal Win32 layered window driven by ctypes (runs on the thread that creates it)."""

    def __init__(self, x: int, y: int, w: int, h: int):
        import ctypes
        from ctypes import wintypes as wt
        self.ct, self.wt = ctypes, wt
        self.x, self.y, self.w, self.h = x, y, w, h
        u32 = self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        g32 = self.gdi32 = ctypes.WinDLL("gdi32")
        k32 = ctypes.WinDLL("kernel32")

        LRESULT = ctypes.c_ssize_t
        self.WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        u32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u32.DefWindowProcW.restype = LRESULT

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", self.WNDPROC),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE),
                        ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                        ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]

        self._proc = self.WNDPROC(lambda h, m, wp, lp: u32.DefWindowProcW(h, m, wp, lp))  # keep a reference
        k32.GetModuleHandleW.restype = wt.HMODULE
        hinst = k32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = "RobRunHelperOverlay"
        u32.RegisterClassExW(ctypes.byref(wc))

        WS_POPUP = 0x80000000
        ex = 0x80000 | 0x20 | 0x8 | 0x80 | 0x08000000  # LAYERED | TRANSPARENT | TOPMOST | TOOLWINDOW | NOACTIVATE
        u32.CreateWindowExW.restype = wt.HWND
        u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
        self.hwnd = u32.CreateWindowExW(ex, "RobRunHelperOverlay", "ROB RUN helper", WS_POPUP,
                                        x, y, w, h, None, None, hinst, None)
        if not self.hwnd:
            raise OSError(f"CreateWindowExW failed ({ctypes.get_last_error()})")
        for fn, args in (("ShowWindow", [wt.HWND, ctypes.c_int]), ("DestroyWindow", [wt.HWND]),
                         ("SetWindowDisplayAffinity", [wt.HWND, wt.DWORD]),
                         ("SetWindowPos", [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]),
                         ("PeekMessageW", [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]),
                         ("TranslateMessage", [ctypes.POINTER(wt.MSG)]), ("DispatchMessageW", [ctypes.POINTER(wt.MSG)])):
            getattr(u32, fn).argtypes = args
        try:
            u32.SetWindowDisplayAffinity(self.hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE: keep it out of our own screenshots
        except Exception:
            pass
        u32.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE

        # off-screen 32-bit DIB that holds the picture
        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth, bmi.biHeight, bmi.biPlanes, bmi.biBitCount = w, -h, 1, 32  # top-down
        # every handle is pointer-sized: without these types ctypes passes them as 32-bit ints,
        # which fails ("int too long to convert") whenever Windows hands out a high handle value
        u32.GetDC.restype = wt.HDC
        u32.GetDC.argtypes = [wt.HWND]
        u32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
        u32.RegisterClassExW.argtypes = [ctypes.c_void_p]
        u32.RegisterClassExW.restype = wt.ATOM
        k32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        g32.CreateCompatibleDC.restype = wt.HDC
        g32.CreateCompatibleDC.argtypes = [wt.HDC]
        g32.SelectObject.restype = wt.HGDIOBJ
        g32.DeleteDC.argtypes = [wt.HDC]
        g32.DeleteObject.argtypes = [wt.HGDIOBJ]
        g32.CreateDIBSection.restype = wt.HBITMAP
        g32.CreateDIBSection.argtypes = [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
        g32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
        self.screen_dc = u32.GetDC(None)
        self.mem_dc = g32.CreateCompatibleDC(self.screen_dc)
        self.bits = ctypes.c_void_p()
        self.hbmp = g32.CreateDIBSection(self.screen_dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        g32.SelectObject(self.mem_dc, self.hbmp)

        class BLENDFUNCTION(ctypes.Structure):
            _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                        ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

        self.blend = BLENDFUNCTION(0, 0, 255, 1)  # AC_SRC_OVER, per-pixel alpha
        u32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE),
                                            wt.HDC, ctypes.POINTER(wt.POINT), wt.DWORD, ctypes.POINTER(BLENDFUNCTION),
                                            wt.DWORD]
        self.msg = wt.MSG()

    def show(self, img):
        """Display a PIL RGBA image of exactly the window size."""
        # premultiplied BGRA, done in Pillow's C code (about 6x faster than with numpy)
        buf = img.convert("RGBa").tobytes("raw", "BGRa")
        self.ct.memmove(self.bits, buf, len(buf))
        wt = self.wt
        self.user32.UpdateLayeredWindow(self.hwnd, self.screen_dc, self.ct.byref(wt.POINT(self.x, self.y)),
                                        self.ct.byref(wt.SIZE(self.w, self.h)), self.mem_dc,
                                        self.ct.byref(wt.POINT(0, 0)), 0, self.ct.byref(self.blend), 2)  # ULW_ALPHA
        self.user32.SetWindowPos(self.hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # stay on top, no move/size/activate

    def pump(self):
        u32, ct = self.user32, self.ct
        while u32.PeekMessageW(ct.byref(self.msg), None, 0, 0, 1):  # PM_REMOVE
            u32.TranslateMessage(ct.byref(self.msg))
            u32.DispatchMessageW(ct.byref(self.msg))

    def close(self):
        self.user32.DestroyWindow(self.hwnd)
        self.gdi32.DeleteDC(self.mem_dc)
        self.gdi32.DeleteObject(self.hbmp)
        self.user32.ReleaseDC(None, self.screen_dc)


class Overlay:
    """Thread-safe overlay: other threads queue work with call(); run() owns the window."""

    def __init__(self, monitor: dict, ui_scale: float = 1.0, panel_pos: tuple[int, int] = (24, 300)):
        self.mon = monitor
        self.ui_scale = ui_scale
        self.panel_pos = panel_pos
        self._q: queue.Queue = queue.Queue()
        self._boxes: list[Box] = []
        self._sets: list[SetView] = []
        self._marks: list[MapMark] = []
        self._map_panel: MapPanel | None = None
        self._hint: str | None = None
        self._status: tuple[str, tuple] | None = None
        self._status_until = 0.0
        self._dirty = True
        self._running = True
        self.root = None

    # ---- API used by the app (call from any thread through call()) ------------
    def call(self, fn, *args):
        self._q.put((fn, args))

    def draw(self, boxes: list[Box], sets: list[SetView]):
        if (boxes, sets) != (self._boxes, self._sets):  # same picture: nothing to redraw
            self._boxes, self._sets = boxes, sets
            self._dirty = True

    def clear(self):
        if self._boxes or self._sets:
            self._boxes, self._sets = [], []
            self._dirty = True

    def draw_map(self, marks: list[MapMark], panel: MapPanel | None, hint: str | None):
        if (marks, panel, hint) != (self._marks, self._map_panel, self._hint):
            self._marks, self._map_panel, self._hint = marks, panel, hint
            self._dirty = True

    def clear_map(self):
        self.draw_map([], None, None)

    def status(self, text: str, color=(198, 244, 50, 255), ms: int = 2500):
        if isinstance(color, str):
            color = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
        self._status = (text, color)
        self._status_until = time.monotonic() + ms / 1000 if ms else float("inf")
        self._dirty = True

    def quit(self):
        self._running = False

    # ---- main loop -------------------------------------------------------------
    def _frame(self):
        return render((self.mon["width"], self.mon["height"]), self._boxes, self._sets, self.panel_pos,
                      self._status, self.ui_scale, self._marks, self._map_panel, self._hint)

    def _tick(self) -> bool:
        while True:
            try:
                fn, args = self._q.get_nowait()
            except queue.Empty:
                break
            fn(*args)
        if self._status and time.monotonic() > self._status_until:
            self._status = None
            self._dirty = True
        if self._dirty:
            self._dirty = False
            return True
        return False

    def run(self, on_root=None):
        """Runs the window on this thread until quit(). A hidden Tk root drives the loop so
        other windows (the settings) can live on the same thread; on_root(root) builds them."""
        import tkinter as tk
        root = tk.Tk()
        self.root = root
        root.withdraw()
        root.title("ROB RUN helper")
        if on_root is not None:
            on_root(root)
        if sys.platform == "win32":
            win = _LayeredWindow(self.mon["left"], self.mon["top"], self.mon["width"], self.mon["height"])

            def loop():
                if not self._running:
                    win.close()
                    root.destroy()
                    return
                win.pump()
                if self._tick():
                    win.show(self._frame())
                root.after(16, loop)
        else:
            loop = self._tk_preview(root)
        loop()
        root.mainloop()

    def _tk_preview(self, root):
        """Non-Windows fallback, for development: shows the overlay over a dark background."""
        import tkinter as tk
        from PIL import Image, ImageTk
        top = tk.Toplevel(root)
        top.title("ROB RUN helper (preview)")
        label = tk.Label(top, bd=0)
        label.pack()

        def loop():
            if not self._running:
                root.destroy()
                return
            if self._tick():
                bg = Image.new("RGBA", (self.mon["width"], self.mon["height"]), (40, 44, 48, 255))
                bg.alpha_composite(self._frame())
                label.img = ImageTk.PhotoImage(bg)
                label.configure(image=label.img)
            root.after(16, loop)
        return loop
