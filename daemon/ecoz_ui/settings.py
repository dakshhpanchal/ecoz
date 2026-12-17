"""Settings: pairing, proximity lock and unlock, the hotspot request, the tray icon, and what this desktop supports.

The laptop's own settings, plus "On your phone" groups for the settings the phone keeps, which change
on the phone through the service (phone_settings.py). Settings both sides keep stay in step by
themselves (ecoz_sync.py), so their switches here re-read when the phone changes one.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

from . import client
from .common import CONF, Page, escape, flag_row
from .wifi import share_dialog

DAEMON_DIR = Path(__file__).resolve().parent.parent
TRAY = DAEMON_DIR / "ecoz_tray.py"
TRAY_BUS_NAME = "app.ecoz.Tray"  # ecoz_tray.BUS_NAME
TRAY_QUIT_ID = 12                  # ecoz_tray.QUIT_ID: its "Hide Tray Icon" menu item
AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "ecoz-tray.desktop"


def tray_running():
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        return bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                             GLib.Variant("(s)", (TRAY_BUS_NAME,)), GLib.VariantType("(b)"),
                             Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
    except GLib.Error:
        return False


def tray_supported():
    """Is there a panel that shows tray icons (a StatusNotifierWatcher)?"""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        return bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                             GLib.Variant("(s)", ("org.kde.StatusNotifierWatcher",)), GLib.VariantType("(b)"),
                             Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
    except GLib.Error:
        return False


def set_tray(on):
    """Show or hide the tray icon now, and at every login."""
    if on:
        AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
        AUTOSTART.write_text(
            "[Desktop Entry]\nType=Application\nName=ecoz tray icon\n"
            f"Exec={sys.executable} -I {TRAY}\nIcon=ecoz-symbolic\nNoDisplay=true\n"
            "X-GNOME-Autostart-enabled=true\n")
        if not tray_running():
            subprocess.Popen([sys.executable, "-I", str(TRAY)], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    else:
        AUTOSTART.unlink(missing_ok=True)
        try:  # ask the tray to quit through its menu's Quit, by name
            Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
                TRAY_BUS_NAME, "/MenuBar", "com.canonical.dbusmenu", "Event",
                GLib.Variant("(isvu)", (TRAY_QUIT_ID, "clicked", GLib.Variant("s", ""), 0)), None,
                Gio.DBusCallFlags.NONE, 1000, None)
        except GLib.Error:
            pass


SECTIONS = [
    ("Connection", ["Phone", "Internet", "This desktop"]),
    ("Notifications & texts", ["Battery", "Live activities"]),
    ("Proximity & security", ["Phone proximity", "Quiet and focus", "Places", "When you come and go",
                              "Lock my secrets when I leave"]),
    ("Calls & media", ["Calls", "Media"]),
    ("Files & clipboard", ["Photos", "Browser", "Phone files"]),
    ("Automation & extras", ["Hooks", "Commands from the phone", "Around you"]),
]


def action_rows(widget):
    """Every row (ActionRow and its switch subclass) inside a widget."""
    found, child = [], widget.get_first_child()
    while child is not None:
        if isinstance(child, Adw.ActionRow):
            found.append(child)
        else:
            found += action_rows(child)
        child = child.get_next_sibling()
    return found


class SettingsPage(Page):
    title = "Settings"
    icon = "emblem-system-symbolic"

    def build(self):
        self._presence_busy = False
        self._pair_dialog = None
        self._was_connected = None

        # ---- phone -----------------------------------------------------------------
        phone = Adw.PreferencesGroup(title="Phone")
        self._pair_row = Adw.ActionRow(title="Not paired", subtitle="Pair your phone to use ecoz.")
        pair = Gtk.Button(label="Pair a Phone…", valign=Gtk.Align.CENTER)
        pair.connect("clicked", lambda _b: self.show_pairing())
        self._pair_row.add_suffix(pair)
        phone.add(self._pair_row)
        forget = Adw.ActionRow(title="Forget this phone",
                               subtitle="The paired phone stops working with this laptop until it pairs again.")
        forget_button = Gtk.Button(label="Forget…", valign=Gtk.Align.CENTER, css_classes=["destructive-action"])
        forget_button.connect("clicked", self._confirm_forget)
        forget.add_suffix(forget_button)
        phone.add(forget)
        self._codes = flag_row("Copy login codes automatically",
                               "Codes from your phone's texts and notifications go straight to the clipboard, and are "
                               "cleared a minute later. Off: a notification with Copy code. Needs “Login codes on "
                               "the laptop” on in the phone app.", "codes-autocopy-on", on_when_present=True)
        phone.add(self._codes)

        # ---- proximity ---------------------------------------------------------------
        proximity = Adw.PreferencesGroup(
            title="Phone proximity",
            description="Needs “Tell the laptop when I'm close” on in the phone app.")
        self._listen = flag_row("Listen for my phone's Bluetooth beacon",
                                "Always on while auto-lock or unlock is on.", "proximity-on", on_when_present=True)
        self._presence = Adw.ActionRow(title="Where's my phone", subtitle="Not listening")
        self._autolock = flag_row("Lock when my phone walks away",
                                  "About half a minute after your phone is clearly out of range, and never while "
                                  "you are using the laptop.", "autolock-on", on_when_present=True)
        self._unlock = flag_row("Unlock with my phone",
                                "Unlocks the screen when your phone is right next to the laptop, is itself "
                                "unlocked, and proves it with a key kept in its secure hardware.",
                                "unlock-on", on_when_present=True)
        self._unlock_key = Adw.ActionRow(title="Phone unlock key")
        self._remove_key = Gtk.Button(label="Remove", valign=Gtk.Align.CENTER)
        self._remove_key.connect("clicked", self._remove_unlock_key)
        self._unlock_key.add_suffix(self._remove_key)
        for row in (self._listen, self._presence, self._autolock, self._unlock, self._unlock_key):
            proximity.add(row)
        from .focus_settings import FocusSettings  # quiet and focus, places, suspend
        self._focus = FocusSettings(self)
        self._focus.add_suspend_rows(proximity)

        # ---- internet ----------------------------------------------------------------
        internet = Adw.PreferencesGroup(title="Internet",
                                        description="Needs “Hotspot for the laptop” on in the phone app.")
        self._hotspot = flag_row("Ask my phone for a hotspot when I'm offline",
                                 "When the laptop has had no internet for a few seconds and your phone is close, the "
                                 "phone offers a one-tap shortcut to its hotspot switch.",
                                 "hotspot-on", on_when_present=True)
        internet.add(self._hotspot)
        test = Adw.ActionRow(title="Test the hotspot request", subtitle="Broadcasts for one minute, as if offline.")
        test_button = Gtk.Button(label="Test", valign=Gtk.Align.CENTER)
        test_button.connect("clicked", self._test_hotspot)
        test.add_suffix(test_button)
        internet.add(test)
        wifi = Adw.ActionRow(title="Share a Wi-Fi network with my phone",
                             subtitle="Sends a saved network and its password; the phone asks before saving it.")
        wifi_button = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER)
        wifi_button.connect("clicked", lambda _b: share_dialog(self.window))
        wifi.add_suffix(wifi_button)
        internet.add(wifi)
        from .internet import InternetRows
        self._internet = InternetRows(self, internet)

        # ---- this desktop ------------------------------------------------------------
        system = Adw.PreferencesGroup(title="This desktop")
        self._tray = Adw.SwitchRow(title="Show tray icon", subtitle="Quick actions from the panel, at every login.")
        self._tray_handler = self._tray.connect("notify::active", lambda row, *_: set_tray(row.get_active()))
        system.add(self._tray)
        from . import theme
        names = list(theme.THEMES)
        self._theme = Adw.ComboRow(title="Accent colour", subtitle="ecoz's coral, your desktop's accent, or ice blue.",
                                   model=Gtk.StringList.new([theme.THEMES[n][0] for n in names]))
        self._theme.set_selected(names.index(theme.current()))
        self._theme.connect("notify::selected", lambda row, *_: theme.choose(names[row.get_selected()]))
        system.add(self._theme)
        for row in self._capability_rows():
            system.add(row)

        from .feature_settings import groups
        feature_groups, self._feature_rows = groups()
        from .moments_settings import groups as moment_groups  # was that you, walk and talk, welcome back
        more_groups, more_rows = moment_groups()
        feature_groups, self._feature_rows = feature_groups + more_groups, self._feature_rows + more_rows
        from .automation_settings import groups as automation_groups  # hooks, phone commands, secrets
        more_groups, more_rows = automation_groups()
        feature_groups, self._feature_rows = [*feature_groups, *more_groups], [*self._feature_rows, *more_rows]
        from .browser_settings import groups as browser_groups  # handoff, phone files
        more_groups, more_rows = browser_groups()
        feature_groups, self._feature_rows = [*feature_groups, *more_groups], [*self._feature_rows, *more_rows]
        from .around_settings import groups as around_groups  # left behind, last seen, time zone, call notes...
        more_groups, more_rows = around_groups()
        feature_groups, self._feature_rows = [*feature_groups, *more_groups], [*self._feature_rows, *more_rows]
        from .focus_settings import FocusSettings
        self._focus = FocusSettings(self)

        from .phone_settings import PhoneSettings
        self._phone_settings = PhoneSettings(lambda: self.window)
        self._laptop_values = None
        self.widget = self._sections_view(
            [phone, proximity, *self._focus.groups, internet, *feature_groups, system], self._phone_settings.groups)

    def _sections_view(self, groups, phone_groups):
        """The groups under six headings, with a search field that narrows them to the rows that match."""
        by_title = {g.get_title(): g for g in groups}
        self._section_groups = []  # [(heading label, [groups])]
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, margin_top=18, margin_bottom=24,
                         margin_start=12, margin_end=12)
        self._search = Gtk.SearchEntry(placeholder_text="Search settings", hexpand=True)
        self._search.connect("search-changed", lambda e: self._filter(e.get_text()))
        column.append(self._search)
        placed = set()
        for index, (name, titles) in enumerate(SECTIONS):
            mine = [by_title[t] for t in titles if t in by_title]
            placed.update(titles)
            if index == len(SECTIONS) - 1:  # anything new that nobody filed yet lands in the last section
                mine += [g for t, g in by_title.items() if t not in placed]
            if name in phone_groups:
                mine.append(phone_groups[name])
            heading = Gtk.Label(label=name, xalign=0, css_classes=["title-3"])
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
            box.append(heading)
            for group in mine:
                box.append(group)
            column.append(box)
            self._section_groups.append((box, mine))
        self._hidden_rows = None
        self._no_match = Gtk.Label(label="No setting matches that. Try fewer letters?", visible=False,
                                   css_classes=["dim-label"], margin_top=12)
        column.append(self._no_match)
        return Gtk.ScrolledWindow(child=Adw.Clamp(child=column, maximum_size=640), vexpand=True,
                                  hscrollbar_policy=Gtk.PolicyType.NEVER)

    def _filter(self, query):
        words = query.lower().split()
        everything = [g for _box, groups in self._section_groups for g in groups]
        if words and self._hidden_rows is None:  # remember which rows hid themselves, to put them back
            self._hidden_rows = {row: row.get_visible() for g in everything for row in action_rows(g)}
        shown_any = False
        for box, groups in self._section_groups:
            section_hit = False
            for group in groups:
                rows = action_rows(group)
                title = (group.get_title() or "").lower()
                whole = bool(words) and all(w in title for w in words)
                hits = 0
                for row in rows:
                    text = f"{row.get_title()} {row.get_subtitle()}".lower()
                    match = not words or whole or all(w in text for w in words)
                    match = match and (self._hidden_rows or {}).get(row, True) if words else match
                    saved = (self._hidden_rows or {}).get(row, True)
                    if words:
                        row.set_visible(match and saved)
                    elif self._hidden_rows is not None:
                        row.set_visible(saved)
                    hits += match
                group.set_visible(not words or hits > 0)
                section_hit = section_hit or not words or hits > 0
            box.set_visible(section_hit)
            shown_any = shown_any or section_hit
        if not words:
            self._hidden_rows = None
        self._no_match.set_visible(bool(words) and not shown_any)

    def _capability_rows(self):
        sys.path.insert(0, str(DAEMON_DIR))
        from desktop import get_desktop
        caps = get_desktop().capabilities()

        def row(title, subtitle, ok, yes="Supported", no="Unsupported"):
            r = Adw.ActionRow(title=title, subtitle=escape(subtitle))
            r.add_suffix(Gtk.Label(label=yes if ok else no, css_classes=["dim-label"]))
            return r

        return [
            row("Desktop", f"Session: {caps.session_type.capitalize()}", True, yes=caps.desktop_name),
            row("Clipboard sync", caps.clipboard_notes, caps.supports_clipboard_watch),
            row("Auto-lock", caps.lock_notes, caps.supports_screen_lock),
            row("Unlock", caps.unlock_notes, caps.supports_screen_unlock),
            row("Idle time", caps.idle_notes, caps.supports_idle_detection),
            row("File manager", f"{caps.file_manager_name}: {caps.file_manager_notes}" if caps.file_manager_name
                else caps.file_manager_notes, caps.supports_file_manager_integration, no="Not available"),
        ]

    def shown(self):
        self._refresh_flags()
        self._tray.handler_block(self._tray_handler)
        self._tray.set_active(AUTOSTART.exists() or tray_running())
        self._tray.handler_unblock(self._tray_handler)
        supported = tray_supported()
        self._tray.set_sensitive(supported)
        if not supported:
            self._tray.set_subtitle("This desktop's panel doesn't show tray icons.")

    def _refresh_flags(self):
        """Re-read every switch backed by a flag file (the CLI or the phone may have changed one)."""
        for row in (self._listen, self._autolock, self._unlock, self._hotspot, self._codes, *self._feature_rows):
            row.refresh()
        self._refresh_unlock()
        self._internet.shown()
        self._focus.shown()

    def _refresh_unlock(self):
        has_key = (CONF / "unlock-key.der").exists()
        self._unlock.set_sensitive(has_key)
        self._unlock_key.set_subtitle("Registered" if has_key else
                                      "None yet. Turn on “Let my phone unlock the laptop” in the phone app, "
                                      "then accept the question that appears here.")
        self._remove_key.set_visible(has_key)

    # ---- live status -------------------------------------------------------------
    def on_status(self, status):
        connected = bool(status and status.get("phone_connected"))
        if not status:
            self._pair_row.set_title("ecoz service isn't running")
            self._pair_row.set_subtitle("Start it from the sidebar.")
        elif status.get("paired"):
            self._pair_row.set_title("Paired")
            self._pair_row.set_subtitle(f"Connected from {status['phone_address']}" if connected
                                        else "Not connected right now")
        else:
            self._pair_row.set_title("Not paired")
            self._pair_row.set_subtitle("Pair your phone to use ecoz.")
        if self._pair_dialog is not None and connected and self._was_connected is False:
            self._pair_dialog.close()  # the phone just connected: pairing worked
            self.window.toast("Phone paired")
        self._was_connected = connected
        self._phone_settings.on_status(status)
        laptop_values = ((status or {}).get("settings") or {}).get("laptop")
        if laptop_values is not None and laptop_values != self._laptop_values:
            if self._laptop_values is not None:  # the phone (or the CLI) changed one: show it
                self._refresh_flags()
            self._laptop_values = laptop_values
        self._internet.on_status(status)
        self._poll_presence()

    def _poll_presence(self):
        if self._presence_busy:
            return
        self._presence_busy = True

        def done(info):
            self._presence_busy = False
            if isinstance(info, Exception) or not info.get("enabled"):
                return self._presence.set_subtitle("Not listening")
            if info.get("error"):
                return self._presence.set_subtitle(escape(f"Bluetooth problem: {info['error']}"))
            rssi = f"{info['rssi']:.0f} dBm" if info.get("rssi") is not None else "no recent signal"
            self._presence.set_subtitle(escape(f"{info['state'].capitalize()} ({rssi})"))

        client.run_async(client.presence, done)

    # ---- actions -----------------------------------------------------------------
    def show_pairing(self):
        if self._pair_dialog is not None:
            return

        def closed():
            self._pair_dialog = None

        from .pairing import pair_dialog  # the QR library loads only when pairing
        try:
            self._pair_dialog = pair_dialog(on_closed=closed)
        except Exception as e:  # no network address, or no certificate could be made
            return self.window.toast(f"Couldn't make a pairing code: {e}")
        self._pair_dialog.present(self.window)

    def _confirm_forget(self, _button):
        dialog = Adw.AlertDialog(
            heading="Forget this phone?",
            body="The paired phone will be refused until you pair it again, and its unlock key is removed.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("forget", "Forget")
        dialog.set_response_appearance("forget", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, response: response == "forget" and self._forget())
        dialog.present(self.window)

    def _forget(self):
        def work():
            import ecoz_daemon
            return ecoz_daemon.forget_phone()

        def done(restarted):
            if isinstance(restarted, Exception):
                return self.window.toast(f"Couldn't forget the phone: {restarted}")
            self.window.toast("Phone forgotten" if restarted else
                              "Phone forgotten. Restart the ecoz service for it to take effect.")
            self._refresh_unlock()
            self.window.refresh_status()

        client.run_async(work, done)

    def _remove_unlock_key(self, _button):
        for name in ("unlock-key.der", "unlock-on"):
            (CONF / name).unlink(missing_ok=True)
        self._unlock.refresh()
        self._refresh_unlock()
        self.window.toast("Unlock key removed. Turn unlock off in the phone app too.")

    def _test_hotspot(self, _button):
        CONF.mkdir(parents=True, exist_ok=True)
        (CONF / "hotspot-test").write_text(str(time.time() + 60))
        self.window.toast("Broadcasting the hotspot request for a minute")
