"""Settings window (Tk): toggles that apply instantly and are saved in config.json."""
from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from tkinter import font as tkfont

from . import __version__
from .render import TIERS, KEY, LIME

BG = "#141517"
CARD = "#1c1d20"
LINE = "#2a2c30"
TEXT = "#ecebe8"
MUTED = "#8d8f94"
ACCENT = "#c6f432"
OFF = "#3a3c41"


def _hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(rgb[:3])


TIER_ROWS = [  # (config key, label, hint, colour)
    ("or", "Or", "caisses à 500K", _hex(TIERS[0][1])),
    ("violet", "Violet", "caisses à 150K", _hex(TIERS[1][1])),
    ("vert", "Vert", "caisses à 50K", _hex(TIERS[2][1])),
]
SENSITIVITY = [("Prudente", 0.85), ("Normale", 0.80), ("Large", 0.75)]
MIN_PRICES = [("Tous", 0), ("≥ 1K", 1_000), ("≥ 5K", 5_000), ("≥ 10K", 10_000)]


class Toggle(tk.Canvas):
    """iOS-style switch."""
    W, H = 44, 24

    def __init__(self, master, value: bool, command, bg=CARD):
        super().__init__(master, width=self.W, height=self.H, bg=bg, highlightthickness=0, cursor="hand2")
        self.value, self.command = value, command
        self.bind("<Button-1>", lambda e: self.set(not self.value, notify=True))
        self._draw()

    def set(self, value: bool, notify=False):
        self.value = bool(value)
        self._draw()
        if notify:
            self.command(self.value)

    def _draw(self):
        self.delete("all")
        W, H, r = self.W, self.H, self.H // 2
        c = ACCENT if self.value else OFF
        self.create_oval(0, 0, H, H, fill=c, outline=c)
        self.create_oval(W - H, 0, W, H, fill=c, outline=c)
        self.create_rectangle(r, 0, W - r, H, fill=c, outline=c)
        x = W - r if self.value else r
        knob = "#141517" if self.value else "#c9cacd"
        self.create_oval(x - r + 3, 3, x + r - 3, H - 3, fill=knob, outline=knob)


class Segmented(tk.Frame):
    """A row of mutually exclusive pill buttons."""

    def __init__(self, master, options: list[tuple[str, object]], value, command, fonts):
        super().__init__(master, bg=CARD)
        self.options, self.command, self.labels = options, command, []
        for i, (label, v) in enumerate(options):
            lb = tk.Label(self, text=label, font=fonts["small_b"], padx=10, pady=4, cursor="hand2")
            lb.pack(side="left", padx=(0 if i == 0 else 4, 0))
            lb.bind("<Button-1>", lambda e, v=v: self.set(v, notify=True))
            self.labels.append(lb)
        self.set(value)

    def set(self, value, notify=False):
        best = min(range(len(self.options)), key=lambda i: abs(self.options[i][1] - value))
        for i, lb in enumerate(self.labels):
            on = i == best
            lb.configure(bg=ACCENT if on else OFF, fg="#141517" if on else TEXT)
        if notify:
            self.command(self.options[best][1])


