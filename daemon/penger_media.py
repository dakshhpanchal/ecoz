"""Pause the laptop's music and videos while the phone has a call, and resume them afterwards.

Uses MPRIS (org.mpris.MediaPlayer2.Player), which browsers, Spotify, VLC, mpv (with mpris) and
most players speak. Only the players Penger itself paused are resumed, and only if they are still
paused: a player you stopped or started by hand during the call is left alone.

Driven by the call state the phone already reports; nothing runs between calls.
"""
import sys
import threading

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
TIMEOUT_MS = 1000


class MediaPauser:
    def __init__(self, conf, bus=None):
        self._conf = conf
        self._bus = bus
        self._lock = threading.Lock()
        self._serial = threading.Lock()  # one call change at a time, in the order they came
        self._paused = set()   # bus names of the players we paused for the current call
        self._in_call = False

    def enabled(self):
        return not (self._conf / "media-pause-off").exists()

    # ---- D-Bus --------------------------------------------------------------------------
    def _session(self):
        if self._bus is None:
            from gi.repository import Gio
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        return self._bus

    def _call(self, name, path, iface, method, args=None, reply=None):
        from gi.repository import Gio, GLib
        result = self._session().call_sync(name, path, iface, method, args,
                                           GLib.VariantType(reply) if reply else None,
                                           Gio.DBusCallFlags.NONE, TIMEOUT_MS, None)
        return result.unpack() if result is not None else None

    def players(self):
        names = self._call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                           "ListNames", None, "(as)")[0]
        # penger_phone is the phone's own player (penger_remote): Android pauses that for the call itself
        return [n for n in names if n.startswith(MPRIS_PREFIX) and n != MPRIS_PREFIX + "penger_phone"]

    def status(self, name):
        from gi.repository import GLib
        value = self._call(name, MPRIS_PATH, "org.freedesktop.DBus.Properties", "Get",
                           GLib.Variant("(ss)", (PLAYER_IFACE, "PlaybackStatus")), "(v)")[0]
        return value

    def _command(self, name, method):
        self._call(name, MPRIS_PATH, PLAYER_IFACE, method)

    # ---- calls --------------------------------------------------------------------------
    def on_call_async(self, state):
        """Players may answer slowly: act on a short-lived thread so the phone's request isn't held up."""
        threading.Thread(target=self.on_call, args=(state,), daemon=True, name="media-pause").start()

    def on_call(self, state):
        """The phone's call is "ringing", "active" or "ended"."""
        try:
            with self._serial:
                if state in ("ringing", "active"):
                    self._pause_all()
                elif state == "ended":
                    self._resume()
        except Exception as e:  # no session bus, or a player that vanished mid-call
            print(f"media: {e}", file=sys.stderr, flush=True)

    def _pause_all(self):
        with self._lock:
            if self._in_call or not self.enabled():
                return
            self._in_call = True
        for name in self.players():
            try:
                if self.status(name) == "Playing":
                    self._command(name, "Pause")
                    with self._lock:
                        self._paused.add(name)
            except Exception as e:
                print(f"media: couldn't pause a player ({e})", file=sys.stderr, flush=True)

    def _resume(self):
        with self._lock:
            paused, self._paused, self._in_call = self._paused, set(), False
        for name in paused:
            try:
                if self.status(name) == "Paused":  # still as we left it
                    self._command(name, "Play")
            except Exception:  # the player was closed during the call
                pass


def cli(args, conf, report):
    """`penger media [on|off]`: pause media during phone calls (on by default)."""
    flag = conf / "media-pause-off"
    if args:
        if args[0] not in ("on", "off"):
            sys.exit("usage: penger media [on|off]")
        conf.mkdir(parents=True, exist_ok=True)
        if args[0] == "off":
            flag.touch()
        else:
            flag.unlink(missing_ok=True)
    report(f"Pausing media during phone calls is {'off' if flag.exists() else 'on'}.")
