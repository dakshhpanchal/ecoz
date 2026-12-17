"""Settings kept on the phone, shown and changed from the laptop ("On your phone" in each section).

The list comes from shared/settings.json, the same file the phone app reads. Values come from
/v1/status (the phone sends them whenever one changes), and a change goes through the service to
the phone. Anything that needs a permission on the phone asks for one tap there instead, and a
setting that protects the phone (asking before saving files) can be turned on here but only turned
off on the phone.
"""
import json
from pathlib import Path

from gi.repository import Adw, Gtk

from . import client
from .common import escape

REGISTRY = Path(__file__).resolve().parent.parent.parent / "shared" / "settings.json"
TITLE = "On your phone"


def registry():
    data = json.loads(REGISTRY.read_text())
    return data["sections"], data["settings"]


class PhoneSettings:
    """One group per section; on_status() keeps them in step with the phone."""

    def __init__(self, window_of):
        self._window_of = window_of  # () -> the window, for toasts
        sections, settings = registry()
        self.groups = {}             # section name -> Adw.PreferencesGroup
        self._rows = {}              # id -> (setting, row, handler)
        self._values = {}
        self._connected = False
        for section in sections:
            mine = [s for s in settings if s["kind"] == "phone" and s["section"] == section]
            if not mine:
                continue
            group = Adw.PreferencesGroup(title=TITLE, description="Kept on the phone. Changes reach it when "
                                                                  "it's connected.")
            for s in mine:
                row = Adw.SwitchRow(title=escape(s["title"]), subtitle=escape(s["subtitle"]))
                handler = row.connect("notify::active", self._changed, s)
                self._rows[s["id"]] = (s, row, handler)
                group.add(row)
            self.groups[section] = group
        self._show()

    def on_status(self, status):
        self._connected = bool(status and status.get("phone_connected"))
        self._values = dict(((status or {}).get("settings") or {}).get("phone") or {})
        self._show()

    def _show(self):
        for setting_id, (s, row, handler) in self._rows.items():
            value = self._values.get(setting_id)
            row.handler_block(handler)
            row.set_active(bool(value))
            row.handler_unblock(handler)
            locked = "safe" in s and value == s["safe"]  # protects the phone: loosen it there only
            row.set_sensitive(self._connected and value is not None and not locked)
            if not self._connected:
                note = "Connect your phone to change this."
            elif value is None:
                note = "Waiting for the phone to say how this is set."
            elif locked:
                note = "Turn this off on the phone itself."
            else:
                note = ""
            row.set_subtitle(escape(s["subtitle"] + (f"\n{note}" if note else "")))

    def _changed(self, row, _param, s):
        on = row.get_active()
        row.set_sensitive(False)  # until the phone answers; the next status puts it right

        def done(result):
            if isinstance(result, Exception):
                result = "The ecoz service isn't running."
            if result == "delivered":
                self._values[s["id"]] = on
                window = None
            elif result == "asked":
                window = "Finish on your phone: tap the ecoz notification there."
            elif result in ("offline", "queued", "dropped", "expired"):
                window = "Your phone isn't connected."
            else:
                window = result
            self._show()
            if window:
                self._window_of().toast(window)

        client.run_async(lambda: client.set_phone_setting(s["id"], on), done)
