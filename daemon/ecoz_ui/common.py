"""Small pieces the pages share: settings switches backed by flag files, and formatting."""
import time

from gi.repository import Adw

from . import client

CONF = client.CONF

# Icons that some themes lack (Yaru has no notifications-symbolic or note-symbolic; Breeze has them
# but lacks the Adwaita names): the first is used when the theme has it, otherwise the second.
FALLBACK_ICONS = {"notifications-symbolic": "preferences-system-notifications-symbolic",
                  "note-symbolic": "document-edit-symbolic"}


def themed(name):
    """name, or its fallback when the current icon theme doesn't have it."""
    from gi.repository import Gdk, Gtk
    fallback = FALLBACK_ICONS.get(name)
    display = Gdk.Display.get_default()
    if fallback is None or display is None or Gtk.IconTheme.get_for_display(display).has_icon(name):
        return name
    return fallback


def flag_row(title, subtitle, flag_name, on_when_present):
    """A switch backed by a flag file in ~/.config/ecoz, which the service reads on every use.

    on_when_present says which way the file reads: "calls-off" present means the switch is OFF,
    "autolock-on" present means it is ON. refresh() re-reads it (the CLI may have changed it).
    """
    flag = CONF / flag_name
    row = Adw.SwitchRow(title=title, subtitle=subtitle)

    def refresh():
        row.handler_block(handler)
        row.set_active(flag.exists() == on_when_present)
        row.handler_unblock(handler)

    def changed(widget, *_):
        CONF.mkdir(parents=True, exist_ok=True)
        if widget.get_active() == on_when_present:
            flag.touch()
        else:
            flag.unlink(missing_ok=True)

    handler = row.connect("notify::active", changed)
    refresh()
    row.refresh = refresh
    return row


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def ago(timestamp):
    seconds = max(0, time.time() - timestamp)
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    return time.strftime("%H:%M", time.localtime(timestamp))


def escape(text):
    """Text for a title or subtitle, which Adw reads as markup."""
    from gi.repository import GLib
    return GLib.markup_escape_text(text)


class Page:
    """A page of the window. Built the first time it is shown."""
    title = ""
    icon = ""

    def __init__(self, window):
        self.window = window
        self.widget = None

    def build(self):
        raise NotImplementedError

    def shown(self):
        """The page became visible (and the window is visible)."""

    def hidden(self):
        """The page or the whole window stopped being visible: stop any polling."""

    def on_status(self, status):
        """The service's latest /v1/status, or None while the service is down."""
