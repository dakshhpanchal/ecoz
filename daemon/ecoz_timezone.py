"""Travel time zone: the laptop's clock follows the phone's time zone when you travel.

The phone sends its time zone (an IANA name such as "Europe/Berlin") when it connects, and again when
Android broadcasts ACTION_TIMEZONE_CHANGED. If it differs from the laptop's, the laptop asks once
("Switch the laptop to Europe/Berlin?") with **Switch** and **Always switch**, then calls SetTimezone
on org.freedesktop.timedate1, which polkit lets the active user do on most distributions.

The name from the phone is never used as a path or a command: it must look like a zone name and be
one of the zones installed in /usr/share/zoneinfo.

Off by default; `ecoz timezone on` (and `ecoz timezone always` to switch without asking).
"""
import re
import threading
from pathlib import Path

FLAG = "timezone-on"
FLAG_AUTO = "timezone-auto"
ZONEINFO = Path("/usr/share/zoneinfo")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_+\-]{0,30}(/[A-Za-z0-9_+\-]{1,30}){0,2}")
TIMEDATE = ("org.freedesktop.timedate1", "/org/freedesktop/timedate1", "org.freedesktop.timedate1")


def valid(tz, zoneinfo=ZONEINFO):
    """True for an installed zone name like "Europe/Berlin" or "UTC"."""
    if not isinstance(tz, str) or not NAME.fullmatch(tz) or tz.startswith(("posix/", "right/")):
        return False
    path = zoneinfo / tz
    try:
        return path.is_file() and path.resolve().is_relative_to(zoneinfo.resolve())
    except OSError:
        return False


def canonical(tz, zoneinfo=ZONEINFO):
    """The installed name for tz. Android still reports old names (Asia/Calcutta), and distributions
    that split out tzdata-legacy no longer ship them as files, so follow tzdata.zi's links
    ("L Asia/Kolkata Asia/Calcutta"). Returns tz unchanged when there is nothing to follow."""
    if not isinstance(tz, str) or valid(tz, zoneinfo):
        return tz
    try:
        with open(zoneinfo / "tzdata.zi", encoding="ascii", errors="replace") as links:
            for line in links:
                if line.startswith("L "):
                    parts = line.split()
                    if len(parts) == 3 and parts[2] == tz:
                        return parts[1]
    except OSError:
        pass
    return tz


def _bus():
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio
    return Gio.bus_get_sync(Gio.BusType.SYSTEM)


def current():
    """The laptop's time zone, or None if timedated can't be asked."""
    try:
        from gi.repository import Gio, GLib
        reply = _bus().call_sync(TIMEDATE[0], TIMEDATE[1], "org.freedesktop.DBus.Properties", "Get",
                                 GLib.Variant("(ss)", (TIMEDATE[2], "Timezone")), GLib.VariantType("(v)"),
                                 Gio.DBusCallFlags.NONE, 3000, None)
        return reply.unpack()[0] or None
    except Exception:
        return None


def set_zone(tz):
    """Ask timedated to switch; polkit may show its own prompt. Raises on refusal."""
    from gi.repository import Gio, GLib
    _bus().call_sync(TIMEDATE[0], TIMEDATE[1], TIMEDATE[2], "SetTimezone", GLib.Variant("(sb)", (tz, True)),
                     None, Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 60000, None)


class TravelZone:
    def __init__(self, conf, moments, notify_call, current=current, set_zone=set_zone, run=None,
                 log=lambda *_: None, zoneinfo=ZONEINFO):
        self._conf, self._notify, self._current, self._set, self._log = conf, notify_call, current, set_zone, log
        self._zoneinfo = zoneinfo
        self._run = run or (lambda fn: threading.Thread(target=fn, daemon=True, name="timezone").start())
        self._asked = None          # the zone asked about last: asked once, not on every connect
        self._card = None           # (desktop id, zone)
        moments.on_action(self.action_invoked)

    def enabled(self):
        return (self._conf / FLAG).exists()

    def phone_post(self, msg):
        """/v1/timezone: {"tz": "Europe/Berlin"}."""
        tz = canonical(msg.get("tz"), self._zoneinfo)
        if not valid(tz, self._zoneinfo):
            raise ValueError("bad time zone")
        if self.enabled():
            self._run(lambda: self.consider(tz))
        return {"enabled": self.enabled()}

    def consider(self, tz):
        here = self._current()
        if here is None or here == tz:
            return
        if (self._conf / FLAG_AUTO).exists():
            return self.switch(tz)
        if self._asked == tz:
            return
        self._asked = tz
        from gi.repository import GLib
        reply = self._notify("Notify", (
            "ecoz", 0, "preferences-system-time-symbolic", "Your phone is in another time zone",
            GLib.markup_escape_text(f"Switch the laptop from {here} to {tz}?"),
            ["switch", "Switch", "always", "Always switch"], {}, 0), "(susssasa{sv}i)", "(u)")
        self._card = (reply.unpack()[0], tz)

    def switch(self, tz):
        try:
            self._set(tz)
            self._log(f"time zone: switched to {tz}")
        except Exception as e:
            self._log(f"time zone: couldn't switch to {tz}: {e}")

    def action_invoked(self, desktop_id, button_id):
        card = self._card
        if card is None or card[0] != desktop_id:
            return False
        self._card = None
        if button_id in ("switch", "always"):
            if button_id == "always":
                (self._conf / FLAG_AUTO).touch()
            self._run(lambda: self.switch(card[1]))
        return True


def cli(conf, args, report):
    """`ecoz timezone [on|off|always]`."""
    import sys
    if args[:1] in (["on"], ["off"], ["always"]) and len(args) == 1:
        conf.mkdir(parents=True, exist_ok=True)
        if args[0] == "off":
            (conf / FLAG).unlink(missing_ok=True)
            (conf / FLAG_AUTO).unlink(missing_ok=True)
        else:
            (conf / FLAG).touch()
            if args[0] == "always":
                (conf / FLAG_AUTO).touch()
            else:
                (conf / FLAG_AUTO).unlink(missing_ok=True)
    elif args:
        sys.exit("usage: ecoz timezone [on|off|always]")
    if not (conf / FLAG).exists():
        state = "off"
    else:
        state = "on, switching without asking" if (conf / FLAG_AUTO).exists() else "on, asking first"
    report(f"Following the phone's time zone is {state}. The laptop is on {current() or 'an unknown zone'}.")
