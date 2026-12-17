#!/usr/bin/env python3
"""Remake the README's pictures of the laptop app (docs/img/app-*.png) with made-up sample data.

    python3 -I tools/screenshots.py [output-folder]      (default: docs/img)

The real app runs against a fake service: client.request/status/... are replaced with sample
replies, and the config and notes folders are temporary, so nothing of yours is read or shown.
Each page is drawn to a PNG through GTK's own renderer, so no screenshot permission is needed.
A window appears on your desktop for a few seconds while this runs.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else REPO / "docs" / "img"
SANDBOX = Path(tempfile.mkdtemp(prefix="ecoz-shots-"))
os.environ["XDG_CONFIG_HOME"] = str(SANDBOX / "config")
os.environ["ECOZ_NOTES_DIR"] = str(SANDBOX / "notes")
os.environ["ECOZ_RECEIVE_DIR"] = str(Path.home() / "Downloads" / "phone")
sys.path.insert(0, str(REPO / "daemon"))

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from ecoz_ui import client  # noqa: E402

NOW = time.time()
MS = lambda minutes_ago: int((NOW - minutes_ago * 60) * 1000)  # noqa: E731

STATUS = {
    "ok": True, "paired": True, "phone_connected": True, "phone_address": "192.168.1.42", "call": None,
    "transfers": [
        {"direction": "from-phone", "name": "IMG_2041.jpg", "size": 3_481_220, "state": "done", "time": NOW - 300},
        {"direction": "to-phone", "name": "boarding-pass.pdf", "size": 182_330, "state": "done", "time": NOW - 1800},
        {"direction": "from-phone", "name": "voice-note.m4a", "size": 912_004, "state": "done", "time": NOW - 7200},
    ],
    "notifications_version": 1, "notes_synced": NOW - 60,
    "battery": {"phone": {"level": 78, "charging": False, "time": NOW},
                "laptop": {"level": 64, "charging": True, "time": NOW}},
    "network": {"offline": False, "calling_for_hotspot": False, "hotspot_connection": None, "tethered": False,
                "datasaver": True, "datasaver_paused": [], "sharing": False, "sharing_ssid": None,
                "sharing_problem": None},
    "live": [], "now_playing": {"title": "Night Owl", "artist": "Galimatias", "app": "Spotify"},
    "photos_version": 0,
    "stats": {"desk_minutes": 214, "files_sent": 3, "files_received": 4, "replies": 5, "texts_sent": 7,
              "todos_done": 4, "streak_days": 6},
    "last_seen": {"at": NOW, "ssid": "Home", "how": "bluetooth", "rssi": -52, "now": True},
    "settings": {"laptop": {}, "phone": {  # what the phone says about its own settings ("On your phone")
        "mirror": True, "texts": True, "login_codes": True, "battery_share": True, "phone_confirm_files": True,
        "recent_photos": True, "last_seen_location": False, "out_todos": True}},
}
NOTIFICATIONS = [
    {"key": "1", "app": "Messages", "title": "Maya", "text": "Are we still on for dinner at 8?", "time": NOW - 120,
     "icon": "", "image": "", "actions": [{"title": "Reply", "reply": True}, {"title": "Mark as read", "reply": False}]},
    {"key": "2", "app": "Calendar", "title": "Design review in 15 minutes", "text": "Room 4B, with Sam and Priya",
     "time": NOW - 600, "icon": "", "image": "", "actions": [{"title": "Snooze", "reply": False}]},
    {"key": "3", "app": "Signal", "title": "Sam", "text": "Sent you the photos from Saturday", "time": NOW - 1500,
     "icon": "", "image": "", "actions": [{"title": "Reply", "reply": True}]},
    {"key": "4", "app": "Bank", "title": "Card payment", "text": "₹ 640 at Blue Tokai Coffee", "time": NOW - 3600,
     "icon": "", "image": "", "actions": []},
]
THREADS = [
    {"thread_id": 1, "name": "Maya", "address": "+91 98200 11111", "snippet": "See you at 8 then!", "date": MS(3),
     "unread": True, "outgoing": False},
    {"thread_id": 2, "name": "Mum", "address": "+91 98200 22222", "snippet": "Call me when you're free",
     "date": MS(95), "unread": False, "outgoing": False},
    {"thread_id": 3, "name": "Sam", "address": "+91 98200 33333", "snippet": "Booked the cab for 6",
     "date": MS(60 * 26), "unread": False, "outgoing": True},
    {"thread_id": 4, "name": None, "address": "AX-HDFCBK", "snippet": "Your OTP is 4821. Do not share it.",
     "date": MS(60 * 50), "unread": False, "outgoing": False},
]
MESSAGES = [
    {"body": "Are we still on for dinner?", "outgoing": False, "date": MS(40)},
    {"body": "Yes! The new place near the station?", "outgoing": True, "date": MS(38)},
    {"body": "That one. I booked a table for 8", "outgoing": False, "date": MS(20)},
    {"body": "Perfect, leaving work at 7:30", "outgoing": True, "date": MS(5)},
    {"body": "See you at 8 then!", "outgoing": False, "date": MS(3)},
]


def fake_request(method, path, body=None, timeout=3.0):
    if path == "/v1/status":
        return 200, STATUS
    if path == "/v1/notifications":
        return 200, {"notifications": NOTIFICATIONS}
    if path == "/v1/presence":
        return 200, {"near": True, "rssi": -52}
    return 200, {"ok": True}


def fake_sms(body):
    if body.get("op") == "threads":
        return {"ok": True, "data": {"threads": THREADS}}
    if body.get("op") == "messages":
        return {"ok": True, "data": {"address": THREADS[0]["address"], "messages": MESSAGES}}
    return {"ok": True}


client.request = fake_request
client.sms = fake_sms

notes = SANDBOX / "notes"
notes.mkdir(parents=True)
(notes / "Today.md").write_text("- [ ] Book dinner with Maya @desk\n- [ ] Pick up the parcel @out\n"
                                "- [x] Send the boarding pass\n- [ ] Renew the gym card\n")
(notes / "Trip to Goa.md").write_text("Flights on the 14th, back on the 18th.\n\nPack: charger, sunscreen, "
                                      "the blue shirt.\n")
(notes / "Groceries.md").write_text("- [ ] Milk\n- [x] Eggs\n- [ ] Coffee beans\n- [ ] Bananas\n")

from ecoz_ui.window import EcozApp, EcozWindow  # noqa: E402


def save(win, name):
    """Draw the window's content (no shadow) into OUT/name."""
    width, height = win.get_width(), win.get_height()
    paintable = Gtk.WidgetPaintable.new(win)
    snapshot = Gtk.Snapshot()
    paintable.snapshot(snapshot, width, height)
    node = snapshot.to_node()
    texture = win.get_renderer().render_texture(node, None)
    texture.save_to_png(str(OUT / name))
    print("saved", OUT / name)


