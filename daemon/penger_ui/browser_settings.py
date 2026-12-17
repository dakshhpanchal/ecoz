"""Settings for the browser extension's handoff and the phone's files, kept apart from settings.py so each stays small.

groups() builds them; every row has refresh(), called whenever the Settings page is shown.
"""
from gi.repository import Adw, Gtk

from .common import flag_row


def groups():
    browser = Adw.PreferencesGroup(
        title="Browser",
        description="Send tabs to the phone with the Penger browser extension. See docs/browser.md.")
    handoff = flag_row("Continue on phone when I walk away",
                       "When your phone leaves, it offers the page you had open, or the video you were "
                       "watching where you left it. Asks the browser only at that moment. Needs the "
                       "extension and “Listen for my phone's Bluetooth beacon”.",
                       "handoff-on", on_when_present=True)
    browser.add(handoff)

    files = Adw.PreferencesGroup(
        title="Phone files",
        description="Browse a folder you share in the phone app, as “Phone” in Files or Dolphin, while the "
                    "phone is connected. See docs/phone-files.md.")
    browse = flag_row("Browse my phone's files", "Read-only, and only this laptop's own programs can open it.",
                      "phone-files-on", on_when_present=True)
    write = flag_row("Let the laptop change files on the phone",
                     "Copy files there, make folders, rename and delete. Needs the same switch in the phone app.",
                     "phone-files-write-on", on_when_present=True)
    open_row = Adw.ActionRow(title="Open the phone's files", subtitle="Mounts them and adds a “Phone” bookmark.")
    button = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)

    def open_files(_button):
        from . import client

        def work():
            code, reply = client.request("POST", "/v1/phone-files", {"op": "open"}, timeout=40)
            return reply if code == 200 else {"error": reply.get("error", "refused")}

        def done(reply):
            button.set_sensitive(True)
            error = str(reply) if isinstance(reply, Exception) else reply.get("error")
            open_row.set_subtitle(error or "Opened. The “Phone” bookmark stays while you browse.")

        button.set_sensitive(False)
        client.run_async(work, done)

    button.connect("clicked", open_files)
    open_row.add_suffix(button)
    open_row.refresh = lambda: None
    for row in (browse, write, open_row):
        files.add(row)
    return [browser, files], [handoff, browse, write, open_row]
