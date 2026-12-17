"""Reading mode: the screen doesn't dim or lock by itself while you sit reading with the phone beside you.

While the phone's beacon reads near, the laptop holds an Inhibit on org.freedesktop.ScreenSaver and
lets go when the phone moves off. A phone left on the desk shouldn't keep the screen on forever, so
the hold also ends MAX_IDLE after the last keypress, and it never starts on battery below MIN_BATTERY
percent. Walking away with the phone still locks as usual (auto-lock doesn't look at this hold).

No timer: it rides on the existing once-a-second presence moment, deciding once every CHECK_EVERY
seconds and only while switched on.

Off by default (it delays the idle lock); `penger reading on`.
"""
import time

FLAG = "reading-on"
MAX_IDLE = 20 * 60
MIN_BATTERY = 20
CHECK_EVERY = 10
SCREENSAVER = ("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver")


class ScreenSaver:
    def __init__(self):
        self._bus = None

    def bus(self):
        if self._bus is None:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION)  # kept: the hold lasts as long as this connection
        return self._bus

    def inhibit(self):
        from gi.repository import GLib
        return self.bus().call_sync(*SCREENSAVER, "Inhibit", GLib.Variant("(ss)", ("Penger", "Reading with your phone beside you")),
                                    GLib.VariantType("(u)"), 0, 3000, None).unpack()[0]

    def uninhibit(self, cookie):
        from gi.repository import GLib
        self.bus().call_sync(*SCREENSAVER, "UnInhibit", GLib.Variant("(u)", (cookie,)), None, 0, 3000, None)


class ReadingMode:
    def __init__(self, conf, moments, idle_seconds, battery, screensaver=None, clock=time.monotonic,
                 log=lambda *_: None):
        self._conf, self._moments, self._idle, self._battery = conf, moments, idle_seconds, battery
        self._saver = screensaver or ScreenSaver()
        self._clock, self._log = clock, log
        self.cookie = None
        self._checked = None
        moments.on("presence", self.tick)
        moments.on("presence-tick", self.tick)

    def enabled(self):
        return (self._conf / FLAG).exists()

    def wanted(self, state):
        if not self.enabled() or state != "near" or self._moments.locked is True:
            return False
        battery = self._battery()
        if battery and not battery.get("charging") and (battery.get("level") or 0) < MIN_BATTERY:
            return False
        idle = self._idle()
        return idle is not None and idle < MAX_IDLE

    def tick(self, new=None, state=None, **_):
        state = new if new is not None or state is None else state
        if self.cookie is None and not self.enabled():
            return
        now = self._clock()
        moved = self.cookie is not None and state != "near"
        if not moved and self._checked is not None and now - self._checked < CHECK_EVERY:
            return
        self._checked = now
        want = self.wanted(state)
        try:
            if want and self.cookie is None:
                self.cookie = self._saver.inhibit()
                self._log("reading mode: holding the screen on")
            elif not want and self.cookie is not None:
                cookie, self.cookie = self.cookie, None
                self._saver.uninhibit(cookie)
                self._log("reading mode: let go")
        except Exception as e:
            self._log(f"reading mode: {e}")
