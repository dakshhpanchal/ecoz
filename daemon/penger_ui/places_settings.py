"""Settings → Places: mark Wi-Fi networks Home, Trusted or Public (see penger_places)."""
import sys
from pathlib import Path

from gi.repository import Adw, Gtk

from . import client
from .common import CONF, escape

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import penger_places  # noqa: E402  (light: no D-Bus until asked)

CHOICES = [("Not marked", None), ("Home", "home"), ("Trusted", "trusted"), ("Public", "public")]
WHAT_THEY_DO = {
    None: "The defaults apply.",
    "home": "The defaults apply.",
    "trusted": "Always asks before accepting files.",
    "public": "Locks sooner, hides notification content, always asks before accepting files.",
}


class PlacesGroup:
    def __init__(self, page):
        self.page = page
        self.places = penger_places.Places(CONF)
        self.group = Adw.PreferencesGroup(
            title="Places",
            description="How careful to be depends on the Wi-Fi network. Unmarked networks use the defaults.")
        self._rows = []
        self._busy = False

    def shown(self):
        if self._busy:
            return
        self._busy = True

        def done(ssid):
            self._busy = False
            self._rebuild(None if isinstance(ssid, Exception) else ssid)

        client.run_async(penger_places.current_ssid, done)  # a system bus call: off the GTK thread

    def _rebuild(self, current):
        for row in self._rows:
            self.group.remove(row)
        self._rows = []
        self.places.reload()
        networks = ([current] if current else []) + sorted(n for n in self.places.marks if n != current)
        if not networks:
            row = Adw.ActionRow(title="Not on a Wi-Fi network", subtitle="Connect to one to mark it.")
            self.group.add(row)
            self._rows.append(row)
        for ssid in networks:
            self._rows.append(self._network_row(ssid, ssid == current))

    def _network_row(self, ssid, is_current):
        kind = self.places.marks.get(ssid)
        row = Adw.ComboRow(title=escape(ssid + ("  (connected)" if is_current else "")),
                           subtitle=WHAT_THEY_DO[kind], model=Gtk.StringList.new([c[0] for c in CHOICES]))
        row.set_selected([c[1] for c in CHOICES].index(kind))

        def changed(widget, *_):
            chosen = CHOICES[widget.get_selected()][1]
            self.places.mark(ssid, chosen)  # the service notices the file change by itself
            widget.set_subtitle(WHAT_THEY_DO[chosen])

        row.connect("notify::selected", changed)
        self.group.add(row)
        return row
