"""Small loading window shown while prices and icons load (can take a while on first launch)."""
from __future__ import annotations

import threading


def with_splash(work):
    """Runs work(step) on a thread while a splash window shows the current step.

    Returns work's result, or raises its exception. Falls back to running directly
    when no window can be shown.
    """
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception:
        return work(lambda _msg: None)

    from .branding import app_icon
    from .settings import BG, MUTED, TEXT, ACCENT, OFF
    from PIL import ImageTk

    root.overrideredirect(True)
    root.configure(bg=BG)
    root.attributes("-topmost", True)
    frame = tk.Frame(root, bg=BG, padx=24, pady=20, highlightthickness=1, highlightbackground=OFF)
    frame.pack()
    logo = ImageTk.PhotoImage(app_icon(56), master=root)
    tk.Label(frame, image=logo, bg=BG).grid(row=0, column=0, rowspan=2, padx=(0, 16))
    fam = "Segoe UI"
    tk.Label(frame, text="ROB RUN helper", font=(fam, 15, "bold"), fg=TEXT, bg=BG).grid(row=0, column=1, sticky="w")
    msg = tk.StringVar(value="Démarrage…")
    tk.Label(frame, textvariable=msg, font=(fam, 9), fg=MUTED, bg=BG, width=46, anchor="w").grid(row=1, column=1, sticky="w")
    bar = tk.Canvas(frame, width=360, height=3, bg=OFF, highlightthickness=0)
    bar.grid(row=2, column=0, columnspan=2, sticky="we", pady=(16, 0))
    seg = bar.create_rectangle(0, 0, 90, 3, fill=ACCENT, width=0)
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")

    result: dict = {}

    def run():
        try:
            result["value"] = work(lambda text: result.__setitem__("msg", text))  # Tk is not thread-safe: poll() shows it
        except BaseException as e:  # noqa: BLE001 - re-raised on the main thread
            result["error"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    pos = [0]

    def poll():
        if not t.is_alive():
            root.destroy()
            return
        if result.get("msg") and result["msg"] != msg.get():
            msg.set(result["msg"])
        pos[0] = (pos[0] + 6) % 450
        bar.coords(seg, pos[0] - 90, 0, pos[0], 3)
        root.after(16, poll)

    poll()
    root.mainloop()
    del msg, bar, logo, root
    import gc
    gc.collect()  # free this window's Tk objects here, on the main thread (see tkfix.py)
    if "error" in result:
        raise result["error"]
    return result["value"]
