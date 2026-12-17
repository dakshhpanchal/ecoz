"""The Calls page's "Recent calls" list: fetched from the phone each time the page opens, kept in memory
only, with Call back and Text buttons."""
import json
import time

from gi.repository import Adw, Gtk

from . import client
from .common import escape

ICONS = {"incoming": "call-incoming-symbolic", "outgoing": "call-outgoing-symbolic",
         "missed": "call-missed-symbolic", "rejected": "call-missed-symbolic", "blocked": "call-missed-symbolic"}
LABELS = {"incoming": "Incoming", "outgoing": "Outgoing", "missed": "Missed", "rejected": "Declined",
          "blocked": "Blocked", "voicemail": "Voicemail", "other": "Call"}
SHOWN = 30


def when(millis):
    if not millis:
        return ""
    t = time.localtime(millis / 1000)
    today = time.localtime()
    if t[:3] == today[:3]:
        return time.strftime("%H:%M", t)
    return time.strftime("%a %d %b, %H:%M", t)


def length(seconds):
    if not seconds:
        return ""
    return f"{seconds // 60} min {seconds % 60} s" if seconds >= 60 else f"{seconds} s"


class RecentCallsGroup:
    def __init__(self, window):
        self.window = window
        self._busy = False
        self._rows = []
        self.group = Adw.PreferencesGroup(title="Recent calls", description="From your phone's call log.")
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Refresh",
                             css_classes=["flat"])
        refresh.connect("clicked", lambda _b: self.load())
        self.group.set_header_suffix(refresh)
        self._note = Adw.ActionRow(title="Not loaded yet")
        self.group.add(self._note)

    def load(self):
        if self._busy:
            return
        self._busy = True

        def work():
            try:
                code, reply = client.request("POST", "/v1/calls/recent", {}, timeout=25)
            except client.ServiceDown:
                return {"ok": False, "error": "The Penger service isn't running."}
            return reply if code == 200 else {"ok": False, "error": reply.get("error", "The service refused that.")}

        client.run_async(work, self._show)

    def forget(self):
        """The page closed: drop the list, so it isn't kept around."""
        self._clear()
        self._note.set_title("Not loaded yet")
        self._note.set_subtitle("")
        self._note.set_visible(True)

    def _clear(self):
        for row in self._rows:
            self.group.remove(row)
        self._rows = []

    def _show(self, reply):
        self._busy = False
        if isinstance(reply, Exception):
            reply = {"ok": False, "error": "Couldn't reach the service."}
        self._clear()
        calls = reply.get("calls", []) if reply.get("ok") else []
        self._note.set_visible(not calls)
        self._note.set_title("No calls to show" if reply.get("ok") else "Couldn't load calls")
        self._note.set_subtitle(escape(reply.get("error", "")) if not reply.get("ok") else "")
        for call in calls[:SHOWN]:
            row = self._row(call)
            self.group.add(row)
            self._rows.append(row)

    def _row(self, call):
        who = call["name"] or call["number"] or "Hidden number"
        details = [LABELS.get(call["type"], "Call"), when(call["date"]), length(call["duration"])]
        if call["name"] and call["number"]:
            details.insert(0, call["number"])
        row = Adw.ActionRow(title=escape(who), subtitle=escape(" · ".join(d for d in details if d)))
        row.add_prefix(Gtk.Image(icon_name=ICONS.get(call["type"], "call-start-symbolic")))
        if call["type"] in ("missed", "rejected"):
            row.add_css_class("error")
        if call["number"]:
            text = Gtk.Button(icon_name="mail-message-new-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Text",
                              css_classes=["flat"])
            text.connect("clicked", lambda _b: self._text(call))
            back = Gtk.Button(icon_name="call-start-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Call back",
                              css_classes=["flat"])
            back.connect("clicked", lambda _b: self._call_back(call))
            row.add_suffix(text)
            row.add_suffix(back)
        return row

    def _call_back(self, call):
        def done(reply):
            if isinstance(reply, Exception):
                return self.window.toast("The Penger service isn't running.")
            if "error" in reply:
                return self.window.toast(reply["error"])
            if reply.get("status") != "delivered":
                return self.window.toast("Phone isn't connected.")
            self.window.toast(f"Calling {call['name'] or call['number']} from your phone")

        client.run_async(lambda: client.push("call", json.dumps({"action": "dial", "number": call["number"]})), done)

    def _text(self, call):
        """A short text to this number, sent by the phone (needs "Texts on the laptop" on there)."""
        dialog = Adw.AlertDialog(heading=f"Text {call['name'] or call['number']}")
        entry = Gtk.Entry(placeholder_text="Message", activates_default=True, width_chars=32)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("send", "Send")
        dialog.set_response_appearance("send", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("send")
        dialog.set_close_response("cancel")

        def respond(_dialog, response):
            message = entry.get_text().strip()
            if response != "send" or not message:
                return

            def done(reply):
                if isinstance(reply, Exception) or not reply.get("ok"):
                    return self.window.toast(reply.get("error", "Not sent.") if isinstance(reply, dict) else "Not sent.")
                self.window.toast("Text sent")

            client.run_async(lambda: client.sms({"op": "send", "address": call["number"], "text": message[:1600]}),
                             done)

        dialog.connect("response", respond)
        dialog.present(self.window)
        entry.grab_focus()
