"""Settings for keeping the phone quiet: Do Not Disturb sync, desk mode, meetings, places, suspend.

Kept apart from settings.py so each feature adds its rows here. Every row is a flag file the
service watches, so a change takes effect at once.
"""
import sys
from pathlib import Path

from gi.repository import Adw

from .common import CONF, flag_row

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import penger_lock  # noqa: E402  (small: decision logic only)


class FocusSettings:
    def __init__(self, page):
        self.page = page  # the SettingsPage, for its window (toasts)
        self.refreshers = []
        self.group = Adw.PreferencesGroup(
            title="Quiet and focus",
            description="The phone side needs “Do Not Disturb” allowed in the phone app.")
        self.add(flag_row("Keep Do Not Disturb in step",
                          "Do Not Disturb on the phone hides banners here, and Do Not Disturb here quiets the phone.",
                          "dnd-sync-off", on_when_present=False))
        self.add(flag_row("Desk mode",
                          "While your phone is beside the laptop and you are using it, the phone keeps quiet and "
                          "its notifications show here. Needs the phone's Bluetooth beacon.",
                          "desk-off", on_when_present=False))
        self.add(flag_row("Quiet my phone in meetings",
                          "While the camera or microphone is in use, the phone keeps quiet, and a call shows a "
                          "“Reply: In a Meeting” button that texts the caller (needs Texts on the laptop).",
                          "meeting-on", on_when_present=True))
        from .places_settings import PlacesGroup
        self.places = PlacesGroup(page)
        self.groups = [self.group, self.places.group]  # what the Settings page shows, in order

    def add_suspend_rows(self, group):
        """Suspend after walking away: a switch, and how long to wait. Lives with the proximity settings."""
        flag = CONF / "suspend-on"
        switch = Adw.SwitchRow(title="Suspend when I stay away",
                               subtitle="After the laptop locked because your phone left, and it stays away.")
        minutes = Adw.SpinRow.new_with_range(1, 240, 5)
        minutes.set_title("Minutes to wait before suspending")

        def refresh():
            switch.handler_block(on_switch)
            minutes.handler_block(on_minutes)
            value = penger_lock.suspend_minutes(flag)
            switch.set_active(value is not None)
            minutes.set_value(value or penger_lock.SUSPEND_AFTER_MINUTES)
            minutes.set_sensitive(value is not None)
            switch.handler_unblock(on_switch)
            minutes.handler_unblock(on_minutes)

        def save(*_):
            CONF.mkdir(parents=True, exist_ok=True)
            if switch.get_active():
                flag.write_text(str(int(minutes.get_value())))
            else:
                flag.unlink(missing_ok=True)
            minutes.set_sensitive(switch.get_active())

        on_switch = switch.connect("notify::active", save)
        on_minutes = minutes.connect("notify::value", save)
        refresh()
        self.refreshers.append(refresh)
        group.add(switch)
        group.add(minutes)

    def add(self, row):
        self.group.add(row)
        if hasattr(row, "refresh"):
            self.refreshers.append(row.refresh)
        return row

    def shown(self):
        for refresh in self.refreshers:
            refresh()
        self.places.shown()
