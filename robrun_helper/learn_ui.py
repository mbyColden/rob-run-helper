"""Small "what is this item?" window opened by F6 (see learn.py)."""
from __future__ import annotations

import tkinter as tk
import unicodedata

from .settings import ACCENT, BG, CARD, LINE, MUTED, TEXT


def _norm(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def label(it, same_name: bool) -> str:
    """Item name, plus what tells apart items sharing a name (the safe keys all are "Safe Key")."""
    if not same_name:
        return it.name
    if it.is_key and it.text:
        from .app import key_note
        return f"{it.name} · {key_note(it.text)}"
    return f"{it.name} · {it.slug}"


def search(items: dict, query: str, limit: int = 60) -> list[tuple[str, str]]:
    """(slug, label) of the items matching every word typed (name, slug or key text), best first."""
    words = _norm(query).split()
    count: dict[str, int] = {}
    for it in items.values():
        count[it.name] = count.get(it.name, 0) + 1
    hits = []
    for slug, it in items.items():
        lab = label(it, count[it.name] > 1)
        n = _norm(lab)
        if all(w in n or w in slug for w in words):
            hits.append((not _norm(it.name).startswith(words[0]) if words else False, len(it.name), n, lab, slug))
    hits.sort()
    return [(slug, lab) for *_, lab, slug in hits[:limit]]


def ask_item(root, app, current: str | None, done):
    """done(slug or None, reject_current: bool) is called once, when the user picks."""
    win = tk.Toplevel(root)
    win.title("Corriger · ROB RUN helper")
    win.configure(bg=BG, padx=16, pady=14)
    win.attributes("-topmost", True)
    win.resizable(False, False)
    answered = []

    def finish(slug, reject):
        if not answered:
            answered.append(1)
            win.destroy()
            done(slug, reject)

    title = f"Encadré comme « {current} »" if current else "Objet non reconnu"
    tk.Label(win, text=title, font=("Segoe UI", 12, "bold"), fg=TEXT, bg=BG).pack(anchor="w")
    tk.Label(win, text="Tape le nom de l'objet (en anglais, comme sur MetaForge) ou un lieu pour une clé :", fg=MUTED, bg=BG,
             font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 6))
    q = tk.StringVar()
    entry = tk.Entry(win, textvariable=q, font=("Segoe UI", 11), bg=CARD, fg=TEXT, insertbackground=TEXT,
                     relief="flat", highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT, width=38)
    entry.pack(fill="x", ipady=4)
    lb = tk.Listbox(win, height=10, width=60, bg=CARD, fg=TEXT, selectbackground=ACCENT, selectforeground="#141517",
                    relief="flat", highlightthickness=0, font=("Segoe UI", 10), activestyle="none")
    lb.pack(fill="both", pady=(6, 8))
    shown: list[str] = []

    def refresh(*_):
        shown.clear()
        lb.delete(0, "end")
        for slug, name in search(app.data.items, q.get()):
            shown.append(slug)
            lb.insert("end", name)
        if shown:
            lb.selection_set(0)

    def pick(*_):
        sel = lb.curselection()
        if sel:
            finish(shown[sel[0]], current is not None)

    q.trace_add("write", refresh)
    entry.bind("<Return>", pick)
    entry.bind("<Down>", lambda e: (lb.focus_set(), lb.selection_set(0)))
    lb.bind("<Double-Button-1>", pick)
    lb.bind("<Return>", pick)
    win.bind("<Escape>", lambda e: finish(None, False))
    win.protocol("WM_DELETE_WINDOW", lambda: finish(None, False))

    bar = tk.Frame(win, bg=BG)
    bar.pack(fill="x")
    tk.Button(bar, text="Valider", command=pick, bg=ACCENT, fg="#141517", relief="flat", padx=12).pack(side="right")
    if current:
        tk.Button(bar, text="Pas ça (retirer le cadre)", command=lambda: finish(None, True), bg=CARD, fg=TEXT,
                  relief="flat", padx=10).pack(side="left")
    tk.Label(win, text="Retenu sur ce PC et réutilisé à chaque scan. Réglages › Oublier les corrections.",
             fg=MUTED, bg=BG, font=("Segoe UI", 8)).pack(anchor="w", pady=(10, 0))
    refresh()
    win.update_idletasks()
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    win.geometry(f"+{(sw - win.winfo_reqwidth()) // 2}+{(sh - win.winfo_reqheight()) // 2}")
    win.lift()
    win.focus_force()
    entry.focus_set()
    return win
