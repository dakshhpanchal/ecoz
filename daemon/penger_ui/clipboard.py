"""Clipboard: send what you copied, ask the phone for its clipboard, and the automatic sync switch."""
import re

from gi.repository import Adw, Gdk, GLib, Gtk

from . import client
from .common import Page, flag_row

MAX_TEXT = 60 * 1024  # the service accepts up to 64 KB per message


class ClipboardPage(Page):
    title = "Clipboard"
    icon = "edit-paste-symbolic"

    def build(self):
        page = Adw.PreferencesPage()

        now = Adw.PreferencesGroup(title="Right now")
        send = Adw.ActionRow(title="Send my clipboard to the phone",
                             subtitle="Text lands on the phone's clipboard; a link opens a notification there.")
        send_button = Gtk.Button(label="Send", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        send_button.connect("clicked", self._send)
        send.add_suffix(send_button)
        now.add(send)

        pull = Adw.ActionRow(title="Get the phone's clipboard",
                             subtitle="The phone shows a notification; tap “Send Clipboard” on it. Android "
                                      "never lets apps read the clipboard in the background.")
        pull_button = Gtk.Button(label="Ask", valign=Gtk.Align.CENTER)
        pull_button.connect("clicked", self._pull)
        pull.add_suffix(pull_button)
        now.add(pull)

        automatic = Adw.PreferencesGroup(
            title="Automatic",
            description="Works in the background, with or without this window.")
        self._sync = flag_row("Share what I copy with the phone",
                              "Text you copy here appears on the phone's clipboard while it is connected. "
                              "Also needs “Sync clipboard from laptop” on in the phone app.",
                              "clipboard-sync-off", on_when_present=False)
        automatic.add(self._sync)
        self._images = flag_row("Share copied images too",
                                "An image you copy here (up to 10 MB) lands on the phone's clipboard. Images the "
                                "phone sends with “Send Clipboard” or Share → “Copy to laptop” always land here.",
                                "clipboard-images-off", on_when_present=False)
        automatic.add(self._images)

        page.add(now)
        page.add(automatic)
        self.widget = page

    def shown(self):
        self._sync.refresh()
        self._images.refresh()

    def _send(self, _button):
        clipboard = Gdk.Display.get_default().get_clipboard()

        def read(cb, result):
            try:
                text = (cb.read_text_finish(result) or "").strip()
            except GLib.Error:
                text = ""
            if not text:
                return self.window.toast("Your clipboard has no text to send.")
            if len(text.encode()) > MAX_TEXT:
                return self.window.toast("That's too long to send as text. Save it to a file and send the file.")
            kind = "url" if re.fullmatch(r"https?://\S+", text) else "text"
            client.run_async(lambda: client.push(kind, text), self._sent)

        clipboard.read_text_async(None, read)

    def _sent(self, reply):
        if isinstance(reply, Exception):
            return self.window.toast("The Penger service isn't running.")
        if "error" in reply:
            return self.window.toast(reply["error"])
        self.window.toast("Sent to the phone" if reply.get("status") == "delivered"
                          else "Phone not connected: it gets it if it reconnects within 10 minutes")

    def _pull(self, _button):
        def done(reply):
            if isinstance(reply, Exception):
                return self.window.toast("The Penger service isn't running.")
            self.window.toast("Asked the phone. Tap “Send Clipboard” on it, then paste here."
                              if reply.get("status") == "delivered"
                              else "Phone not connected: it will ask when it reconnects.")

        client.run_async(lambda: client.push("pull", ""), done)
