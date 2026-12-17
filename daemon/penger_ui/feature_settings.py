"""Settings groups for the battery, call media and photo features, kept apart from settings.py so each stays small.

groups() builds them; every row has refresh(), called whenever the Settings page is shown.
"""
from gi.repository import Adw

from .common import flag_row


def groups():
    battery = Adw.PreferencesGroup(
        title="Battery",
        description="Needs “Share battery with the laptop” on in the phone app.")
    rows = [
        flag_row("Battery alerts",
                 "Tells you here when the phone drops to 15%, and the phone when the laptop does.",
                 "battery-alerts-off", on_when_present=False),
        flag_row("Remind me to unplug the phone at 80%",
                 "Stopping a charge around 80% helps a phone's battery last longer.",
                 "battery-unplug-on", on_when_present=True),
    ]
    for row in rows:
        battery.add(row)
    calls = Adw.PreferencesGroup(title="Calls", description="Needs “Calls on the laptop” on in the phone app.")
    media = flag_row("Pause music and videos during calls",
                     "Pauses what's playing on the laptop when the phone rings, and resumes it when the call "
                     "ends. Only what Penger paused is resumed.", "media-pause-off", on_when_present=False)
    calls.add(media)
    rows.append(media)
    music = Adw.PreferencesGroup(title="Media", description="Needs “Media remote” on in the phone app.")
    remote = flag_row("Media remote",
                      "What plays on the laptop shows on the phone with play, pause, skip and a seek bar. What "
                      "plays on the phone shows in this desktop's media controls, and the media keys work it.",
                      "media-remote-off", on_when_present=False)
    music.add(remote)
    rows.append(remote)
    from .live_settings import group
    live, live_rows = group()
    rows += live_rows
    photos = Adw.PreferencesGroup(title="Photos", description="Needs “Recent photos” on in the phone app.")
    screenshot = flag_row("Offer to copy new screenshots",
                          "When you take a screenshot on the phone, a notification here copies it with one click.",
                          "screenshot-copy-off", on_when_present=False)
    photos.add(screenshot)
    rows.append(screenshot)
    return [battery, calls, music, live, photos], rows
