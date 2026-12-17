"""Login codes from the phone: a notification with "Copy code", or straight onto the clipboard.

The phone finds one-time codes in incoming texts and notifications and sends just the code and the
app's name. Here the code is shown in a transient notification (kept out of the notification history)
and, when copied, put on the clipboard marked as a secret so clipboard managers don't keep it. A
minute later the clipboard is cleared if it still holds the code.

Codes are never written to disk or to the journal.
"""
import json
import re
import sys
import threading
import time

CODE = re.compile(r"[A-Za-z0-9]{4,10}")
CLEAR_AFTER = 60        # seconds a copied code stays on the clipboard
FORGET_AFTER = 300      # seconds a "Copy code" button keeps working; codes expire anyway
AUTOCOPY_FLAG = "codes-autocopy-on"   # file present = copy codes without asking (off by default)


def parse(value):
    """(code, app) from the phone's message, or None if it isn't a plausible code."""
    try:
        msg = json.loads(value)
        code, app = str(msg["code"]).strip(), str(msg.get("app", "")).strip()[:60]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if not CODE.fullmatch(code) or not any(c.isdigit() for c in code):
        return None
    return code, app or "your phone"


class LoginCodes:
    """Shows codes and copies them. notify_call is PhoneNotifications._call; desktop is get_desktop()."""

    def __init__(self, conf, notify_call, desktop, remember_clip, timer=threading.Timer, clock=time.monotonic):
        self._conf = conf
        self._call = notify_call
        self._desktop = desktop
        self._remember_clip = remember_clip  # so the clipboard sync doesn't send the code straight back
        self._timer = timer
        self._clock = clock
        self._lock = threading.Lock()
        self._shown = {}   # desktop notification id -> (code, shown at)

    def autocopy(self):
        return (self._conf / AUTOCOPY_FLAG).exists()

    def receive(self, value):
        """A code arrived from the phone. Returns False if the message was not a usable code."""
        parsed = parse(value)
        if parsed is None:
            return False
        code, app = parsed
        if self.autocopy() and self.copy(code):
            self._show("Login code copied", f"{code} from {app}. Cleared from the clipboard in a minute.", [])
        else:
            desktop_id = self._show(f"Login code from {app}", code, ["copy", "Copy code"])
            if desktop_id:
                with self._lock:
                    now = self._clock()
                    self._shown = {k: v for k, v in self._shown.items() if now - v[1] < FORGET_AFTER}
                    self._shown[desktop_id] = (code, now)
        return True

    def copy(self, code):
        """Put the code on the clipboard as a secret; clear it after CLEAR_AFTER seconds if still there."""
        self._remember_clip(code)
        clear = self._desktop.set_clipboard_secret(code)
        if clear is None:
            return False
        timer = self._timer(CLEAR_AFTER, clear)
        timer.daemon = True
        timer.start()
        return True

    def action_invoked(self, desktop_id, button_id):
        """ "Copy code" pressed. Returns True if the notification was one of ours."""
        with self._lock:
            entry = self._shown.pop(desktop_id, None)
        if entry is None:
            return False
        if button_id == "copy" and self._clock() - entry[1] < FORGET_AFTER:
            self.copy(entry[0])
        return True

    def closed(self, desktop_id):
        with self._lock:
            self._shown.pop(desktop_id, None)

    def _show(self, summary, body, buttons):
        from gi.repository import GLib
        try:
            reply = self._call(
                "Notify",
                ("Penger", 0, "dialog-password-symbolic", GLib.markup_escape_text(summary),
                 GLib.markup_escape_text(body), buttons,
                 # transient: not kept in the notification history, since it shows the code
                 {"transient": GLib.Variant("b", True), "urgency": GLib.Variant("y", 1)}, 60_000),
                "(susssasa{sv}i)", "(u)")
            return reply.unpack()[0]
        except Exception as e:  # no notification service; the error never contains the code
            print(f"login code notification failed: {type(e).__name__}", file=sys.stderr, flush=True)
            return None
