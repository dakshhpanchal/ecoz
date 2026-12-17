"""Tell the phone the laptop is going to sleep, so it stops showing what it last heard.

A suspended laptop sends nothing, and the phone only notices the silence when its stream times out
(45 s), still showing the laptop's battery from before the lid closed. So on logind's
PrepareForSleep(true) the service sends a "laptop-sleep" event, ends the phone's stream, and turns new
streams away until PrepareForSleep(false). A "delay" inhibitor, held while awake, gives that message
time to leave before the system suspends; it is released as soon as the phone's stream is closed, or
after GRACE seconds at the latest.
"""
import os
import sys
import threading
import time

LOGIN1 = "org.freedesktop.login1"
LOGIN1_PATH = "/org/freedesktop/login1"
MANAGER = "org.freedesktop.login1.Manager"
GRACE = 1.5  # seconds the suspend may wait for the phone's stream to close


class SleepNotice:
    """publish(event, queue_offline) and close_streams() reach the phone; connected() says whether it still is."""

    def __init__(self, publish, close_streams, connected, clock=time.monotonic, sleep=time.sleep):
        self._publish, self._close, self._connected = publish, close_streams, connected
        self._clock, self._sleep = clock, sleep
        self._asleep = threading.Event()
        self._lock = threading.Lock()
        self._inhibit = None   # () -> fd or None: takes the delay lock
        self._fd = None

    def asleep(self):
        """True between PrepareForSleep(true) and the wake-up: the phone's stream is turned away."""
        return self._asleep.is_set()

    def prepare(self, going):
        """logind's PrepareForSleep. Going: tell the phone and close its stream, then let the suspend go on."""
        if going:
            self._asleep.set()
            if self._connected():
                self._publish({"type": "laptop-sleep", "value": ""}, queue_offline=False)
                self._close()
            threading.Thread(target=self._release_when_closed, daemon=True, name="sleep-notice").start()
        else:
            self._asleep.clear()
            self._take()

    def _release_when_closed(self):
        deadline = self._clock() + GRACE
        while self._connected() and self._clock() < deadline:
            self._sleep(0.05)
        self._release()

    # ---- the delay lock ----------------------------------------------------------------------
    def _take(self):
        with self._lock:
            if self._fd is None and self._inhibit:
                self._fd = self._inhibit()

    def _release(self):
        with self._lock:
            fd, self._fd = self._fd, None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    def start(self, context=None):
        """A LOOP_HOOKS entry: follow PrepareForSleep on the system bus and hold the delay lock."""
        from gi.repository import Gio, GLib
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        except Exception as e:
            print(f"sleep notice: no system bus ({e})", file=sys.stderr, flush=True)
            return

        def inhibit():
            try:
                result, fds = bus.call_with_unix_fd_list_sync(
                    LOGIN1, LOGIN1_PATH, MANAGER, "Inhibit",
                    GLib.Variant("(ssss)", ("sleep", "ecoz", "Telling the phone the laptop is going to sleep", "delay")),
                    GLib.VariantType("(h)"), Gio.DBusCallFlags.NONE, 3000, None, None)
                return fds.steal_fds()[result.unpack()[0]]
            except Exception as e:  # no logind, or not allowed: the phone then just notices later
                print(f"sleep notice: no delay lock ({e})", file=sys.stderr, flush=True)
                return None

        self._inhibit = inhibit
        bus.signal_subscribe(LOGIN1, MANAGER, "PrepareForSleep", LOGIN1_PATH, None, Gio.DBusSignalFlags.NONE,
                             lambda *args: self.prepare(args[-1].unpack()[0]))
        self._take()