def wait(seconds):
    end = time.monotonic() + seconds
    ctx = GLib.MainContext.default()
    while time.monotonic() < end:
        ctx.iteration(False)
        time.sleep(0.01)


def first_row(listbox_owner):
    """The first Gtk.ListBoxRow inside a widget tree."""
    stack = [listbox_owner]
    while stack:
        w = stack.pop(0)
        if isinstance(w, Gtk.ListBoxRow) and w.get_activatable():
            return w
        child = w.get_first_child()
        while child is not None:
            stack.append(child)
            child = child.get_next_sibling()
    return None


class ShotApp(EcozApp):
    def __init__(self):
        # its own id, and not unique, so an ecoz app you have open is left alone
        Adw.Application.__init__(self, application_id="app.ecoz.screenshots",
                                 flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE | Gio.ApplicationFlags.NON_UNIQUE)

    def do_command_line(self, command_line):
        win = EcozWindow(self)
        win.set_default_size(1100, 1180)
        win.present()
        GLib.idle_add(self.shoot, win)
        return 0

    def shoot(self, win):
        style = Adw.StyleManager.get_default()
        style.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        win.show_page("home")
        wait(2.5)
        save(win, "app-home.png")

        texts = win.show_page("texts")
        wait(1.5)
        row = first_row(texts.widget)
        if row is not None:
            row.activate()
        wait(1.5)
        save(win, "app-texts.png")

        for page, name in (("notifications", "app-notifications.png"), ("files", "app-files.png")):
            win.show_page(page)
            wait(1.5)
            save(win, name)

        notes_page = win.show_page("notes")
        wait(1.5)
        row = first_row(notes_page.widget)
        if row is not None:
            row.activate()
        wait(1.2)
        save(win, "app-notes.png")

        settings = win.show_page("settings")
        wait(1.5)
        save(win, "app-settings.png")
        settings._search.set_text("lock")
        wait(1.2)
        save(win, "app-settings-search.png")
        settings._search.set_text("")
        wait(0.8)
        # scroll to the "Notifications & texts" heading, with its "On your phone" group below it
        group = settings._phone_settings.groups["Notifications & texts"]
        section = group.get_parent()
        scroller = settings.widget
        ok, bounds = section.compute_bounds(scroller.get_child())
        scroller.get_vadjustment().set_value(bounds.get_y() - 12)
        wait(1.2)
        save(win, "app-settings-phone.png")

        win.show_page("home")
        wait(1.0)
        win.open_palette()
        wait(1.2)
        save(win, "app-palette.png")
        win.close()  # also closes the palette's window

        style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
        win = EcozWindow(self)
        win.set_default_size(1100, 1180)
        win.present()
        win.show_page("home")
        wait(2.5)
        save(win, "app-home-light.png")
        self.quit()
        return False


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    ShotApp().run([sys.argv[0]])
