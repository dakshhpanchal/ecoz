"""Calls: the phone's current call with Answer / Decline / Hang up, recent calls, dialing a number, and call audio."""
import json
import re
import subprocess
import sys
from pathlib import Path

from gi.repository import Adw, Gtk

from . import client
from .common import Page, escape, flag_row

DAEMON = Path(__file__).resolve().parent.parent / "penger_daemon.py"
PHONE_NUMBER = re.compile(r"[+0-9][0-9 ()\-]{2,24}")  # the same rule the service and the phone apply


class CallsPage(Page):
    title = "Calls"
    icon = "call-start-symbolic"

    def build(self):
        self._call = None
        page = Adw.PreferencesPage()

        current = Adw.PreferencesGroup(title="Current call")
        self._call_row = Adw.ActionRow(title="No call right now", subtitle="When your phone rings, you can answer from here.")
        self._answer = Gtk.Button(label="Answer", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        self._decline = Gtk.Button(label="Decline", valign=Gtk.Align.CENTER, css_classes=["destructive-action"])
        self._hangup = Gtk.Button(label="Hang Up", valign=Gtk.Align.CENTER, css_classes=["destructive-action"])
        for button, action in ((self._answer, "answer"), (self._decline, "decline"), (self._hangup, "hangup")):
            button.connect("clicked", lambda _b, a=action: self._command({"action": a}))
            button.set_visible(False)
            self._call_row.add_suffix(button)
        current.add(self._call_row)

        dial = Adw.PreferencesGroup(title="Make a call", description="Your phone places the call.")
        self._number = Adw.EntryRow(title="Phone number", show_apply_button=False)
        self._number.set_input_purpose(Gtk.InputPurpose.PHONE)
        self._number.connect("entry-activated", self._dial)
        call_button = Gtk.Button(icon_name="call-start-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Call",
                                 css_classes=["suggested-action", "circular"])
        call_button.connect("clicked", self._dial)
        self._number.add_suffix(call_button)
        dial.add(self._number)

        audio = Adw.PreferencesGroup(
            title="Call audio",
            description="To hear calls on this laptop, pair the phone with it over Bluetooth once, as you would a "
                        "headset. Android doesn't let apps carry call audio.")
        self._audio_row = Adw.ActionRow(title="Bluetooth hands-free", subtitle="Not checked yet")
        connect = Gtk.Button(label="Connect", valign=Gtk.Align.CENTER)
        connect.connect("clicked", lambda _b: self._audio(["connect"]))
        self._audio_row.add_suffix(connect)
        audio.add(self._audio_row)

        settings = Adw.PreferencesGroup(title="Notifications")
        self._show_calls = flag_row("Show incoming calls",
                                    "A notification with Answer and Decline when your phone rings. Needs “Calls on "
                                    "the laptop” on in the phone app.", "calls-off", on_when_present=False)
        settings.add(self._show_calls)

        from .recent_calls import RecentCallsGroup
        self._recent = RecentCallsGroup(self.window)

        for group in (current, self._recent.group, dial, audio, settings):
            page.add(group)
        self.widget = page

    def shown(self):
        self._show_calls.refresh()
        self._audio([])
        self._recent.load()

    def hidden(self):
        self._recent.forget()

    # ---- the current call ----------------------------------------------------------
    def on_status(self, status):
        call = (status or {}).get("call")
        if call == self._call:
            return
        self._call = call
        if not call:
            self._call_row.set_title("No call")
            self._call_row.set_subtitle("Calls on your phone show up here.")
        else:
            who = call.get("name") or call.get("number") or "Unknown number"
            self._call_row.set_title(escape(who))
            self._call_row.set_subtitle("Ringing" if call["state"] == "ringing" else "On a call")
        ringing = bool(call) and call["state"] == "ringing"
        self._answer.set_visible(ringing)
        self._decline.set_visible(ringing)
        self._hangup.set_visible(bool(call) and call["state"] == "active")

    def _dial(self, *_):
        number = self._number.get_text().strip()
        if not PHONE_NUMBER.fullmatch(number):
            return self.window.toast("That doesn't look like a phone number.")
        self._command({"action": "dial", "number": number})

    def _command(self, command):
        def done(reply):
            if isinstance(reply, Exception):
                return self.window.toast("The Penger service isn't running.")
            if "error" in reply:
                return self.window.toast(reply["error"])
            if reply.get("status") != "delivered":
                return self.window.toast("Phone isn't connected.")
            if command["action"] == "dial":
                self.window.toast(f"Calling {command['number']} from your phone")

        client.run_async(lambda: client.push("call", json.dumps(command)), done)

    # ---- Bluetooth call audio ------------------------------------------------------
    def _audio(self, args):
        if args:
            self._audio_row.set_subtitle("Connecting…")

        def work():
            out = subprocess.run([sys.executable, "-I", str(DAEMON), "audio", *args], capture_output=True,
                                 text=True, timeout=45)
            return (out.stdout + out.stderr).strip()

        def done(result):
            text = "Couldn't check Bluetooth." if isinstance(result, Exception) else result
            self._audio_row.set_subtitle(escape(" ".join(text.split()) or "Couldn't check Bluetooth."))

        client.run_async(work, done)