class SettingsWindow:
    """Built lazily on the overlay's Tk root; show() brings it to the front."""

    def __init__(self, root: tk.Misc, app):
        self.root, self.app = root, app
        self.win: tk.Toplevel | None = None
        self.widgets: dict[str, object] = {}

    # -- fonts --------------------------------------------------------------
    def _fonts(self):
        fam = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
        return {
            "title": tkfont.Font(family=fam, size=15, weight="bold"),
            "h": tkfont.Font(family=fam, size=9, weight="bold"),
            "body": tkfont.Font(family=fam, size=10),
            "body_b": tkfont.Font(family=fam, size=10, weight="bold"),
            "small": tkfont.Font(family=fam, size=9),
            "small_b": tkfont.Font(family=fam, size=9, weight="bold"),
            "mono": tkfont.Font(family="Consolas" if sys.platform == "win32" else "DejaVu Sans Mono", size=9, weight="bold"),
        }

    # -- public -------------------------------------------------------------
    def show(self):
        if self.win is None or not self.win.winfo_exists():
            self._build()
        self.refresh()
        self.win.deiconify()
        self.win.lift()
        self.win.attributes("-topmost", True)
        self.win.after(200, lambda: self.win.attributes("-topmost", False))
        self.win.focus_force()

    def refresh(self):
        """Re-read config + app state into the widgets (e.g. after a hotkey toggled something)."""
        if self.win is None or not self.win.winfo_exists():
            return
        cfg = self.app.cfg
        for key, *_ in TIER_ROWS:
            self.widgets[f"tier:{key}"].set(cfg.tiers.get(key, True))
        for name in ("show_keys", "show_all_prices", "read_stacks", "show_panel"):
            self.widgets[name].set(getattr(cfg, name))
        self.widgets["auto"].set(self.app.auto)
        self.widgets["threshold"].set(cfg.threshold)
        self.widgets["min_price"].set(cfg.min_price_to_show)
        self.status_var.set(self.app.state_text())
        if getattr(self, "forget_btn", None) is not None:
            self.forget_btn.configure(text=self._forget_text())
        self.select(getattr(self, "_page", "settings"))

    # -- building -------------------------------------------------------------
    def _build(self):
        f = self.fonts = self._fonts()
        win = self.win = tk.Toplevel(self.root, bg=BG)
        win.title("ROB RUN helper · Réglages")
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        win.bind("<Escape>", lambda e: win.withdraw())
        icon = self.app.icon_photo(win)
        if icon is not None:
            win.iconphoto(False, icon)

        outer = tk.Frame(win, bg=BG, padx=18, pady=16)
        outer.pack(fill="both", expand=True)

        # header
        head = tk.Frame(outer, bg=BG)
        head.pack(fill="x")
        logo = self.app.icon_photo(win, 40)
        if logo is not None:
            tk.Label(head, image=logo, bg=BG).pack(side="left", padx=(0, 12))
            head.logo = logo
        titles = tk.Frame(head, bg=BG)
        titles.pack(side="left", fill="x")
        tk.Label(titles, text="ROB RUN helper", font=f["title"], fg=TEXT, bg=BG).pack(anchor="w")
        self.status_var = tk.StringVar()
        tk.Label(titles, textvariable=self.status_var, font=f["small"], fg=MUTED, bg=BG).pack(anchor="w")
        tk.Label(head, text=f"v{__version__}", font=f["small"], fg=MUTED, bg=BG).pack(side="right", anchor="n")

        # tabs
        tabs = tk.Frame(outer, bg=BG)
        tabs.pack(fill="x", pady=(14, 0))
        body = tk.Frame(outer, bg=BG)
        body.pack(fill="both", expand=True)
        self.pages = {"settings": tk.Frame(body, bg=BG), "raids": tk.Frame(body, bg=BG)}
        self.tab_buttons = {}
        for key, label in (("settings", "Réglages"), ("raids", "Raids")):
            b = tk.Label(tabs, text=label, font=f["body_b"], padx=16, pady=5, cursor="hand2",
                         highlightthickness=1)
            b.pack(side="left", padx=(0, 6))
            b.bind("<Button-1>", lambda e, key=key: self.select(key))
            self.tab_buttons[key] = b
        outer_main = outer
        outer = self.pages["settings"]

        # collections
        card = self._card(outer, "COLLECTIONS À ENCADRER")
        for key, label, hint, colour in TIER_ROWS:
            self._row(card, label, hint, f"tier:{key}",
                      lambda v, key=key: self._set_tier(key, v), swatch=colour)
        self._row(card, "Panneau Collections", "progression des collections à l'écran", "show_panel",
                  lambda v: self._set("show_panel", v))

        # display
        card = self._card(outer, "AFFICHAGE")
        self._row(card, "Clés", "ce que chaque clé ouvre", "show_keys", lambda v: self._set("show_keys", v),
                  swatch=_hex(KEY))
        self._row(card, "Prix de tous les objets", "petite étiquette sur chaque case", "show_all_prices",
                  lambda v: self._set("show_all_prices", v), swatch=_hex(LIME))
        self._row(card, "Quantités des piles", "prix × nombre d'objets", "read_stacks",
                  lambda v: self._set("read_stacks", v))
        self._choice(card, "Prix affichés", "masque les petits prix", "min_price", MIN_PRICES,
                     self.app.cfg.min_price_to_show, lambda v: self._set("min_price_to_show", v))

        # detection
        card = self._card(outer, "DÉTECTION")
        self._row(card, "Scan automatique", "dès qu'un inventaire est ouvert", "auto", self._set_auto)
        self._choice(card, "Sensibilité", "« Large » trouve plus, « Prudente » se trompe moins", "threshold",
                     SENSITIVITY, self.app.cfg.threshold, lambda v: self._set("threshold", v))

        # hotkeys
        card = self._card(outer, "RACCOURCIS")
        hk = self.app.cfg.hotkeys
        grid = tk.Frame(card, bg=CARD)
        grid.pack(fill="x", padx=(36, 14), pady=(8, 8))
        rows = [(hk.get("settings", "F1"), "Réglages"), (hk["auto"], "Pause / reprise"), (hk["scan"], "Scan immédiat"),
                (hk.get("raid", "F2"), "Marquer une base (carte)"), (hk.get("teach", "F6"), "Corriger l'objet sous la souris"),
                (hk["clear"], "Effacer"),
                (hk["calibrate"], "Recalibrer"), (hk["quit"], "Quitter")]
        for i, (key, label) in enumerate(rows):
            cell = tk.Frame(grid, bg=CARD)
            cell.grid(row=i // 2, column=i % 2, sticky="w", pady=3, padx=(0, 18))
            tk.Label(cell, text=key.upper(), font=f["mono"], fg=TEXT, bg=OFF, padx=6, pady=1).pack(side="left")
            tk.Label(cell, text=label, font=f["small"], fg=MUTED, bg=CARD, padx=8).pack(side="left")

        from .raids_tab import RaidsTab
        self.raids_tab = RaidsTab(self.pages["raids"], self.app, f)
        outer = outer_main
        self.select(getattr(self, "_page", "settings"))

        # buttons
        bar = tk.Frame(outer, bg=BG)
        bar.pack(fill="x", pady=(14, 0))
        self._button(bar, "Recalibrer", self.app.request_calibrate).pack(side="left")
        self._button(bar, "Dossier", self._open_folder).pack(side="left", padx=8)
        self.forget_btn = self._button(bar, self._forget_text(), self.app.forget_corrections)
        self.forget_btn.pack(side="left")
        self._button(bar, "Quitter", self.app.quit, danger=True).pack(side="right")
        tk.Label(outer, text="Lit uniquement l'écran. Ne touche jamais au jeu.", font=f["small"], fg=MUTED,
                 bg=BG).pack(anchor="w", pady=(12, 0))

        def keep_status_fresh():  # e.g. "Configuration automatique" turns into "Actif" once set up
            if win.winfo_exists():
                if win.winfo_viewable():
                    self.status_var.set(self.app.state_text())
                win.after(1000, keep_status_fresh)
        keep_status_fresh()

        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        win.geometry(f"+{(sw - w) // 2}+{max(0, (sh - h) // 2 - 40)}")

    def select(self, key: str):
        """Shows one tab (Réglages / Raids)."""
        self._page = key
        if self.win is None or not self.win.winfo_exists():
            return
        for k, page in self.pages.items():
            page.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        n = len(self.app.raids.raids)
        self.tab_buttons["raids"].configure(text=f"Raids  {n}" if n else "Raids")
        for k, b in self.tab_buttons.items():
            on = k == key
            b.configure(bg=ACCENT if on else CARD, fg="#141517" if on else TEXT,
                        highlightbackground=ACCENT if on else LINE)
        if key == "raids":
            self.raids_tab.refresh()

    def show_raids(self):
        self.show()
        self.select("raids")

    def _card(self, parent, title: str) -> tk.Frame:
        tk.Label(parent, text=title, font=self.fonts["h"], fg=MUTED, bg=BG).pack(anchor="w", pady=(16, 6))
        card = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="x")
        return card

    def _row(self, card, label, hint, name, command, swatch: str | None = None):
        f = self.fonts
        row = tk.Frame(card, bg=CARD, padx=14, pady=7)
        row.pack(fill="x")
        self._dot(row, swatch)
        txt = tk.Frame(row, bg=CARD)
        txt.pack(side="left", fill="x", expand=True)
        tk.Label(txt, text=label, font=f["body_b"], fg=TEXT, bg=CARD).pack(anchor="w")
        tk.Label(txt, text=hint, font=f["small"], fg=MUTED, bg=CARD).pack(anchor="w")
        t = Toggle(row, False, command)
        t.pack(side="right")
        self.widgets[name] = t

    @staticmethod
    def _dot(row, colour: str | None):
        """Colour dot in front of a row (an empty slot keeps every label aligned)."""
        dot = tk.Canvas(row, width=12, height=12, bg=CARD, highlightthickness=0)
        if colour:
            dot.create_oval(1, 1, 11, 11, fill=colour, outline=colour)
        dot.pack(side="left", padx=(0, 10))

    def _choice(self, card, label, hint, name, options, value, command):
        f = self.fonts
        row = tk.Frame(card, bg=CARD, padx=14, pady=7)
        row.pack(fill="x")
        self._dot(row, None)
        txt = tk.Frame(row, bg=CARD)
        txt.pack(side="left", fill="x", expand=True)
        tk.Label(txt, text=label, font=f["body_b"], fg=TEXT, bg=CARD).pack(anchor="w")
        tk.Label(txt, text=hint, font=f["small"], fg=MUTED, bg=CARD).pack(anchor="w")
        seg = Segmented(row, options, value, command, f)
        seg.pack(side="right", padx=(12, 0))
        self.widgets[name] = seg

    def _button(self, parent, text, command, danger=False):
        f = self.fonts
        fg = "#f87171" if danger else TEXT
        b = tk.Label(parent, text=text, font=f["body_b"], fg=fg, bg=CARD, padx=14, pady=6, cursor="hand2",
                     highlightthickness=1, highlightbackground=LINE)
        b.bind("<Button-1>", lambda e: command())
        b.bind("<Enter>", lambda e: b.configure(bg=OFF))
        b.bind("<Leave>", lambda e: b.configure(bg=CARD))
        return b

    # -- actions --------------------------------------------------------------
    def _set(self, name, value):
        setattr(self.app.cfg, name, value)
        self.app.settings_changed()

    def _set_tier(self, key, value):
        self.app.cfg.tiers = {**self.app.cfg.tiers, key: bool(value)}
        self.app.settings_changed()

    def _set_auto(self, value):
        if bool(value) != self.app.auto:
            self.app.toggle_auto()

    def _forget_text(self) -> str:
        n = len(self.app.learned)
        return f"Oublier les corrections ({n})" if n else "Aucune correction"

    def _open_folder(self):
        from .data import app_dir
        p = str(app_dir())
        if sys.platform == "win32":
            os.startfile(p)  # noqa: S606 - opens our own settings folder in Explorer
        else:
            subprocess.Popen(["xdg-open", p])
