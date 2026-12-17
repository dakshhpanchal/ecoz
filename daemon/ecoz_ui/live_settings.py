"""Settings for live activities: the switch, and which phone apps may show them here."""
from gi.repository import Adw

from .common import CONF, escape, flag_row


def _list_row(title, filename):
    """An entry of comma-separated package names, kept one per line in ~/.config/ecoz/<filename>."""
    import ecoz_live
    path = CONF / filename
    row = Adw.EntryRow(title=title, show_apply_button=True)

    def refresh():
        row.set_text(", ".join(ecoz_live.read_list(path)))

    def apply(_row):
        names = [n.strip() for n in row.get_text().replace("\n", ",").split(",") if n.strip()]
        ecoz_live.write_list(path, list(dict.fromkeys(names)))

    row.connect("apply", apply)
    refresh()
    row.refresh = refresh
    return row


def group():
    """The Live activities group, and its rows (each with refresh())."""
    import ecoz_live
    live = Adw.PreferencesGroup(
        title="Live activities",
        description="Needs “Live activities on the laptop” on in the phone app.")
    switch = flag_row("Show the phone's live activities",
                      "Ongoing notifications with a progress bar or a clock (a delivery, a ride, a timer, "
                      "directions) show here as one notification that updates in place, and in the sidebar.",
                      ecoz_live.OFF_FLAG, on_when_present=False)
    allow = _list_row("Only from these apps (package names, commas)", ecoz_live.ALLOW_FILE)
    deny = _list_row("Never from these apps", ecoz_live.DENY_FILE)
    seen = Adw.ActionRow(title="Seen lately", subtitle="None yet")

    def refresh_seen():
        apps = ecoz_live.read_list(CONF / ecoz_live.SEEN_FILE)
        seen.set_subtitle(escape(", ".join(f"{s.split(' ', 1)[-1]} ({s.split(' ', 1)[0]})" for s in apps)
                                 if apps else "None yet"))

    seen.refresh = refresh_seen
    refresh_seen()
    rows = [switch, allow, deny, seen]
    for row in rows:
        live.add(row)
    return live, rows
