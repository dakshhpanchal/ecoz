"""Ctrl+K: type a few letters to jump to a page, run an action or flip a setting.

Nothing is kept between openings: the list is built when the palette opens and dropped when it closes.
"""
from gi.repository import Adw, Gdk, Gtk

from .actions import QUICK

MAX_SHOWN = 12


def score(query, text):
    """How well query matches text (higher is better), or None. Every word must match; letters in order also do."""
    text = text.lower()
    total = 0
    for word in query.lower().split():
        at = text.find(word)
        if at >= 0:
            total += 100 - min(at, 50) + (20 if at == 0 or text[at - 1] == " " else 0)
            continue
        pos = 0
        for ch in word:  # "clpb" finds "Clipboard"
            pos = text.find(ch, pos) + 1
            if pos == 0:
                return None
        total += 20
    return total


def switch_rows(widget):
    """Every switch in a widget tree, found by walking it, so new settings join the palette on their own."""
    found = []
    child = widget.get_first_child()
    while child is not None:
        if isinstance(child, Adw.SwitchRow):
            found.append(child)
        found += switch_rows(child)
        child = child.get_next_sibling()
    return found


def entries(window):
    """[(title, kind, run)] for pages, actions and settings switches."""
    from .window import PAGES
    items = [(f"Go to {title}", "Page", lambda name=name: window.show_page(name))
             for name, (_m, _c, title, _i) in PAGES.items()]
    items += [(title, "Action", lambda run=run: run(window)) for _id, title, _icon, run in QUICK if _id != "commands"]
    items.append(("Pair a phone", "Action", lambda: window.show_page("settings").show_pairing()))
    from . import theme
    items += [(f"Accent: {title}", "Setting", lambda name=name: theme.choose(name))
              for name, (title, *_rest) in theme.THEMES.items()]
    settings = window.page("settings")
    settings.shown()  # reads the flag files, so the switches show their true state
    for row in switch_rows(settings.widget):
        def flip(row=row):
            row.set_active(not row.get_active())
            window.toast(f"{row.get_title()}: {'on' if row.get_active() else 'off'}")
        items.append((row.get_title(), "Setting", flip))
    return items


def search(items, query):
    if not query.strip():
        return [(t, k, r) for t, k, r in items if k != "Setting"][:MAX_SHOWN]
    scored = [(s, i, item) for i, item in enumerate(items) if (s := score(query, item[0])) is not None]
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [item for _s, _i, item in scored[:MAX_SHOWN]]


def open_palette(window):
    items = entries(window)
    entry = Gtk.SearchEntry(placeholder_text="Search pages, actions and settings…", hexpand=True)
    listbox = Gtk.ListBox(css_classes=["navigation-sidebar"], selection_mode=Gtk.SelectionMode.BROWSE)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=12, margin_bottom=12,
                  margin_start=12, margin_end=12)
    box.append(entry)
    box.append(Gtk.ScrolledWindow(child=listbox, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
    dialog = Adw.Dialog(child=box, title="Command palette", content_width=480, content_height=440,
                        focus_widget=entry)

    def refill(*_):
        listbox.remove_all()
        for title, kind, run in search(items, entry.get_text()):
            row = Gtk.ListBoxRow(child=_label(title, kind))
            row.run = run
            listbox.append(row)
        first = listbox.get_row_at_index(0)
        if first is not None:
            listbox.select_row(first)

    def run(row):
        if row is not None:
            dialog.close()
            row.run()

    def move(step):
        current = listbox.get_selected_row()
        row = listbox.get_row_at_index((current.get_index() if current else -1) + step)
        if row is not None:
            listbox.select_row(row)
        return True

    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", lambda _c, keyval, *_: {Gdk.KEY_Down: lambda: move(1), Gdk.KEY_Up: lambda: move(-1)}
                 .get(keyval, lambda: False)())
    entry.add_controller(keys)
    entry.connect("search-changed", refill)
    entry.connect("activate", lambda _e: run(listbox.get_selected_row()))
    listbox.connect("row-activated", lambda _l, row: run(row))
    refill()
    dialog.present(window)
    return dialog


def _label(title, kind):
    box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
    box.append(Gtk.Label(label=title, xalign=0, hexpand=True))
    box.append(Gtk.Label(label=kind, css_classes=["dim-label", "caption"]))
    return box
