"""Settings rows for the laptop's internet: which network is the phone's hotspot.

Kept out of settings.py so the Internet group can grow without touching the page itself.
"""
from gi.repository import Adw, Gtk

from . import client
from .common import CONF, escape, flag_row, human_size


class InternetRows:
    """Adds its rows to [group]. shown() reloads the saved networks; on_status() follows the live status."""

    def __init__(self, page, group):
        self.page = page
        self._networks = []      # [(uuid, name, ssid)] in the combo's order, after "Learn automatically"
        self._loading = False
        self._picker = Adw.ComboRow(title="My phone's hotspot",
                                    subtitle="The laptop joins it the moment it's on. Learned the first time the "
                                             "laptop connects to it.")
        self._model = Gtk.StringList.new(["Learn automatically"])
        self._picker.set_model(self._model)
        self._handler = self._picker.connect("notify::selected", self._picked)
        group.add(self._picker)
        self._saver = flag_row("Save data on my phone's hotspot",
                               "Marks it metered and pauses automatic updates, Flatpak update timers and Syncthing "
                               "while the laptop is on it. All resumed when it leaves.",
                               "datasaver-off", on_when_present=False)
        group.add(self._saver)
        self._usage = Adw.ActionRow(title="On my phone's hotspot", visible=False)
        group.add(self._usage)
        self._share = flag_row("Share this laptop's internet with my phone",
                               "When your phone has no internet and asks over Bluetooth, the laptop starts a "
                               "private hotspot for it. Only while the laptop is online through Ethernet, USB or "
                               "a second Wi-Fi card. Needs “Use the laptop's internet” on in the phone app.",
                               "reverse-hotspot-on", on_when_present=True)
        group.add(self._share)
        self._sharing = Adw.ActionRow(title="Sharing", visible=False)
        group.add(self._sharing)

    def shown(self):
        self._saver.refresh()
        self._share.refresh()
        if self._loading:
            return
        self._loading = True

        def work():
            import sys
            from pathlib import Path
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            import penger_hotspot
            return penger_hotspot.saved_networks(), penger_hotspot.remembered(CONF)

        def done(result):
            self._loading = False
            if isinstance(result, Exception):
                return
            networks, chosen = result
            self._networks = networks
            self._picker.handler_block(self._handler)
            self._model.splice(1, self._model.get_n_items() - 1, [n[1] for n in networks])
            index = next((i + 1 for i, n in enumerate(networks) if n[0] == chosen), 0)
            self._picker.set_selected(index)
            self._picker.handler_unblock(self._handler)

        client.run_async(work, done)

    def _picked(self, row, *_):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        import penger_hotspot
        index = row.get_selected()
        penger_hotspot.remember(CONF, self._networks[index - 1][0] if 0 < index <= len(self._networks) else None)

    def on_status(self, status):
        """The service's /v1/status (or None): shows the data used on the phone's hotspot this time."""
        net = (status or {}).get("network") or {}
        self._usage.set_visible(bool(net.get("tethered")))
        if net.get("tethered"):
            used = net.get("data_used")
            parts = [f"{human_size(used)} used since joining" if used is not None else "Data used unknown"]
            if net.get("datasaver_paused"):
                parts.append("paused: " + ", ".join(net["datasaver_paused"]))
            self._usage.set_subtitle(escape(". ".join(parts)))
        note = (f"Sharing with your phone on {net['sharing_ssid']}" if net.get("sharing")
                else net.get("sharing_problem"))
        self._sharing.set_visible(bool(note))
        if note:
            self._sharing.set_subtitle(escape(note))
