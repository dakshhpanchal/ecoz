"""Settings for the features that follow you around: left behind, last seen, @desk to-dos, time zone,
call notes, stand-up and reading mode. Kept apart from settings.py so each stays small.

groups() returns (groups, rows); every row has refresh(), called whenever the Settings page is shown.
"""
from gi.repository import Adw

from .common import CONF, escape, flag_row


def _last_seen_row():
    """The phone's last sighting, from the running service (or the file it saved)."""
    import penger_lastseen
    row = Adw.ActionRow(title="Phone last seen", subtitle="")

    def refresh():
        seen = None
        try:
            from . import client
            seen = client.status().get("last_seen")
        except Exception:
            pass
        row.set_subtitle(escape(penger_lastseen.describe(seen or penger_lastseen.load(CONF))))

    refresh()
    row.refresh = refresh
    return row


def groups():
    group = Adw.PreferencesGroup(
        title="Around you",
        description="Small helpers that react when you come, go, travel or take a call. Each one only "
                    "reacts to things Penger already notices, so they cost next to nothing.")
    rows = [
        flag_row("Warn me when I leave the laptop behind",
                 "The laptop sends a small Bluetooth beacon, and the phone says “Laptop left behind” when "
                 "you walk away from it anywhere but Home. Mark your home Wi-Fi as Home below. Needs the "
                 "switch on in the phone app too.", "left-behind-on", on_when_present=True),
        flag_row("Remember where I last saw the phone",
                 "When and on which Wi-Fi network the laptop last saw the phone, and how strong its signal was. "
                 "Kept only on this laptop. Also: penger lastseen.", "last-seen-off", on_when_present=False),
        _last_seen_row(),
        flag_row("@desk to-dos when I sit down",
                 "Open items tagged @desk in your notes and lists pop up when you arrive with the phone, each with "
                 "a Done button. Items tagged @out show on the phone when you leave.", "desk-todos-off",
                 on_when_present=False),
        flag_row("Follow the phone's time zone",
                 "When you travel and the phone changes time zone, the laptop asks once and switches too. "
                 "Also: penger timezone always, to switch without asking.", "timezone-on", on_when_present=True),
        flag_row("Call notes",
                 "When someone calls who has a note in ~/Notes/Penger/People (named as on the phone), it opens, "
                 "and the date and length of the call are added after you hang up.", "call-notes-on",
                 on_when_present=True),
        flag_row("Stand-up nudge",
                 "After 50 minutes at the laptop the phone suggests a break, and the reminder goes away once you "
                 "have really walked off with the phone. Other lengths: penger standup &lt;minutes&gt;.",
                 "standup-on", on_when_present=True),
        flag_row("Reading mode",
                 "While the phone is right beside the laptop, the screen doesn't dim or lock by itself, for up to "
                 "20 minutes after your last keypress. Not on battery below 20%. Walking away still locks.",
                 "reading-on", on_when_present=True),
    ]
    for row in rows:
        group.add(row)
    return [group], rows
