"""The "Raids" tab of the settings window: every raided base with its timer and note."""
from __future__ import annotations

import tkinter as tk

from .raids import DELAYS_MIN, age_color, age_text, delay_text
from .settings import ACCENT, BG, CARD, LINE, MUTED, OFF, TEXT, Segmented, Toggle, _hex

RED = "#f87171"
LIST_H = 330  # height of the scrolling list


class RaidsTab:
    def __init__(self, parent: tk.Frame, app, fonts: dict):
        self.app, self.f = app, fonts
        self.parent = parent
        self.rows: dict[str, dict] = {}
        self._confirm_clear = False

        tk.Label(parent, text="BASES RAIDÉES", font=fonts["h"], fg=MUTED, bg=BG).pack(anchor="w", pady=(16, 6))
        box = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x")
        self.canvas = tk.Canvas(box, bg=CARD, highlightthickness=0, height=LIST_H, width=600)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=CARD)
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw", tags="inner")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure("inner", width=e.width))
        for w in (self.canvas, self.inner):
            w.bind("<MouseWheel>", self._wheel)
            w.bind("<Button-4>", lambda e: self.canvas.yview_scroll(-2, "units"))
            w.bind("<Button-5>", lambda e: self.canvas.yview_scroll(2, "units"))

        tk.Label(parent, text="DÉLAI", font=fonts["h"], fg=MUTED, bg=BG).pack(anchor="w", pady=(16, 6))
        card = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="x")
        row = self._setting_row(card, "Raidable à nouveau après", "la base passe au vert après ce délai")
        self.delay = Segmented(row, [(delay_text(m), m) for m in DELAYS_MIN], app.raids.delay_min,
                               self._set_delay, fonts)
        self.delay.pack(side="right")
        row = self._setting_row(card, "Afficher sur la carte", "bases marquées + panneau quand la carte est ouverte")
        self.show = Toggle(row, app.raids.show_on_map, self._set_show)
        self.show.pack(side="right")

        bar = tk.Frame(parent, bg=BG)
        bar.pack(fill="x", pady=(12, 0))
        self.clear_btn = tk.Label(bar, text="Tout effacer", font=fonts["body_b"], fg=RED, bg=CARD, padx=14, pady=6,
                                  cursor="hand2", highlightthickness=1, highlightbackground=LINE)
        self.clear_btn.pack(side="left")
        self.clear_btn.bind("<Button-1>", lambda e: self._clear())
        key = app.cfg.hotkeys.get("raid", "F2")
        tk.Label(bar, text=f"{key} sur une base de la carte : marquer / démarquer", font=fonts["small"], fg=MUTED,
                 bg=BG).pack(side="right")
        self._tick()

    # -- list -------------------------------------------------------------------
    def refresh(self):
        """Rebuilds the list when bases were added or removed; otherwise just updates timers."""
        raids = self.app.raids.sorted_raids()
        if [r.id for r in raids] != list(self.rows):
            for w in self.inner.winfo_children():
                w.destroy()
            self.rows = {}
            if not raids:
                self._empty()
            for i, r in enumerate(raids):
                self._make_row(r, first=i == 0)
        self.delay.set(self.app.raids.delay_min)
        self.show.set(self.app.raids.show_on_map)
        self._update_times()

    def _empty(self):
        f = self.f
        box = tk.Frame(self.inner, bg=CARD, pady=60)
        box.pack(fill="x")
        tk.Label(box, text="Aucune base raidée pour l'instant", font=f["body_b"], fg=TEXT, bg=CARD).pack()
        key = self.app.cfg.hotkeys.get("raid", "F2")
        tk.Label(box, text=f"Ouvre la carte en jeu, vise une base avec la souris et appuie sur {key}.\n"
                           "Ça marche aussi quand tu zoomes ou déplaces la carte.",
                 font=f["small"], fg=MUTED, bg=CARD, justify="center").pack(pady=(6, 0))

    def _make_row(self, r, first: bool):
        f = self.f
        if not first:
            tk.Frame(self.inner, bg=LINE, height=1).pack(fill="x", padx=14)
        row = tk.Frame(self.inner, bg=CARD, padx=14, pady=8)
        row.pack(fill="x")
        dot = tk.Canvas(row, width=12, height=12, bg=CARD, highlightthickness=0)
        dot.pack(side="left", padx=(0, 10))
        texts = tk.Frame(row, bg=CARD)
        texts.pack(side="left", fill="x", expand=True)
        name = self._entry(texts, r.name, f["body_b"], TEXT, lambda v, i=r.id: self.app.raids.edit(i, name=v or "Base"))
        name.pack(anchor="w", fill="x")
        note = self._entry(texts, r.note, f["small"], MUTED, lambda v, i=r.id: self.app.raids.edit(i, note=v),
                           placeholder="ajouter une note (pseudo, défenses…)")
        note.pack(anchor="w", fill="x")

        delete = tk.Label(row, text="✕", font=f["body_b"], fg=RED, bg=CARD, padx=8, pady=4, cursor="hand2",
                          highlightthickness=1, highlightbackground=LINE)
        delete.pack(side="right")
        delete.bind("<Button-1>", lambda e, i=r.id: self._do(self.app.raids.remove, i))
        again = tk.Label(row, text="Relancer", font=f["small_b"], fg=TEXT, bg=CARD, padx=10, pady=5, cursor="hand2",
                         highlightthickness=1, highlightbackground=LINE)
        again.pack(side="right", padx=8)
        again.bind("<Button-1>", lambda e, i=r.id: self._do(self.app.raids.restart, i))
        for b in (delete, again):
            b.bind("<Enter>", lambda e, b=b: b.configure(bg=OFF))
            b.bind("<Leave>", lambda e, b=b: b.configure(bg=CARD))

        timer = tk.Frame(row, bg=CARD, width=130)
        timer.pack(side="right", padx=(8, 0))
        when = tk.Label(timer, font=f["body_b"], bg=CARD, anchor="w", width=13)
        when.pack(anchor="w")
        bar = tk.Canvas(timer, width=120, height=4, bg=OFF, highlightthickness=0)
        bar.pack(anchor="w", pady=(3, 0))
        for w in (row, texts, timer):
            w.bind("<MouseWheel>", self._wheel)
        self.rows[r.id] = {"dot": dot, "when": when, "bar": bar}

    def _entry(self, parent, value, font, fg, on_save, placeholder=""):
        """A label-looking text field that saves on Enter or when leaving it."""
        var = tk.StringVar(value=value or "")
        e = tk.Entry(parent, textvariable=var, font=font, fg=fg, bg=CARD, insertbackground=TEXT, relief="flat",
                     highlightthickness=1, highlightbackground=CARD, highlightcolor=ACCENT, bd=0)

        def show_placeholder():
            if not var.get() and placeholder:
                e.configure(fg="#5b5d62")
                var.set(placeholder)
                e.placeholder = True

        def focus_in(_):
            if getattr(e, "placeholder", False):
                var.set("")
                e.configure(fg=fg)
                e.placeholder = False

        def save(_=None):
            if not getattr(e, "placeholder", False):
                on_save(var.get().strip())
            show_placeholder()
            self.parent.focus_set()

        e.bind("<FocusIn>", focus_in)
        e.bind("<FocusOut>", save)
        e.bind("<Return>", save)
        show_placeholder()
        return e

    def _update_times(self):
        book = self.app.raids
        for r in book.raids:
            w = self.rows.get(r.id)
            if not w:
                continue
            m = r.minutes()
            c = _hex(age_color(m, book.delay_min))
            w["dot"].delete("all")
            w["dot"].create_oval(1, 1, 11, 11, fill=c, outline=c)
            w["when"].configure(text=age_text(m, book.delay_min), fg=c)
            w["bar"].delete("all")
            w["bar"].create_rectangle(0, 0, round(120 * min(1, m / book.delay_min)), 4, fill=c, width=0)

    def _tick(self):
        try:
            if self.parent.winfo_exists():
                if self.parent.winfo_viewable():
                    self.refresh()
                self.parent.after(2000, self._tick)
        except tk.TclError:
            pass

    # -- actions ----------------------------------------------------------------
    def _do(self, fn, raid_id):
        fn(raid_id)
        self.refresh()
        self.app.raids_changed()

    def _set_delay(self, minutes):
        self.app.raids.delay_min = int(minutes)
        self.app.raids.save()
        self.refresh()
        self.app.raids_changed()

    def _set_show(self, value):
        self.app.raids.show_on_map = bool(value)
        self.app.raids.save()
        self.app.raids_changed()

    def _clear(self):
        if not self.app.raids.raids:
            return
        if not self._confirm_clear:  # first click arms, second click confirms
            self._confirm_clear = True
            self.clear_btn.configure(text="Confirmer ?", bg="#3a1d1d")
            self.clear_btn.after(3000, self._disarm)
            return
        self._disarm()
        self.app.raids.clear()
        self.refresh()
        self.app.raids_changed()

    def _disarm(self):
        self._confirm_clear = False
        try:
            self.clear_btn.configure(text="Tout effacer", bg=CARD)
        except tk.TclError:
            pass

    def _setting_row(self, card, label, hint):
        f = self.f
        row = tk.Frame(card, bg=CARD, padx=14, pady=8)
        row.pack(fill="x")
        txt = tk.Frame(row, bg=CARD)
        txt.pack(side="left", fill="x", expand=True)
        tk.Label(txt, text=label, font=f["body_b"], fg=TEXT, bg=CARD).pack(anchor="w")
        tk.Label(txt, text=hint, font=f["small"], fg=MUTED, bg=CARD).pack(anchor="w")
        return row

    def _wheel(self, e):
        self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")
