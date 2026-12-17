"""The app's accent colour: Penger's coral (default), the system's own accent, or Ice blue.

It is one small CSS provider that redefines libadwaita's accent colours, so every button, switch
and highlight follows. Light and dark follow the desktop: the provider is rebuilt when that changes,
because text in the accent colour needs a deeper shade on a light window. The choice is a one-word
file, ~/.config/penger/theme.
"""
from gi.repository import Adw, Gdk, Gtk

from . import client

THEMES = {  # name -> (title, background, text on it, accent text on light, accent text on dark)
    "penger": ("Penger", "#FF8A65", "#2B3440", "#B3471F", "#FF8A65"),
    "system": ("System accent", None, None, None, None),
    "ice": ("Ice", "#4FC3F7", "#0B2A3A", "#01579B", "#4FC3F7"),
}
DEFAULT = "penger"
FILE = client.CONF / "theme"
_provider = []


def current():
    try:
        name = FILE.read_text().strip()
    except OSError:
        return DEFAULT
    return name if name in THEMES else DEFAULT


def css(name, dark):
    """The CSS for a theme (empty for the system accent)."""
    _title, bg, fg, light, deep = THEMES[name]
    if bg is None:
        return ""
    accent = deep if dark else light
    return (f"@define-color accent_bg_color {bg};\n@define-color accent_fg_color {fg};\n"
            f"@define-color accent_color {accent};\n"
            f":root {{ --accent-bg-color: {bg}; --accent-fg-color: {fg}; --accent-color: {accent}; }}\n")


def apply():
    """(Re)install the provider for the current theme and the desktop's light or dark."""
    display = Gdk.Display.get_default()
    if display is None:
        return
    if not _provider:
        _provider.append(Gtk.CssProvider())
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: apply())
    provider = _provider[0]
    Gtk.StyleContext.remove_provider_for_display(display, provider)
    text = css(current(), Adw.StyleManager.get_default().get_dark())
    if text:
        provider.load_from_string(text)
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def choose(name):
    if name not in THEMES:
        return
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(name)
    apply()
